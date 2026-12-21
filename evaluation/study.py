"""Compare context builders on a frozen, in-memory shipping desk."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from dataclasses import replace
from pathlib import Path

from bridge.contract import History, Task
from docket import evidence

from .corpus import BUDGETS, FAMILIES, build, cases, manifest

METHODS = ("head", "bookends", "bm25", "bm25_recent", "docket")
LOCK = Path(__file__).with_name("manifest.json")


def verify():
    recorded = json.loads(LOCK.read_text(encoding="utf-8"))
    if recorded != manifest():
        raise ValueError("Frozen corpus or labels differ from manifest.json")
    return recorded


def bm25(chunks, query, *, k1=1.2, b=0.75):
    """Rank block bodies with the positive-IDF Okapi formula and binary query terms."""
    n = len(chunks)
    terms = set(evidence.tokens(query))
    df = Counter()
    for block in chunks:
        df.update(terms & block.terms.keys())
    weights = {t: math.log1p((n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
    avg = sum(sum(block.terms.values()) for block in chunks) / max(1, n)

    def score(block):
        length = sum(block.terms.values())
        norm = k1 * (1 - b + b * length / (avg or 1))
        return math.fsum(
            weights[t] * (k1 + 1) * block.terms[t] / (block.terms[t] + norm)
            for t in sorted(weights.keys() & block.terms.keys())
        )

    return sorted(chunks, key=score, reverse=True)


def fit(ranked, budget):
    kept = []
    for block in ranked:
        body = block.render()
        cost = len(body.encode("utf8"))
        if cost <= budget:
            budget -= cost
            kept.append(body)
    return "".join(kept)


def clip(raw, budget, *, both=False):
    if budget < 3 or len(raw) <= budget or not both:
        return raw[:budget].decode("utf8", "ignore")
    start = (budget - 1) // 2
    end = budget - 1 - start
    return (
        raw[:start].decode("utf8", "ignore")
        + "\n"
        + raw[-end:].decode("utf8", "ignore")
    )


def contexts(task, docs, budgets):
    """Take only the visible inputs. No expected sentences enter a retrieval call."""
    dialogue = History(
        "main",
        "dialogue",
        max((h.updated_at for h in task.history), default=0) + 1,
        "\n".join(f"{t.role}: {t.content}" for t in task.conversation),
    )
    searchable = replace(task, history=(*task.history, dialogue), conversation=())
    chunks = list(evidence.blocks(searchable, docs))
    raw = "".join(chunk.render() for chunk in chunks).encode("utf8")
    recent = " ".join(t.content for t in task.conversation[-4:] if t.role == "user")
    lexical = bm25(chunks, task.message)
    expanded = bm25(chunks, task.message + " " + recent)
    for budget in budgets:
        yield (
            budget,
            {
                "head": clip(raw, budget),
                "bookends": clip(raw, budget, both=True),
                "bm25": fit(lexical, budget),
                "bm25_recent": fit(expanded, budget),
                "docket": evidence.packet(task, docs, budget).text,
            },
        )


def offline(*_):
    raise AssertionError("Retrieval requires no model")


def measure(text, facts, budget):
    size = len(text.encode("utf8"))
    if size > budget:
        raise ValueError(f"Budget exceeded ({size} > {budget})")
    return {
        "bytes": size,
        "missing": [key for key, line in facts.items() if line not in text],
    }


def evaluate(case):
    task = Task(
        case.message,
        Path("."),
        case.history,
        case.conversation,
        "offline",
        "",
        1.0,
        offline,
    )
    for budget, packs in contexts(task, case.docs, BUDGETS):
        yield {
            "case": case.name,
            "budget": budget,
            "required": len(case.required),
            "methods": {
                key: measure(text, case.required, budget) for key, text in packs.items()
            },
        }


def stats(rows, method):
    complete = hits = slots = used = wins = losses = 0
    for row in rows:
        item = row["methods"][method]
        full = not item["missing"]
        docket = not row["methods"]["docket"]["missing"]
        wins += docket and not full
        losses += full and not docket
        complete += full
        hits += row["required"] - len(item["missing"])
        slots += row["required"]
        used += item["bytes"]
    return {
        "complete": complete,
        "cases": len(rows),
        "sentences": hits,
        "total": slots,
        "mean_bytes": round(used / len(rows), 1),
        "docket_only": wins,
        "baseline_only": losses,
        "ties": len(rows) - wins - losses,
    }


def summary(rows):
    for budget in BUDGETS:
        selected = [row for row in rows if row["budget"] == budget]
        print(f"\n### {budget:,} UTF-8 bytes\n")
        print(
            "| Method | All present | Sentences | Mean bytes | Docket only | Other only | Tied |"
        )
        print("|---|---:|---:|---:|---:|---:|---:|")
        for key in METHODS:
            s = stats(selected, key)
            paired = (
                f"{s['docket_only']} | {s['baseline_only']} | {s['ties']}"
                if key != "docket"
                else "– | – | –"
            )
            print(
                f"| {key} | {s['complete']}/{s['cases']} | {s['sentences']}/{s['total']} | {s['mean_bytes']} | {paired} |"
            )
        print("\n| All present | Cases | " + " | ".join(METHODS) + " |")
        print("|---|---:|" + "---:|" * len(METHODS))
        for group in (*FAMILIES, "en", "zh"):
            subset = [r for r in selected if group in r["case"].split("-")[:2]]
            if subset:
                counts = [str(stats(subset, key)["complete"]) for key in METHODS]
                print(f"| {group} | {len(subset)} | " + " | ".join(counts) + " |")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--json",
        action="store_true",
        help="Include per-case missing labels and byte counts",
    )
    p.add_argument(
        "--case",
        help="Inspect one query and its designated evidence, e.g. copies-en-04",
    )
    options = p.parse_args()
    frozen = verify()
    source = Path(evidence.__file__).read_text(encoding="utf8").encode("utf8")
    digest = hashlib.sha256(source).hexdigest()
    if options.case:
        try:
            family, lang, index = options.case.split("-")
            case = build(family, lang, int(index))
        except ValueError:
            p.error("Expected family, language and index, e.g. receipt-zh-03")
        detail = {
            "message": case.message,
            "evidence": case.required,
            "rows": list(evaluate(case)),
        }
        print(json.dumps(detail, ensure_ascii=False, indent=2))
        return
    rows = [row for case in cases() for row in evaluate(case)]
    if options.json:
        print(
            json.dumps(
                {"manifest": frozen, "evidence_sha256": digest, "rows": rows},
                ensure_ascii=False,
            )
        )
    else:
        print("## Shipping desk retrieval\n")
        print(
            "All counts measure exact sentence presence in generated contexts. No model ran.\n"
        )
        print(f"Evidence module (LF) SHA-256 `{digest}`")
        summary(rows)


if __name__ == "__main__":
    main()
