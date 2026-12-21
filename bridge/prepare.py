"""Add a framework mapping to a new file beside an isolated copy of tests.json."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

MAPPING = {"manifest": "clawarena-native/manifest.json"}


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON key")
        result[name] = value
    return result


def prepare(source: Path) -> dict[str, str]:
    """Write a companion config only. Refuse ambiguous input or conflicting output."""
    if source.name != "tests.json" or source.is_symlink():
        raise ValueError("Use tests.json in a disposable dataset copy")
    directory = source.resolve(strict=True).parent
    manifest = directory / MAPPING["manifest"]
    if manifest.resolve(strict=True) != manifest or not manifest.is_file():
        raise ValueError("Expected an ordinary native manifest")
    raw = source.read_bytes()
    spec = json.loads(raw, object_pairs_hook=_unique)
    result = copy.deepcopy(spec)
    if (
        not isinstance(result.get("frameworks"), dict)
        or "docket" in result["frameworks"]
    ):
        raise ValueError("Expected the original framework map without a docket key")
    result["frameworks"]["docket"] = MAPPING
    rendered = (
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode()
    target = directory / "tests.docket.json"
    if target.is_symlink():
        raise ValueError("Output must be an ordinary file")
    if target.exists():
        if target.read_bytes() != rendered:
            raise FileExistsError(
                "Existing companion config differs. Choose a clean dataset copy."
            )
    else:
        with target.open("xb") as stream:
            stream.write(rendered)
    generated = target.read_bytes()
    verify = json.loads(generated, object_pairs_hook=_unique)
    mapping = verify["frameworks"].pop("docket")
    if mapping != MAPPING or verify != spec or source.read_bytes() != raw:
        raise RuntimeError("Configuration verification failed")
    return {
        "tests.json": hashlib.sha256(raw).hexdigest(),
        "tests.docket.json": hashlib.sha256(generated).hexdigest(),
        MAPPING["manifest"]: hashlib.sha256(manifest.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="tests.json under the isolated dataset directory"
    )
    print(json.dumps(prepare(parser.parse_args().source), indent=2))


if __name__ == "__main__":
    main()
