"""Run a file-backed task locally without changing the source workspace."""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from collections import Counter
from pathlib import Path

from bridge.contract import History, Task

from .agent import run
from .evidence import packet, size
from .files import apply, root_path, snapshot


def read_history(path):
    if path is None:
        return ()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError("Supply a local JSONL history file up to 1 MiB")
    sessions = []
    for num, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict) or set(item) != {
            "session_id",
            "channel",
            "updated_at",
            "text",
        }:
            raise ValueError(f"Invalid history record at line {num}")
        if (
            any(not isinstance(item[k], str) for k in ("session_id", "channel", "text"))
            or type(item["updated_at"]) is not int
        ):
            raise ValueError(f"Invalid history field at line {num}")
        sessions.append(History(**item))
    return tuple(sessions)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "workspace", type=Path, help="A small directory of approved text documents"
    )
    p.add_argument(
        "question", help="Current request. Explicitly name any output document."
    )
    p.add_argument(
        "--history",
        type=Path,
        help="Optional register of previously visible messages (JSONL)",
    )
    p.add_argument(
        "--out", type=Path, help="New directory for generated files, outside the source"
    )
    p.add_argument(
        "--preview",
        action="store_true",
        help="Inspect selected excerpts without calling a model",
    )
    p.add_argument("--model", default="qwen35-9b-q4")
    p.add_argument("--port", type=int, default=18761)
    p.add_argument("--timeout", type=float, default=300.0)
    p.add_argument(
        "--budget", type=int, default=42300, help="Bytes available to the source packer"
    )
    return p


async def execute(args, solver=run):
    if (
        not 5000 <= args.budget <= 55000
        or not 2 <= args.timeout <= 1200
        or not 1 <= args.port <= 65535
    ):
        raise ValueError("Check context budget, timeout and port")
    source = root_path(args.workspace)
    if args.out is not None and (
        args.out.exists()
        or args.out.is_symlink()
        or args.out.resolve().is_relative_to(source)
        or not args.out.parent.is_dir()
    ):
        raise ValueError("--out must name a new peer directory whose parent exists")
    inputs = snapshot(source)
    histories = read_history(args.history)
    usage = Counter()

    def meter(prompt, completion):
        usage["requests"] += 1
        usage["prompt_tokens"] += prompt
        usage["completion_tokens"] += completion

    with tempfile.TemporaryDirectory(prefix="docket-") as d:
        scratch = Path(d)
        for name, text in inputs.items():
            copy = scratch / name
            copy.parent.mkdir(exist_ok=True, parents=True)
            copy.write_text(text, encoding="utf-8", newline="\n")
        task = Task(
            args.question,
            scratch,
            histories,
            (),
            args.model,
            f"http://127.0.0.1:{args.port}/v1",
            args.timeout,
            meter,
        )
        if args.preview:
            selected = packet(task, inputs, args.budget)
            return {
                "excerpt_ids": list(selected.keys),
                "available": selected.found,
                "selected_sources": selected.source_count,
                "bytes": size(selected.text),
                "preview": selected.text,
            }
        async with asyncio.timeout(args.timeout):
            answer = await solver(task, context_bytes=args.budget)
        changed = {
            name: txt
            for name, txt in snapshot(scratch).items()
            if inputs.get(name) != txt
        }
        if changed and args.out is not None:
            args.out.mkdir()
            apply(args.out, changed, tuple(changed))
        return {
            "answer": answer,
            "usage": dict(usage),
            "saved": list(changed) if args.out else [],
            "unsaved_documents": changed if not args.out else {},
        }


def main():
    p = parser()
    options = p.parse_args()
    try:
        print(json.dumps(asyncio.run(execute(options)), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TimeoutError, RuntimeError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
