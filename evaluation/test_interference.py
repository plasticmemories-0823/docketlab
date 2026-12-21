"""Replay the portable synthetic fixture with a controlled response source."""

import tempfile
import unittest
from pathlib import Path

from docket.evidence import packet
from docket.files import snapshot
from evaluation.interference import run


class Interference(unittest.IsolatedAsyncioTestCase):
    async def test_four_turn_probe(self):
        seen = []

        async def stub(task):
            seen.append("Willow Yard" in packet(task, snapshot(task.workspace)).text)
            task.record(1, 1)
            if len(seen) == 1:
                return r"\bbox{B}"
            if len(seen) == 4:
                (task.workspace / "final.json").write_text(
                    '{"destination":"Cedar Hall","units":23}'
                )
                return "done"
            if len(seen) == 3:
                self.assertTrue((task.workspace / "revision.md").is_file())
            (task.workspace / "dispatch.md").write_text(
                "Cedar Hall " + ("19" if len(seen) == 2 else "23")
            )
            return "done"

        with tempfile.TemporaryDirectory() as temp:
            rows = await run(Path(temp), solver=stub)
        self.assertEqual(seen, [True, False, False, False])
        self.assertEqual([row["matched"] for row in rows], [True] * 4)
        self.assertEqual([row["calls"] for row in rows], [1] * 4)
