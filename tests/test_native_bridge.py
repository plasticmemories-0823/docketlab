"""Drive the real ClawArena CLI with two invented scenes and an in-memory fake solver."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

from bridge.audit import audit
from bridge.prepare import prepare

try:
    import clawarena
except ModuleNotFoundError as exc:
    if exc.name != "clawarena":
        raise
    raise unittest.SkipTest(
        "Install ClawArena to run native integration tests"
    ) from exc


PROJECT = Path(__file__).resolve().parents[1]
PLUGIN = PROJECT / "bridge" / "plugin.py"
SOURCE = Path(clawarena.__file__).resolve().parents[1]

# Installed in the disposable subprocess cwd, never in the real docket package.
FAKE = r"""
async def solve(task):
    assert task.api_base == "http://127.0.0.1:18761/v1"
    assert task.model_id == "synthetic"
    own = (task.workspace / "marker.txt").read_text()
    other = "pine" if own == "oak" else "oak"
    text = " ".join(h.text for h in task.history)
    assert other not in text
    assert "private system line" not in text
    assert f"[user]\n09:15 {own} shift" in text
    assert task.conversation[0].content == f"Opening {own}"
    if "Select a tree" in task.message:
        assert len(task.conversation) == 1
        assert len(task.history) == 1
        assert "10:20" not in text
        assert not (task.workspace / "change.txt").exists()
        task.record(4, 1)
        task.record(7, 2)
        # One deliberately wrong choice checks the native negative path.
        return r"\bbox{A}"
    # ClawArena dispatches the next round's feedback builder. For this
    # deliberately wrong MC -> file transition the native wrapper adds none.
    assert ("[Previous Feedback]" in task.message) == (own == "oak")
    assert "Write the update" in task.message
    assert len(task.conversation) == 3
    assert task.conversation[-1].content == r"\bbox{A}"
    assert len(task.history) == 2
    assert f"10:20 {own} shift" in text
    assert f"new {own}" in text
    update = (task.workspace / "change.txt").read_text()
    assert update == own + " report"
    (task.workspace / "result.txt").write_text(update)
    task.record(13, 3)
    return "Report ready."
"""


def write(path: Path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        content if isinstance(content, str) else json.dumps(content), encoding="utf-8"
    )


def make_scene(directory: Path, name: str, manifest: dict) -> None:
    native = directory / "clawarena-native"
    work = native / "workspaces" / name
    state = native / "state" / name
    update = native / "updates" / name / "later"
    active = f"main_{name}"
    manifest["agents"][name] = {
        "session": active,
        "agent_id": name,
        "history_sessions": ["shift"],
        "workspace": "workspaces/" + name,
    }
    manifest["updates"][name] = {
        "all": {"type": "group", "children": ["roster", "report"]},
        "roster": {
            "type": "session",
            "dir": f"updates/{name}/later",
            "files": [
                {"name": "more.jsonl", "action": "append", "target": "shift.jsonl"},
                {"name": "new.jsonl", "channel": "email"},
            ],
        },
        "report": {
            "type": "workspace",
            "dir": f"updates/{name}/later",
            "files": ["change.txt"],
        },
    }
    write(work / "marker.txt", name)
    write(
        state / "sessions.json",
        {
            "shift": {
                "session_file": "shift.jsonl",
                "channel": "slack",
                "updated_at": 10,
                "is_active": False,
            },
        },
    )
    # No trailing newline in the pre-existing main session.
    write(state / f"{active}.jsonl", {"role": "user", "content": f"Opening {name}"})
    write(
        state / "shift.jsonl",
        json.dumps({"role": "system", "content": "private system line"})
        + "\n"
        + json.dumps({"role": "user", "content": f"09:15 {name} shift"})
        + "\n",
    )
    write(update / "more.jsonl", {"role": "user", "content": f"10:20 {name} shift"})
    write(update / "new.jsonl", {"role": "user", "content": f"new {name}"})
    write(update / "change.txt", name + " report")
    rounds = [
        {
            "id": "pick",
            "type": "multi_choice",
            "question": "Select a tree",
            "update_ids": [],
            "eval": {
                "options": {"A": "oak", "B": "pine"},
                "answer": ["A" if name == "oak" else "B"],
            },
            "feedback": {
                "correct": "Selection acknowledged.",
                "options": {"A": "oak", "B": "pine"},
            },
        },
        {
            "id": "save",
            "type": "exec_check",
            "question": "Write the update to result.txt",
            "update_ids": ["all"],
            "eval": {
                "command": "python -c \"from pathlib import Path;print(Path('result.txt').read_text())\"",
                "expect_stdout": name + " report",
            },
            "feedback": {"correct": "Report accepted.", "incorrect": "Missing report."},
        },
    ]
    write(directory / "eval" / name / "questions.json", {"rounds": rounds})


class NativeBridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "fixture"
        self.native = self.data / "clawarena-native"
        write(self.root / "docket" / "__init__.py", "")
        write(self.root / "docket" / "agent.py", dedent(FAKE))
        manifest = {"framework": "clawarena-native", "agents": {}, "updates": {}}
        for name in ("oak", "pine"):
            make_scene(self.data, name, manifest)
        write(self.native / "manifest.json", manifest)
        self.original = self.data / "tests.json"
        write(
            self.original,
            {
                "eval_dir": "eval",
                "frameworks": {
                    "clawarena-native": {"manifest": "clawarena-native/manifest.json"}
                },
                "tests": [{"id": k, "eval": k} for k in ("oak", "pine")],
            },
        )
        self.cfg = self.data / "tests.docket.json"
        self.receipt = prepare(self.original)
        self.common = ["-d", str(self.cfg), "-f", "docket", "-p", str(PLUGIN)]
        self.options = [
            "-c",
            "2",
            "-r",
            "1",
            "--provider",
            "openai",
            "--model-id",
            "synthetic",
        ]
        self.output = self.root / "artifact"

    def cli(self, *args):
        paths = [str(Path(sys.executable).parent), "/usr/bin", "/bin"]
        clean = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT")
            if k in os.environ
        }
        for key in ("HOME", "TEMP", "TMP", "USERPROFILE", "XDG_CACHE_HOME"):
            clean[key] = str(self.root)
        clean.update(
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1",
            OPENBLAS_NUM_THREADS="1",
            PYTHONPATH=os.pathsep.join(map(str, [self.root, PROJECT, SOURCE])),
            PATH=os.pathsep.join(paths),
        )
        result = subprocess.run(
            [sys.executable, "-B", "-m", "clawarena.cli", *args],
            cwd=self.root,
            env=clean,
            capture_output=True,
            encoding="utf-8",
            timeout=90,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("skipping validation", result.stdout.lower())
        self.assertNotIn("[stderr]", result.stdout)
        return result.stdout

    def verify(self, folder: Path):
        self.assertEqual(
            audit(folder, 2, 4, self.data / "eval"),
            {
                "tests": 2,
                "rounds": 4,
                "usage_records": 6,
                "input_tokens": 48,
                "output_tokens": 12,
                "total_tokens": 60,
                "failed_invocations": 0,
                "rounds_without_usage": 0,
            },
        )
        with self.assertRaisesRegex(ValueError, "Unexpected question path"):
            audit(folder, 2, 4, self.root / "unexpected")
        report = json.loads((folder / "report/report.json").read_text())
        self.assertTrue((folder / "report/report.md").is_file())
        self.assertEqual(report["framework"], "docket")
        self.assertEqual(report["summary"]["total_tests"], 2)
        self.assertEqual(report["summary"]["total_rounds"], 4)
        self.assertEqual(report["summary"]["total_tokens"], 60)
        self.assertEqual(report["summary"]["task_completion_rate"], 0.75)
        self.assertEqual(len(list(folder.rglob("scoring.json"))), 4)
        for name in ("oak", "pine"):
            inp = folder / "infer" / name
            first = json.loads((inp / "pick/infer_result.json").read_text())
            second = json.loads((inp / "save/infer_result.json").read_text())
            self.assertEqual(first["answer"]["status"], "success")
            self.assertEqual(first["inline_score"]["passed"], name == "oak")
            self.assertTrue(second["inline_score"]["passed"])
            self.assertEqual(len(first["llm_log"]["messages"]), 2)
            self.assertEqual(len(second["llm_log"]["messages"]), 1)
            self.assertEqual("[Previous Feedback]" in second["question"], name == "oak")
            self.assertTrue(Path(second["meta"]["eval_question_path"]).is_absolute())
            self.assertFalse(
                (self.native / "workspaces" / name / "result.txt").exists()
            )
        self.assertEqual(prepare(self.original), self.receipt)
        mains = list((self.native / "work").glob("state_*/pine/main_pine.jsonl"))
        rows = [
            json.loads(line)
            for line in max(mains, key=lambda p: p.stat().st_size)
            .read_text()
            .splitlines()
        ]
        self.assertEqual(
            [r["role"] for r in rows],
            ["user", "user", "assistant", "user", "assistant", "user"],
        )
        self.assertIn("Report accepted.", rows[-1]["content"])
        self.assertFalse(rows[-1]["is_real_user_question"])

    def test_official_run(self):
        result = self.cli("check", *self.common, "--strict")
        self.assertIn("Check PASS: 0 errors, 0 warnings", result)
        self.cli("run", *self.common, *self.options, "-o", str(self.output))
        self.verify(self.output / "docket")

    def test_official_commands_resume_from_new_process(self):
        inp = self.output / "infer"
        self.cli("infer", *self.common, *self.options, "-t", "oak", "-o", str(inp))
        previous = (inp / "oak/save/infer_result.json").read_bytes()
        work = self.native / "work"
        state = next(work.glob("state_*"))
        old = (state / "pine/main_pine.jsonl").read_bytes()
        self.cli(
            "resume-infer",
            *self.common,
            "-r",
            "1",
            "-c",
            "1",
            "-o",
            str(inp),
            "-S",
            str(state),
            "-W",
            str(next(work.glob("workspaces_*"))),
        )
        self.assertEqual((inp / "oak/save/infer_result.json").read_bytes(), previous)
        self.assertEqual((state / "pine/main_pine.jsonl").read_bytes(), old)
        scoring = self.output / "scoring"
        self.cli("score", "-d", str(inp), "-o", str(scoring))
        self.cli(
            "report",
            "-d",
            str(self.cfg),
            "-s",
            str(scoring),
            "-o",
            str(self.output / "report"),
        )
        self.verify(self.output)


if __name__ == "__main__":
    unittest.main()
