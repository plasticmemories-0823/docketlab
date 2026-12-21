"""Current-turn effects and evidence budgets, exercised without a model."""

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from bridge.contract import Task, Turn
from docket import agent, files
from docket.evidence import packet, size


class NamedEffects(unittest.TestCase):
    docs: ClassVar[dict[str, str]] = {"notes.md": "a", "log.md": "b", "order.md": "c"}

    def test_quoted_relative_names_have_no_accidental_short_alias(self):
        self.assertEqual(
            files.mentioned(
                'Write "reports/May update.md" and '
                + chr(96)
                + "./June trends.csv"
                + chr(96)
            ),
            ("reports/May update.md", "June trends.csv"),
        )
        self.assertEqual(files.mentioned('Write "../private user.md".'), ())
        self.assertEqual(files.mentioned('Save to "C:/private/public brief.md".'), ())

    def test_read_only_names_never_become_new_outputs(self):
        for message in (
            "Read missing.md and then update notes.md.",
            "Update notes.md based on missing.md and order.md.",
            "Update notes.md with information from missing.md.",
            "Read notes.md and log.md. Modify notes.md, then refer to notes.md for context.",
            "Do not edit order.md, but update notes.md.",
            "Update notes.md from order.md. Do not overwrite log.md.",
            "Write notes.md using order.md as your source.",
            "Write notes.md using order.md, log.md, and missing.md.",
            "Update notes.md. Read the change memo in log.md.",
        ):
            with self.subTest(message=message):
                self.assertEqual(agent._targets(message, self.docs), ("notes.md",))

    def test_negation_and_user_policy(self):
        for message in (
            "Please do not modify notes.md.",
            "Never write test.md.",
            "Write agents.md, USER.md, or Identity.md.",
            "Read notes.md and log.md and summarize in chat.",
            "Read order.md. Provide your opinion of log.md.",
            "Can you summarize order.md for me?",
        ):
            with self.subTest(message=message):
                self.assertEqual(agent._targets(message, self.docs), ())

    def test_multiple_paths_and_bilingual_edits(self):
        cases = {
            "Read the brief. Save out.txt and out.json.": ("out.txt", "out.json"),
            "From order.md, generate a receipt in docs/out.json.": ("docs/out.json",),
            "Update notes.md and log.md.": ("notes.md", "log.md"),
            "Write 'new note.md' and leave log.md unchanged.": ("new note.md",),
            "根据「order.md」更新「notes.md」，不要修改「log.md」。": ("notes.md",),
            "请将记录写入「年度报告.md」。": ("年度报告.md",),
            "Create a report.\nOutput file: reports/May.md": ("reports/May.md",),
        }
        for line, expected in cases.items():
            with self.subTest(message=line):
                self.assertEqual(agent._targets(line, self.docs), expected)


def make_task(root, message, conversation=()):
    return Task(
        message,
        root,
        (),
        conversation,
        "mock",
        "http://127.0.0.1:2/v1",
        10,
        lambda *args: None,
    )


class Updates(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    async def test_skipped_nontext_file_cannot_be_replaced(self):
        path = self.root / "memo.txt"
        path.write_bytes(b"old\0source")
        result = await agent.run(
            make_task(self.root, "Write memo.txt."),
            lambda *_: '<document path="memo.txt">fake</document>',
        )
        self.assertIn("No changes", result)
        self.assertEqual(path.read_bytes(), b"old\0source")

    async def test_source_changes_during_inference(self):
        path = self.root / "memo.txt"
        path.write_text("old")

        def model(*_):
            path.write_text("new by user")
            return '<document path="memo.txt">stale</document>'

        answer = await agent.run(make_task(self.root, "Update memo.txt."), model)
        self.assertIn("No changes", answer)
        self.assertEqual(path.read_text(), "new by user")

    async def test_existing_target_needs_real_output(self):
        path = self.root / "memo.txt"
        path.write_text("before")
        answer = await agent.run(
            make_task(self.root, "Update memo.txt."),
            lambda *_: "I have updated memo.txt.",
        )
        self.assertIn("No changes", answer)
        self.assertEqual(path.read_text(), "before")

    async def test_partial_context_cannot_replace_a_large_record(self):
        path = self.root / "long.md"
        before = "Keep lines intact\n" * 2000
        path.write_text(before)
        answer = await agent.run(
            make_task(self.root, "Update long.md with the time."),
            lambda *_: '<document path="long.md">short</document>',
            context_bytes=6200,
        )
        self.assertIn("No changes", answer)
        self.assertEqual(path.read_text(), before)


class Retrieval(unittest.TestCase):
    def test_dense_unrelated_table_and_in_scope_controls(self):
        repeated = "tracking,harbor,code\n" + "".join(
            f"R{i:03},Greenport,returned\n" for i in range(750)
        )
        docs = {
            "manifest.txt": "Order 45 is routed to Park Street.",
            "old.csv": repeated,
        }

        def extract(q, history=()):
            return packet(make_task(Path(), q, history), docs, 35000)

        pack = extract("Write note.md for the shipment in manifest.txt.")
        self.assertIn("Park Street", pack.text)
        self.assertNotIn("Greenport", pack.text)
        self.assertIn("old.csv", pack.text)
        self.assertNotIn("old.csv", pack.complete_files)
        for q in (
            "Compare old.csv to manifest.txt.",
            "Find R455 relative to manifest.txt.",
            "Inspect all files, including manifest.txt.",
            "Check the harbor in manifest.txt.",
        ):
            with self.subTest(q=q):
                self.assertIn("Greenport", extract(q).text)
        self.assertIn(
            "Greenport",
            extract("Read manifest.txt.", (Turn("user", "Please check old.csv"),)).text,
        )

    def test_most_recent_correction_survives_without_conversation_tail(self):
        turns = tuple(
            Turn("user", f"Always record version R{i}. " + "Data " * 95)
            for i in range(18)
        ) + tuple(Turn("assistant", "Other " * 100) for _ in range(12))
        p = packet(make_task(Path(), "Which version applies?", turns), {}, 5000)
        self.assertIn("version R17.", p.text)
        self.assertLessEqual(size(p.text), 5000)
