"""Small text documents under one disposable task root.

The benchmark owns and isolates the root. These checks are defense in depth
for mistakes by the model. The directory must have no concurrent writers.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import NamedTemporaryFile

READABLE = {
    ".md",
    ".txt",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".log",
    ".yaml",
    ".yml",
    ".py",
    ".rst",
}
WRITABLE = {".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".rst"}
MAX_INPUT_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_BYTES = 128 * 1024
MAX_FILES = 100
MAX_TOTAL_BYTES = 12 * 1024 * 1024
PATH = re.compile(
    r"(?<![\w/\\:.-])(?:\./)?(?:[a-zA-Z0-9_\-\u3400-\u9fff]+/)*"
    r"[a-zA-Z0-9_\-\u3400-\u9fff][a-zA-Z0-9_.\-\u3400-\u9fff]*\.(?:jsonl?|md|csv|tsv|txt|rst)(?![\w/\\-])",
    re.IGNORECASE,
)


class FileProblem(ValueError):
    """A document cannot be read or written under the workflow contract."""


class StaleSnapshot(FileProblem):
    """The read set is missing a destination or changed during inference."""


def clean_name(name: str, allowed=WRITABLE) -> str:
    """Reject Windows device names, traversal, hidden files and unusual paths."""
    if not isinstance(name, str):
        raise FileProblem("Expected a file name")
    name = name.removeprefix("./")
    if (
        not 1 <= len(name) <= 230
        or name != name.strip()
        or any(ord(c) < 32 or c in '<>:"\\|?*' for c in name)
        or PurePosixPath(name).suffix.lower() not in allowed
        or any(
            not p
            or p.startswith((".", "~"))
            or p.endswith((".", " "))
            or PureWindowsPath(p).is_reserved()
            for p in name.split("/")
        )
    ):
        raise FileProblem("Only plain relative document names are accepted")
    return name


QUOTED = re.compile(
    r'\x60([^\x60\n]+)\x60|"([^"\n]+)"|“([^”\n]+)”|「([^」\n]+)」|'
    r"(?<!\w)'([^'\n]+)'(?!\w)"
)


def references(text: str):
    """Return exact offsets. A quoted path never grants its unquoted suffix."""
    pos = 0
    for quote in QUOTED.finditer(text):
        for match in PATH.finditer(text, pos, quote.start()):
            try:
                yield match.start(), match.end(), clean_name(match.group())
            except FileProblem:
                continue
        value = next(group for group in quote.groups() if group is not None)
        pos = quote.end()
        if len(value.split()) <= 8:
            try:
                yield quote.start(), quote.end(), clean_name(value)
            except FileProblem:
                continue
    for match in PATH.finditer(text, pos):
        try:
            yield match.start(), match.end(), clean_name(match.group())
        except FileProblem:
            continue


def mentioned(text: str) -> tuple[str, ...]:
    """Recognize plain or quoted file references in the user's current request."""
    return tuple(dict.fromkeys(name for _, _, name in references(text)))


def _link(stats: os.stat_result) -> bool:
    return stat.S_ISLNK(stats.st_mode) or bool(
        getattr(stats, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _regular(stats):
    return not _link(stats) and stat.S_ISREG(stats.st_mode) and stats.st_nlink == 1


def _checked(root: Path, name: str, *, writing=False) -> Path:
    path = root
    for part in name.split("/")[:-1]:
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            if not writing:
                raise FileProblem("Source not found") from None
            continue
        if _link(info) or not stat.S_ISDIR(info.st_mode):
            raise FileProblem("Unsupported parent directory")
    path = root / name
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not writing:
            raise FileProblem("Source not found") from None
    else:
        if not _regular(info):
            raise FileProblem("Only regular, unlinked files are supported")
    if not path.resolve().is_relative_to(root):
        raise FileProblem("Destination must stay in the task directory")
    return path


def _read(path):
    before = path.lstat()
    if not _regular(before) or before.st_size > MAX_INPUT_BYTES:
        raise FileProblem("Unreadable or oversized file")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as src:
        opened = os.fstat(src.fileno())
        if not _regular(opened) or not os.path.samestat(opened, before):
            raise FileProblem("File changed before read")
        data = src.read(MAX_INPUT_BYTES + 1)
        if (
            len(data) != before.st_size
            or os.fstat(src.fileno()).st_mtime_ns != before.st_mtime_ns
        ):
            raise FileProblem("Source changed during read")
    return data


def root_path(root):
    root = Path(root)
    if _link(root.lstat()) or not root.is_dir():
        raise FileProblem("Expected a real workspace directory")
    return root.resolve(strict=True)


def snapshot(root) -> dict[str, str]:
    """Rebuild the source list on every turn, including any newly admitted files."""
    root = root_path(root)
    out = {}
    total = 0
    for parent, dirs, files in os.walk(root, followlinks=False):
        base = Path(parent)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith((".", "~")) and not _link((base / d).lstat())
        )
        for file in sorted(files):
            try:
                name = clean_name((base / file).relative_to(root).as_posix(), READABLE)
                data = _read(_checked(root, name))
                if b"\0" in data:
                    continue
                text = data.decode("utf-8-sig")
            except (OSError, FileProblem, UnicodeDecodeError):
                continue
            total += len(data)
            if len(out) >= MAX_FILES or total > MAX_TOTAL_BYTES:
                raise FileProblem("Workspace exceeds supported limits")
            out[name] = text
    return out


def validate_document(name: str, text: str) -> bytes:
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise FileProblem("Return nonempty text for each document")
    data = text.encode("utf8")
    if len(data) > MAX_OUTPUT_BYTES:
        raise FileProblem("Result is too large")
    suffix = PurePosixPath(name).suffix.lower()
    try:
        if suffix in (".json", ".jsonl"):
            for content in [text] if suffix == ".json" else text.splitlines():
                if content.strip():
                    json.loads(
                        content,
                        parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
                    )
        if suffix in (".csv", ".tsv"):
            rows = list(
                csv.reader(
                    io.StringIO(text),
                    delimiter="," if suffix == ".csv" else "\t",
                    strict=True,
                )
            )
            if not rows or any(len(r) != len(rows[0]) for r in rows if r):
                raise ValueError()
    except (ValueError, csv.Error, RecursionError):
        raise FileProblem(f"Invalid {suffix} syntax in {name}") from None
    return data


def _replace(path: Path, data: bytes):
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except OSError:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def apply(
    root, outputs: dict[str, str], allowed: tuple[str, ...], *, expected=None
) -> None:
    """Validate the batch first and restore earlier files if a later replace fails."""
    if len(outputs) > 8:
        raise FileProblem("Too many documents in one response")
    root = root_path(root)
    staged = {}
    for key, text in outputs.items():
        name = clean_name(key)
        if name not in allowed:
            raise FileProblem(
                "Only a document explicitly requested this turn can be changed"
            )
        path = _checked(root, name, writing=True)
        if path in staged or name.casefold() in {
            p.relative_to(root).as_posix().casefold() for p in staged
        }:
            raise FileProblem("Duplicate output")
        data = validate_document(name, text)
        old = _read(path) if path.exists() else None
        if expected is not None:
            if old is None:
                current = None
            else:
                try:
                    current = old.decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise StaleSnapshot(
                        "Cannot update an unreadable document"
                    ) from None
            if current != expected.get(name):
                raise StaleSnapshot(
                    "A destination is unavailable or changed during inference"
                )
        staged[path] = (old, data)
    changed = []
    try:
        for path, (old, new) in staged.items():
            if old == new:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            _checked(root, path.relative_to(root).as_posix(), writing=True)
            if (_read(path) if path.exists() else None) != old:
                raise FileProblem("Destination changed during preparation")
            _replace(path, new)
            changed.append(path)
            if _read(path) != new:
                raise FileProblem("Read-back verification failed")
    except (OSError, FileProblem):
        for path in reversed(changed):
            old = staged[path][0]
            if old is None:
                path.unlink()
            else:
                _replace(path, old)
        raise
