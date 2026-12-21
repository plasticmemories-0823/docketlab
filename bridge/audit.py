"""Reconcile the untouched CLI report with its inference and scoring records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _read(file: Path) -> dict:
    return json.loads(file.read_bytes())


def _require(valid, reason):
    if not valid:
        raise ValueError(reason)


def audit(root: Path, tests=12, rounds=337, question_root: Path | None = None) -> dict:
    """Count only the adapter receipts. No prompts or answers are printed."""
    document = _read(root / "report/report.json")
    _require((root / "report/report.md").is_file(), "Missing Markdown report")
    _require(document["framework"] == "docket", "Unexpected framework")
    summary = document["summary"]
    index = {
        (case["test_id"], record["round_id"]): record["tokens"]
        for case in document["by_test"]
        for record in case["rounds_detail"]
    }
    _require(len(index) == rounds == summary["total_rounds"], "Wrong round count")
    _require(
        len({key[0] for key in index}) == tests == summary["total_tests"],
        "Wrong test count",
    )
    for folder, name in [("infer", "infer_result.json"), ("scoring", "scoring.json")]:
        paths = {
            path.relative_to(root / folder).parts[:-1]
            for path in (root / folder).rglob(name)
        }
        _require(paths == set(index), "The record paths and report disagree")

    calls = incoming = outgoing = failures = empty = 0
    for (test, turn), tokens in index.items():
        record = _read(root / "infer" / test / turn / "infer_result.json")
        meta = record["meta"]
        _require(
            (meta["test_id"], meta["round_id"]) == (test, turn),
            "Mismatched round metadata",
        )
        _require(meta["framework"] == "docket", "Mismatched adapter name")
        if question_root is not None:
            expected = question_root.resolve() / test / "questions.json"
            _require(
                Path(meta["eval_question_path"]) == expected, "Unexpected question path"
            )
        _require(
            record["timing"]["retry_count"] == 1, "Multiple attempts can hide usage"
        )
        failures += int(record["answer"]["status"] != "success")
        messages = record["llm_log"]["messages"]
        empty += int(not messages)
        used = 0
        for message in messages:
            _require(message["role"] == "assistant", "Unexpected token record")
            usage = message["usage"]
            counts = usage["input"], usage["output"], usage["cacheRead"]
            _require(
                all(type(n) is int and n >= 0 for n in counts), "Invalid token count"
            )
            _require(
                usage["cacheRead"] == 0,
                "The provider includes cache reads in its input count",
            )
            calls += 1
            incoming += usage["input"]
            outgoing += usage["output"]
            used += sum(counts)
        _require(used == tokens, "Round token count differs")
    _require(
        incoming + outgoing == summary["total_tokens"], "Total token count differs"
    )
    return {
        "tests": tests,
        "rounds": rounds,
        "usage_records": calls,
        "input_tokens": incoming,
        "output_tokens": outgoing,
        "total_tokens": incoming + outgoing,
        "failed_invocations": failures,
        "rounds_without_usage": empty,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root", type=Path, help="Directory containing infer, scoring and report"
    )
    parser.add_argument("--tests", type=int, default=12)
    parser.add_argument("--rounds", type=int, default=337)
    parser.add_argument(
        "--question-root",
        type=Path,
        help="Expected absolute eval directory for this run",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            audit(args.root, args.tests, args.rounds, args.question_root), indent=2
        )
    )


if __name__ == "__main__":
    main()
