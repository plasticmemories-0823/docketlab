from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docket.__main__ import execute, parser, read_history


class StandaloneTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.work = self.base / "task"
        self.work.mkdir()
        (self.work / "note.md").write_text("old", encoding="utf-8")

    def args(self, *extra):
        return parser().parse_args([str(self.work), "Update note.md", *extra])

    async def test_source_is_not_edited(self):
        async def solver(task, context_bytes):
            self.assertNotEqual(task.workspace, self.work)
            (task.workspace / "note.md").write_text("new", encoding="utf-8")
            task.record(18, 9)
            return "Edited"

        out = self.base / "done"
        result = await execute(self.args("--out", str(out)), solver=solver)
        self.assertEqual((out / "note.md").read_text(), "new")
        self.assertEqual((self.work / "note.md").read_text(), "old")
        self.assertEqual(result["usage"]["prompt_tokens"], 18)
        self.assertEqual(result["saved"], ["note.md"])
        with self.assertRaises(ValueError):
            await execute(self.args("--out", str(out)), solver=solver)

    async def test_zero_write_mode(self):
        async def solver(task, context_bytes):
            (task.workspace / "note.md").write_text("new", encoding="utf-8")
            return "ok"

        result = await execute(self.args(), solver=solver)
        self.assertEqual(result["unsaved_documents"], {"note.md": "new"})
        self.assertEqual(result["saved"], [])
        self.assertEqual(list(self.base.iterdir()), [self.work])

    async def test_preview(self):
        result = await execute(self.args("--preview"))
        self.assertIn("old", result["preview"])
        self.assertNotIn("usage", result)

    async def test_block_output_in_inputs(self):
        with self.assertRaises(ValueError):
            await execute(self.args("--out", str(self.work / "oops")))

    def test_history_jsonl(self):
        history = self.base / "history.jsonl"
        history.write_text(
            '{"text":"old","updated_at":1,"session_id":"one","channel":"notes"}\n',
            encoding="utf8",
        )
        self.assertEqual(read_history(history)[0].text, "old")
        history.write_text('{"text":"missing fields"}', encoding="utf8")
        with self.assertRaises(ValueError):
            read_history(history)
