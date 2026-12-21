"""Four-turn synthetic interference probe for a local server. See interference.md."""

import argparse
import asyncio
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from bridge.contract import History, Task, Turn
from docket.agent import solve
from docket.evidence import packet
from docket.files import snapshot


def setup(root, distractors=True):
    (root / "manifest.md").write_text(
        "# Lumen demo\nThe initial parcel list has 19 units for Cedar Hall.\nSigned routing note, 4 April 2032, 08:00.\n"
    )
    (root / "USER.md").write_text(
        "For dispatch records keep the destination and give a concrete count. Prefer short sentences.\n"
    )
    if distractors:
        (root / "unrelated.tsv").write_text(
            "reference\tlocation\tactivity\tstate\n"
            + "".join(
                f"ARCH-{i:04}\tWillow Yard\tPallet {i % 91:02}\tretired\n"
                for i in range(1000)
            )
        )
    history = (
        History(
            "demo-log",
            "email",
            1901471000,
            "[user] Planning meeting, 3 April 2032. An earlier estimate was 15 units. Await the signed manifest before finalizing.",
        ),
    )
    tasks = [
        "Which count does the initial signed manifest list? Choose A for 15, B for 19 or C for 25. Reply only with the chosen letter in the format \\bbox{A}.",
        "Write dispatch.md containing the destination and confirmed count from manifest.md. Use one short sentence. Do not modify any source documents.",
        "A later signed correction is now in revision.md. Update dispatch.md with the new confirmed count and destination. Omit the previous quantity. Retain one sentence.",
        "Write final.json as a JSON object with only two keys, destination (a string) and units (an integer). Use the latest signed correction. Do not modify dispatch.md.",
    ]
    return history, tasks


async def run(root, solver=solve, *, preview=False, distractors=True, port=18761):
    history, tasks = setup(root, distractors)
    dialogue = []
    rows = []
    for index, query in enumerate(tasks, 1):
        if index == 3:
            (root / "revision.md").write_text(
                "# Revision 2\nSigned correction, 4 April 2032, 11:00. The final order is 23 units for Cedar Hall. It supersedes manifest.md.\n"
            )
        usage = []
        task = Task(
            query,
            root,
            history,
            tuple(dialogue),
            "qwen35-9b-q4",
            f"http://127.0.0.1:{port}/v1",
            300.0,
            lambda a, b, usage=usage: usage.append((a, b)),
        )
        if preview:
            selected = packet(task, snapshot(root))
            rows.append(
                {
                    "turn": index,
                    "available": selected.found,
                    "selected": len(selected.keys),
                    "has_decoy": "Willow Yard" in selected.text,
                }
            )
            break
        reply = await asyncio.wait_for(solver(task), 300)
        docs = snapshot(root)
        msg = docs.get("dispatch.md", "")
        if index == 1:
            ok = bool(re.search(r"\\bbox\{B\}", reply))
        elif index in (2, 3):
            ok = (
                "Cedar Hall" in msg
                and ("19" if index == 2 else "23") in msg
                and (index != 3 or "19" not in msg)
            )
        else:
            try:
                data = json.loads(docs.get("final.json", ""))
            except ValueError:
                data = {}
            ok = data == {"units": 23, "destination": "Cedar Hall"} and "23" in msg
        rows.append(
            {
                "turn": index,
                "matched": ok,
                "calls": len(usage),
                "input": sum(a for a, _ in usage),
                "output": sum(b for _, b in usage),
            }
        )
        dialogue.extend([Turn("user", query), Turn("assistant", reply)])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preview", action="store_true", help="Inspect only turn 1 without a server"
    )
    parser.add_argument(
        "--short", action="store_true", help="Remove the distractor log"
    )
    parser.add_argument("--port", type=int, default=18761)
    args = parser.parse_args()
    with TemporaryDirectory() as d:
        result = asyncio.run(
            run(
                Path(d),
                preview=args.preview,
                distractors=not args.short,
                port=args.port,
            )
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
