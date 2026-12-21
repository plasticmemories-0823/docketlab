"""The entire interface between the ClawArena plugin and the local solver.

The solver must keep file operations within the supplied working directory.
Call record once per model response, including any failed or repaired answer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class History:
    """A registered historical session, rendered by the native history store."""

    session_id: str
    channel: str
    updated_at: int
    text: str


@dataclass(frozen=True, slots=True)
class Turn:
    """A visible message from the main session, in its original order."""

    role: str
    content: str


@dataclass(frozen=True, slots=True)
class Task:
    """One current request, including any feedback prefixed by the caller."""

    message: str
    workspace: Path
    history: tuple[History, ...]
    conversation: tuple[Turn, ...]
    model_id: str
    api_base: str
    timeout: float | None
    record: Callable[[int, int], None]
