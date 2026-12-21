"""Boundary behavior for the Docket engine with a synthetic local task."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

try:
    from clawarena.core.types import WorkCopy
    from clawarena.native.agent.messages import (
        CompactBoundaryMessage,
        MicrocompactBoundaryMessage,
        SystemMessage,
        ToolResultMessage,
        UserMessage,
    )
    from clawarena.native.agent.session_log import SessionLog
except ModuleNotFoundError as exc:
    if exc.name != "clawarena":
        raise
    raise unittest.SkipTest("Install ClawArena to run native bridge tests") from exc

from bridge.adapter import BridgeError, DocketEngine, NativeData
from bridge.contract import Turn


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = {
            "agents": {
                "alpha": {
                    "agent_id": "alpha",
                    "session": "day",
                    "history_sessions": ["note"],
                }
            }
        }
        self.work = WorkCopy(
            state_dir=self.root / "state",
            config_path=None,
            project_root=self.root,
            workspace_root=self.root / "documents",
            extra={"manifest": self.manifest, "manifest_dir": self.root},
        )
        self.workspace = self.work.workspace_root / "alpha"
        self.workspace.mkdir(parents=True)
        self.handler = NativeData()
        self.handler.init_session(self.work, "alpha")
        self.agent = self.work.state_dir / "alpha"
        self.log = SessionLog(self.agent / "day.jsonl")
        past = SessionLog(self.agent / "note.jsonl")
        past.append(SystemMessage(content="Invisible"))
        past.append(UserMessage(content="09:32 Order 12 was revised."))
        self.handler.apply_model_config(
            self.work,
            SimpleNamespace(model_id="toy", api_base="", api_key="unforwarded"),
        )

    async def run_one(self, solver, message="Review", **options):
        return await DocketEngine(solver).run_agent(
            options.pop("session_id", "day"),
            message,
            self.work,
            agent_id=options.pop("agent_id", "alpha"),
            **options,
        )

    async def test_scope_history_evidence_and_per_request_usage(self):
        self.log.append(SystemMessage(content="internal"))
        self.log.append(UserMessage(content="first question"))

        async def solve(task):
            task.record(8, 2)
            task.record(5, 4)
            return "Short reply"

        probe = AsyncMock(side_effect=solve)
        query = "[Previous Feedback] Received.\n\nNext question"
        first = await self.run_one(
            probe, query, timeout=20, extra_env={"TOKEN": "unforwarded"}
        )
        self.assertEqual(first.status, "success")
        task = probe.await_args.args[0]
        self.assertEqual(
            {f.name for f in fields(task)},
            {
                "workspace",
                "message",
                "history",
                "conversation",
                "model_id",
                "api_base",
                "record",
                "timeout",
            },
        )
        self.assertEqual(task.conversation, (Turn("user", "first question"),))
        self.assertEqual(task.workspace, self.workspace)
        self.assertEqual(task.message, query)
        self.assertNotIn("unforwarded", repr(self.work.extra["native_model"]))
        self.assertNotIn(
            "unforwarded", (self.work.state_dir / ".docket-model.json").read_text()
        )
        self.assertEqual(task.history[0].channel, "history")
        self.assertIn("[user]\n09:32 Order 12 was revised.", task.history[0].text)
        self.assertNotIn("Invisible", task.history[0].text)
        self.assertEqual(
            first.llm_log["messages"],
            [
                {
                    "role": "assistant",
                    "usage": {"input": 8, "output": 2, "cacheRead": 0},
                },
                {
                    "role": "assistant",
                    "usage": {"input": 5, "output": 4, "cacheRead": 0},
                },
            ],
        )
        follow = AsyncMock(return_value="offline response")
        second = await self.run_one(follow)
        self.assertEqual(second.llm_log["messages"], [])
        self.assertEqual(
            follow.await_args.args[0].conversation[-2:],
            (Turn("user", query), Turn("assistant", "Short reply")),
        )
        rows = list(self.log.iter_raw())
        self.assertEqual(rows[-1]["parent_uuid"], rows[-2]["uuid"])
        self.assertEqual((rows[-3]["input_delta"], rows[-3]["output_delta"]), (13, 6))

    async def test_main_session_compaction_and_redaction(self):
        self.log.append(UserMessage(content="prior private content"))
        self.log.append(CompactBoundaryMessage(content="Allowed recap"))
        self.log.append(ToolResultMessage(content="old text", tool_call_id="sample"))
        self.log.append(MicrocompactBoundaryMessage(redactions={"sample": "trimmed"}))
        probe = AsyncMock(return_value="Done")
        self.assertEqual((await self.run_one(probe)).status, "success")
        self.assertEqual(
            probe.await_args.args[0].conversation,
            (Turn("user", "Allowed recap"), Turn("tool_result", "trimmed")),
        )

    async def test_standalone_feedback_costs_no_tokens(self):
        probe = AsyncMock()
        event = "[Previous Feedback] Report accepted."
        result = await self.run_one(probe, event)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.llm_log["messages"], [])
        self.assertEqual(list(self.log.iter_raw())[-1]["content"], event)
        probe.assert_not_awaited()

    async def test_timeout_and_sanitized_solver_error_retain_received_usage(self):
        async def slow(task):
            task.record(10, 1)
            await asyncio.sleep(2)

        async def failed(task):
            task.record(10, 1)
            raise ValueError("never include this /private/path")

        for solve, status in ((slow, "timeout"), (failed, "failed")):
            with self.subTest(status=status):
                result = await self.run_one(solve, timeout=0.03)
                self.assertEqual(result.status, status)
                self.assertEqual(len(result.llm_log["messages"]), 1)
                self.assertNotIn("private", result.error)
                self.assertFalse(result.answer)

    async def test_forbid_nonintegral_negative_or_missing_usage(self):
        for n in (-1, True, None, 2.7):
            with self.subTest(value=n):

                async def broken(task, n=n):
                    task.record(n, 2)

                reply = await self.run_one(broken)
                self.assertEqual(reply.status, "failed")
                self.assertEqual(reply.llm_log["messages"], [])

    async def test_undeclared_agent_session_or_missing_workspace_has_no_fallback(self):
        probe = AsyncMock(return_value="no")
        for opts in (
            {"agent_id": "another"},
            {"session_id": "note"},
            {"agent_id": "../alpha"},
        ):
            with self.subTest(**opts):
                self.assertEqual((await self.run_one(probe, **opts)).status, "failed")
        self.workspace.rename(self.work.workspace_root / "other")
        with self.assertRaises(BridgeError):
            self.handler.resolve_workspace(self.work, "alpha")
        self.assertEqual((await self.run_one(probe)).status, "failed")
        probe.assert_not_awaited()

    async def test_session_index_cannot_refer_to_another_scenario(self):
        path = self.agent / "sessions.json"
        entries = json.loads(path.read_text())
        entries["note"]["session_file"] = "../another/transcript.jsonl"
        path.write_text(json.dumps(entries))
        probe = AsyncMock()
        result = await self.run_one(probe)
        self.assertEqual(result.status, "failed")
        probe.assert_not_awaited()

    async def test_workspace_link_is_not_authorized(self):
        target = self.work.workspace_root / "other"
        self.workspace.rename(target)
        if os.name == "nt":
            # Directory junctions exercise the Windows reparse-point branch
            # without requiring symbolic link privileges.
            import _winapi

            _winapi.CreateJunction(str(target), str(self.workspace))
            self.addCleanup(self.workspace.rmdir)
        else:
            self.workspace.symlink_to(target, target_is_directory=True)
        probe = AsyncMock()
        self.assertEqual((await self.run_one(probe)).status, "failed")
        probe.assert_not_awaited()

    def test_foreign_update_rejected_before_native_copy(self):
        for directory, target in (
            ("updates/other/id", "item"),
            ("updates/alpha/id", "../item"),
        ):
            with self.subTest(directory=directory, target=target):
                self.manifest["updates"] = {
                    "alpha": {
                        "id": {
                            "type": "workspace",
                            "dir": directory,
                            "files": [{"name": "text", "target": target}],
                        }
                    }
                }
                with self.assertRaises(BridgeError):
                    self.handler.execute_update("id", self.work, "alpha", "day")

    async def test_no_external_model_endpoint(self):
        solver = AsyncMock(return_value="no")
        for url in [
            "https://external.invalid/v1",
            "http://127.0.0.1@elsewhere.invalid:18761/v1",
            "http://127.0.0.1:18761/v1?token=private",
            "http://127.0.0.1:70000/v1",
            "http://localhosT:18761/v1//another",
        ]:
            with self.subTest(url=url):
                self.work.extra["native_model"]["api_base"] = url
                reply = await self.run_one(solver)
                self.assertEqual(reply.status, "failed")
                self.assertNotIn(url, reply.error)
        solver.assert_not_awaited()
