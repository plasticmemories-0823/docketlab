"""Local model bridge. ClawArena owns question formatting, feedback and scoring."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path, PureWindowsPath

from clawarena.core.types import AgentResult, WorkCopy
from clawarena.data_handlers.clawarena_native.handler import ClawArenaNativeDataHandler
from clawarena.engines.base import AgentEngine
from clawarena.native.agent.messages import (
    AssistantMessage,
    UserMessage,
    apply_microcompact_redactions,
    messages_after_last_compact,
)
from clawarena.native.agent.session_history import SessionHistoryStore
from clawarena.native.agent.session_log import SessionLog
from clawarena.prompts import standalone_feedback

from bridge.contract import History, Task, Turn

DEFAULT_BASE = "http://127.0.0.1:18761/v1"
_MODEL_FILE = ".docket-model.json"
Solver = Callable[[Task], Awaitable[str]]


class BridgeError(RuntimeError):
    """A diagnostic safe to include in a public inference record."""


def _name(name: str) -> str:
    if (
        not isinstance(name, str)
        or name in {"", ".", ".."}
        or name.rstrip(". ") != name
        or re.search(r"[/\\:\x00-\x1f]", name)
        or PureWindowsPath(name).is_reserved()
    ):
        raise BridgeError("Invalid workspace or session component")
    return name


def _path(root: Path, relative: str) -> Path:
    """Validate all path components before handing locations to native helpers."""
    child = root
    for component in relative.split("/"):
        child = child / _name(component)
        if child.is_symlink() or child.is_junction():
            raise BridgeError("Links are not allowed inside an isolated data copy")
    return child


def _ordinary_tree(root: Path) -> None:
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise BridgeError("Missing or linked workspace or state directory")
    for path in root.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise BridgeError("Links are not allowed inside an isolated data copy")


def _identity(manifest: dict, test_id: str) -> tuple[str, str]:
    agent = manifest["agents"].get(_name(test_id))
    if not agent or agent.get("agent_id", test_id) != test_id:
        raise BridgeError("Missing or inconsistent scenario identity")
    return test_id, _name(agent["session"])


def _model(model_id: str, api_base: str) -> dict[str, str]:
    if not isinstance(model_id, str) or not model_id.strip():
        raise BridgeError("Set an explicit local model ID")
    base = api_base or DEFAULT_BASE
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):([0-9]{1,5})/v1/?", base)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise BridgeError("Expected a loopback HTTP endpoint ending in /v1")
    return {"model_id": model_id, "api_base": f"http://127.0.0.1:{int(match[1])}/v1"}


class NativeData(ClawArenaNativeDataHandler):
    """Keep the native storage layout. Refuse its all-workspaces fallback."""

    name = "docket"

    def load_manifest(self, manifest_path):
        manifest = super().load_manifest(manifest_path)
        seen = set()
        for test_id, agent in manifest["agents"].items():
            aid, active = _identity(manifest, test_id)
            if aid.casefold() in seen:
                raise BridgeError("Duplicate agent directory")
            seen.add(aid.casefold())
            for sid in agent.get("history_sessions") or ():
                if _name(sid).casefold() == active.casefold():
                    raise BridgeError("An active session cannot also be historical")
        return manifest

    def prepare_work_copy(self, manifest, manifest_dir, project_root):
        for name in ("state", "workspaces"):
            root = _path(manifest_dir, _name(manifest.get(name + "_dir", name)))
            _ordinary_tree(root)
        _path(manifest_dir, "work")
        return super().prepare_work_copy(manifest, manifest_dir, project_root)

    def rebuild_work_copy(
        self,
        manifest,
        manifest_dir,
        project_root,
        state_dir,
        workspace_dir,
        inplace=False,
    ):
        if workspace_dir is None or inplace:
            raise BridgeError(
                "Resume requires a matching workspace copy and a new work directory"
            )
        _ordinary_tree(state_dir)
        _ordinary_tree(workspace_dir)
        _path(manifest_dir, "work")
        work = super().rebuild_work_copy(
            manifest, manifest_dir, project_root, state_dir, workspace_dir
        )
        config = json.loads((work.state_dir / _MODEL_FILE).read_text(encoding="utf-8"))
        work.extra["native_model"] = _model(config["model_id"], config["api_base"])
        return work

    def apply_model_config(self, work_copy, model):
        # Native resume-infer does not repeat model configuration. Persist only
        # these two fields in the private scratch state, outside every agent.
        config = _model(model.model_id, model.api_base)
        work_copy.extra["native_model"] = config
        with (work_copy.state_dir / _MODEL_FILE).open("x", encoding="utf-8") as stream:
            json.dump(config, stream)

    def resolve_workspace(self, work_copy, test_id):
        return _workspace(work_copy, test_id)

    def execute_update(self, update_id, work_copy, test_id, session_id):
        # Inspect only the paths of this already-dispatched update. The native
        # handler implements group expansion, file operations and registration.
        manifest = work_copy.extra["manifest"]
        aid, active = _identity(manifest, test_id)
        if session_id != active:
            raise BridgeError("Update belongs to another session")
        updates = manifest.get("updates", {}).get(test_id, {})
        for _, item in self._resolve_update_entries(updates, update_id):
            source = _path(work_copy.extra["manifest_dir"], item["dir"])
            base = _path(
                work_copy.extra["manifest_dir"], manifest.get("updates_dir", "updates")
            )
            if not source.is_relative_to(base / aid):
                raise BridgeError("Update source is outside the current scenario")
            for entry in item.get("files", []):
                name, _, target = self._norm_file_item(entry)
                _path(source, name)
                if item["type"] == "session":
                    _path(work_copy.state_dir / aid, _name(target))
                else:
                    _path(self.resolve_workspace(work_copy, test_id), target)
        return super().execute_update(update_id, work_copy, test_id, session_id)


def _workspace(work: WorkCopy, aid: str) -> Path:
    if work.workspace_root is None:
        raise BridgeError("Cannot locate an isolated workspace")
    workspace = _path(work.workspace_root, _name(aid))
    if not workspace.is_dir():
        raise BridgeError("Missing scenario workspace")
    return workspace


def _history(directory: Path, active: str) -> tuple[History, ...]:
    store = SessionHistoryStore(directory, active)
    _path(directory, "sessions.json")
    # list_history counts lines using names from the index. Check every name
    # before asking the upstream store to open even one transcript.
    index = store.load_index()
    if not index.get(active, {}).get("is_active"):
        raise BridgeError("Unregistered primary session")
    for sid, entry in index.items():
        path = _name(entry.get("session_file") or f"{_name(sid)}.jsonl")
        if path != f"{_name(sid)}.jsonl":
            raise BridgeError("Inconsistent session file mapping")
        _path(directory, path)
    return tuple(
        History(
            session_id=item["session_id"],
            channel=item["channel"],
            updated_at=int(item["updated_at"] or 0),
            text=store.read_session(item["session_id"], max_chars=sys.maxsize),
        )
        for item in store.list_history()
    )


def _conversation(messages) -> tuple[Turn, ...]:
    visible, summary = messages_after_last_compact(
        apply_microcompact_redactions(messages)
    )
    turns = [Turn("user", summary.content)] if summary else []
    turns.extend(
        Turn(msg.role, msg.content)
        for msg in visible
        if msg.role in {"assistant", "user", "tool_result"}
    )
    return tuple(turns)


class DocketEngine(AgentEngine):
    def __init__(self, solver: Solver | None = None):
        self._solver = solver

    async def run_agent(
        self,
        session_id: str,
        message: str,
        work_copy: WorkCopy,
        agent_id: str | None = None,
        gateway_port: int | None = None,
        timeout: float | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> AgentResult:
        calls = []

        def record(prompt_tokens: int, completion_tokens: int) -> None:
            if any(
                type(n) is not int or n < 0 for n in (prompt_tokens, completion_tokens)
            ):
                raise BridgeError("Model did not report valid token counts")
            usage = {
                "input": prompt_tokens,
                "output": completion_tokens,
                "cacheRead": 0,
            }
            calls.append({"role": "assistant", "usage": usage})

        def result(
            status: str, answer: str = "", error: str | None = None
        ) -> AgentResult:
            return AgentResult(
                status=status,
                answer=answer,
                error=error,
                returncode=0 if status == "success" else -1,
                llm_log={"messages": calls.copy()},
            )

        try:
            aid, expected = _identity(work_copy.extra["manifest"], agent_id)
            if expected != session_id:
                raise BridgeError("Request belongs to another session")
            directory = _path(work_copy.state_dir, aid)
            history = _history(directory, session_id)
            log = SessionLog(_path(directory, f"{session_id}.jsonl"))
            prior = log.load()
            # The CLI passes a numeric timeout for every question. Its
            # unscored trailing feedback call omits that argument.
            trailing = timeout is None and message.startswith(standalone_feedback(""))
            user = UserMessage(
                content=message,
                parent_uuid=prior[-1].uuid if prior else None,
                is_real_user_question=not trailing,
            )
            log.append(user)
            if trailing:
                return result("success")
            config = work_copy.extra.get("native_model", {})
            model = _model(config.get("model_id"), config.get("api_base"))
            task = Task(
                message=message,
                workspace=_workspace(work_copy, aid),
                history=history,
                conversation=_conversation(prior),
                timeout=timeout,
                record=record,
                **model,
            )
            solve = self._solver
            if solve is None:
                from docket.agent import solve
            async with asyncio.timeout(timeout):
                answer = await solve(task)
            if not isinstance(answer, str):
                raise BridgeError("The solver must return text")
            log.append(
                AssistantMessage(
                    content=answer,
                    parent_uuid=user.uuid,
                    input_delta=sum(row["usage"]["input"] for row in calls),
                    output_delta=sum(row["usage"]["output"] for row in calls),
                )
            )
            return result("success", answer)
        except TimeoutError:
            return result("timeout", error="Solver timeout")
        except BridgeError as exc:
            return result("failed", error=str(exc))
        except Exception as exc:  # noqa: BLE001 - intentionally scrub arbitrary solver errors
            # Never serialize local paths, request bodies or network details
            # from exception messages into the public inference records.
            return result(
                "failed", error=f"Docket bridge failure ({type(exc).__name__})"
            )
