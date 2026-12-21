from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from bridge.contract import History, Task, Turn
from docket import agent, files
from docket.evidence import packet, size, slices, tokens
from docket.model import ContextFull, complete


class Fixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.meters = []
        self.task = Task(
            "Read the ledger and report the confirmed price.",
            self.root,
            (),
            (),
            "trial",
            "http://127.0.0.1:18761/v1",
            15,
            lambda a, b: self.meters.append((a, b)),
        )


class Storage(Fixture, unittest.TestCase):
    def test_portable_names(self):
        for name in [
            "missing",
            "x.exe",
            "/root.md",
            "c:/test.md",
            "../bad.md",
            "data/../file.json",
            ".secrets/a.txt",
            "log.err",
            "a\\b.txt",
            "con.json",
            "/tmp/a.txt",
            "x//y.txt",
        ]:
            with self.subTest(name=name), self.assertRaises(files.FileProblem):
                files.clean_name(name)
        self.assertEqual(files.clean_name("./outputs/中文.md"), "outputs/中文.md")
        self.assertEqual(files.mentioned("write the report to ../secret.md"), ())
        self.assertEqual(
            files.mentioned("Save in docs/trial-2.json."), ("docs/trial-2.json",)
        )

    def test_unreadable_and_hidden(self):
        for name, data in [
            ("name.md", b"kept"),
            (".secret.md", b"foo"),
            ("binary.txt", b"a\x00b"),
            ("encoding.csv", b"\xff"),
            ("app.exe", b"x"),
        ]:
            (self.root / name).write_bytes(data)
        self.assertEqual(files.snapshot(self.root), {"name.md": "kept"})

    def test_hardlinks(self):
        (self.root / "one.txt").write_text("outside")
        os.link(self.root / "one.txt", self.root / "two.txt")
        self.assertEqual(files.snapshot(self.root), {})
        with self.assertRaises(files.FileProblem):
            files.apply(self.root, {"two.txt": "new"}, ("two.txt",))

    @unittest.skipIf(
        os.name == "nt", "Symbolic links require a different Windows account policy"
    )
    def test_symlinked_parent(self):
        with tempfile.TemporaryDirectory() as out:
            (self.root / "folder").symlink_to(out, target_is_directory=True)
            with self.assertRaises(files.FileProblem):
                files.apply(self.root, {"folder/item.txt": "no"}, ("folder/item.txt",))
            self.assertEqual(list(Path(out).iterdir()), [])

    def test_readback_and_bad_batch(self):
        files.apply(self.root, {"item.txt": "before"}, ("item.txt",))
        with self.assertRaises(files.FileProblem):
            files.apply(
                self.root,
                {"item.txt": "after", "bad.json": "oops"},
                ("item.txt", "bad.json"),
            )
        self.assertEqual((self.root / "item.txt").read_text(), "before")
        for filename, content in [
            ("a.json", "NaN"),
            ("x.csv", "a,b\n1"),
            ("x.jsonl", "{}\n]"),
        ]:
            with self.subTest(name=filename), self.assertRaises(files.FileProblem):
                files.validate_document(filename, content)
        files.apply(self.root, {"dir/names.csv": "a,b\n1,2\n"}, ("dir/names.csv",))
        self.assertEqual(files.snapshot(self.root)["dir/names.csv"], "a,b\n1,2\n")

    def test_rollback(self):
        files.apply(self.root, {"original.txt": "old"}, ("original.txt",))
        original = files._replace

        def fail(path, data):
            if path.name == "third.txt":
                raise OSError("Injected write failure")
            original(path, data)

        with patch.object(files, "_replace", fail), self.assertRaises(OSError):
            bundle = {"original.txt": "new", "second.txt": "new", "third.txt": "new"}
            files.apply(self.root, bundle, tuple(bundle))
        self.assertEqual(files.snapshot(self.root), {"original.txt": "old"})

    def test_do_not_overwrite_record_merely_referenced(self):
        docs = {"rules.md": "a", "source.md": "s", "report.md": "r"}
        self.assertEqual(
            agent._targets("Read source.md then update report.md.", docs),
            ("report.md",),
        )
        self.assertEqual(
            agent._targets("Write summary.txt based on source.md", docs),
            ("summary.txt",),
        )
        self.assertEqual(agent._targets("What did the memo say in notes.md?", docs), ())
        self.assertEqual(agent._targets("Update USER.md", docs), ())
        self.assertEqual(
            agent._targets("Do not modify source.md. Write report.md.", docs),
            ("report.md",),
        )


class Evidence(Fixture, unittest.TestCase):
    def test_compound_ids_and_chinese(self):
        found = set(tokens("通知 计划有变 SX-193.24 FINAL"))
        self.assertTrue({"计划", "有变", "sx-193.24", "193", "24"} <= found)
        long = "高温" * 4500
        groups = list(slices(long))
        self.assertGreater(len(groups), 5)
        self.assertTrue(all(size(g) <= 1240 for _, g in groups))

    def test_refresh_and_diversity(self):
        history = (
            History(
                "meet", "office", 2, "[user] SX-193.24 originally estimated at $11."
            ),
            History(
                "audit", "email", 3, "[user] Revised estimate for SX-193.24 now $17."
            ),
        )
        dialogs = (
            Turn("user", "From now on, preserve EUR labels."),
            Turn("assistant", "I'll remember."),
        )
        task = replace(
            self.task,
            message="What happened to SX-193.24? Give an evidence-based estimate.",
            history=history,
            conversation=dialogs,
        )
        docs = {
            "cash.md": "As of 2 pm, SX-193.24 costs $17.",
            "noise.txt": "Irrelevant meeting notes.\n" * 900,
        }
        p = packet(task, docs, 7800)
        self.assertLessEqual(size(p.text), 7800)
        self.assertGreaterEqual(p.source_count, 3)
        self.assertIn("EUR labels", p.text)
        for phrase in ["$11", "$17", "cash.md", "audit"]:
            self.assertIn(phrase, p.text)
        self.assertEqual(p, packet(task, docs, 7800))
        docs["cash.md"] = "Revised on Tuesday. SX-193.24 is now $23."
        q = packet(task, docs, 7800)
        self.assertIn("$23", q.text)
        self.assertNotIn("costs $17", q.text)

    def test_budget_on_size_skew(self):
        docs = {
            "all.csv": "aa,bb,cc\n" + ("a,b,c\n" * 100000),
            "key.txt": "final price: 181",
        }
        task = replace(
            self.task,
            history=(History("tiny", "im", 400, "Final price changed to 182"),),
        )
        p = packet(task, docs, 6000)
        self.assertIn("182", p.text)
        self.assertIn("181", p.text)
        self.assertLessEqual(size(p.text), 6000)

    def test_latest_standing_requests_stay_in_context(self):
        old = tuple(
            Turn("user", f"Always preserve reference ID {n:03} " + "topic " * 100)
            for n in range(70)
        )
        task = replace(self.task, conversation=old)
        context = packet(task, {}, 5700).text
        self.assertIn("069", context)
        self.assertLessEqual(size(context), 5700)


class Solver(Fixture, unittest.IsolatedAsyncioTestCase):
    async def test_multi_choice(self):
        q = "Select all true options.\nA. Red\nB. Blue\nC. Black\nUse \\bbox{letters}."
        result = await agent.run(
            replace(self.task, message=q), lambda *_: r"\boxed{C, A}"
        )
        self.assertEqual(result, r"\bbox{C,A}")
        self.assertEqual(files.snapshot(self.root), {})

    async def test_rejected_guess_no_guessing(self):
        q = "Select one option.\nA. Red\nB. Blue\nUse \\bbox{...}."
        result = await agent.run(replace(self.task, message=q), lambda *_: "Bad")
        self.assertTrue(result.startswith("No changes"), result)

    async def test_text_only(self):
        calls = []

        def fake(_, messages, __, ___):
            calls.append(messages)
            return "The corrected amount was 42."

        self.assertIn("42", await agent.run(self.task, fake))
        self.assertEqual(len(calls), 1)
        self.assertEqual(files.snapshot(self.root), {})

    async def test_output_grammar_repair(self):
        drafts = iter(
            [
                "This is a report.",
                '<document path="a/event.json">{"quarter":3}</document>',
            ]
        )
        result = await agent.run(
            replace(self.task, message="Generate the summary in a/event.json."),
            lambda *_: next(drafts),
        )
        self.assertIn("a/event.json", result)
        self.assertEqual(
            json.loads((self.root / "a/event.json").read_text()), {"quarter": 3}
        )

    async def test_unrequested_write_rejected(self):
        def fake(*args):
            return '<document path="stranger.md">miss</document>'

        result = await agent.run(
            replace(self.task, message="Please write update.md"), fake
        )
        self.assertEqual(files.snapshot(self.root), {})
        self.assertTrue(result.startswith("No changes"))

    async def test_duplicate_paths(self):
        text = '<document path="a.md">A</document><document path="a.md">B</document>'
        result = await agent.run(
            replace(self.task, message="Write a.md"), lambda *_: text
        )
        self.assertTrue(result.startswith("No changes"))
        self.assertEqual(files.snapshot(self.root), {})

    async def test_repack(self):
        (self.root / "notes.md").write_text("Price note\n" * 6000)
        sizes = []

        def fake(task, messages, max_tokens, left):
            sizes.append(size(messages[-1]["content"]))
            if len(sizes) == 1:
                raise ContextFull("shorter")
            return "ok"

        self.assertEqual(await agent.run(self.task, fake), "ok")
        self.assertLess(sizes[1], sizes[0])


class Client(Fixture, unittest.TestCase):
    def test_endpoint_isolation(self):
        for address in [
            "https://example.org/v1",
            "http://localhost:9980/v2",
            "http://127.0.0.1:80/v1?k=1",
            "http://u:p@127.0.0.1:1888/v1",
        ]:
            with self.subTest(url=address), self.assertRaises(ValueError):
                complete(replace(self.task, api_base=address), [], 10, 3)

    def test_usage_matches_provider(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [{"message": {"content": "demo"}}],
                            "usage": {"prompt_tokens": 101, "completion_tokens": 5},
                        }
                    ).encode()
                )

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                task = replace(
                    self.task, api_base=f"http://127.0.0.1:{http.server_port}/v1"
                )
                self.assertEqual(complete(task, [], 42, 3), "demo")
                self.assertEqual(self.meters, [(101, 5)])
            finally:
                http.shutdown()
                thread.join(5)


if __name__ == "__main__":
    unittest.main()
