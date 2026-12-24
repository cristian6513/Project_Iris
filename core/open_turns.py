"""The turns still open: what a window that just opened shows, and what «Detener» stops.

Every window hears a turn start and end (``turn_started``, ``turn_ended``), but one that opens or
reconnects halfway heard neither. It gets the open turns in ``hello`` and the questions still
unanswered with the chat history: those reach the memory only when the reply is ready, so without
this a question was gone from a reloaded chat until the next reload (2026-12-22).

A question carries a ``message_id``. The window that wrote it chose it and already shows it, so a
question every window hears about is drawn once in each.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

_MESSAGE_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
_TOOL_RUNNING = frozenset({"running", "tool.started"})  # the two shapes of the engine's events


def message_id_of(value: Any) -> str:
    """The sender's id for its message, or a new one (an older window sends none)."""
    return value if isinstance(value, str) and _MESSAGE_ID.fullmatch(value) else uuid.uuid4().hex


@dataclass(slots=True, eq=False)
class OpenTurn:
    number: int
    message_id: str
    task: asyncio.Task[Any] | None = None
    text: str = ""  # what the person said, once the windows show it
    said_at: float = 0.0  # wall clock, as the memory stamps its rows
    running_since: float | None = None  # None while it waits behind the turn before it
    tool: str = ""  # the engine tool in use now
    acted: bool = False  # it used some tool: stopping does not undo that
    replied: bool = False  # its answer is in the chat: only the voice may still be going
    stopped: bool = False  # the person pressed «Detener»
    kept: bool = False  # whether to store the question is settled: stored, or a game question that is not

    def question(self) -> dict[str, Any]:
        return {"message_id": self.message_id, "text": self.text, "timestamp": self.said_at, "turn": self.number}


class OpenTurns:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._turns: dict[int, OpenTurn] = {}

    def begin(self, number: int, *, message_id: str = "", task: asyncio.Task[Any] | None = None) -> OpenTurn:
        turn = self._turns[number] = OpenTurn(number, message_id_of(message_id), task)
        return turn

    def end(self, turn: OpenTurn) -> None:
        self._turns.pop(turn.number, None)

    def get(self, number: Any) -> OpenTurn | None:
        return self._turns.get(number) if type(number) is int else None

    def of(self, task: asyncio.Task[Any] | None) -> OpenTurn | None:
        return next((turn for turn in self._turns.values() if task is not None and turn.task is task), None)

    def open(self) -> list[OpenTurn]:
        return list(self._turns.values())

    def running(self, turn: OpenTurn) -> None:
        turn.running_since = self._clock()

    def observe(self, event_type: str, payload: dict[str, Any], number: int | None) -> None:
        """Follow what the windows are told about a turn: the tool in use, and the reply showing."""
        turn = self.get(number)
        if turn is None:
            return
        if event_type == "tool_progress":
            name = str(payload.get("tool") or "")[:80]
            if name.startswith("_"):
                return  # «_thinking» and other internal frames
            running = payload.get("status") in _TOOL_RUNNING
            turn.tool, turn.acted = name if running else "", True
        elif event_type == "speech_start":
            turn.replied, turn.tool = True, ""

    def snapshot(self) -> list[dict[str, Any]]:
        """For ``hello``: how long each one has run by this clock, never a date of this PC's."""
        now = self._clock()
        return [{
            "turn": turn.number,
            "elapsed_ms": 0 if turn.running_since is None else max(0, round((now - turn.running_since) * 1000)),
            "tool": turn.tool,
            "replied": turn.replied,
        } for turn in self._turns.values()]

    @staticmethod
    def with_questions(history: list[dict[str, Any]], turns: Iterable[OpenTurn]) -> list[dict[str, Any]]:
        """``history`` plus the questions of ``turns`` it does not hold yet, each one once.

        While her voice is still going the question is already stored: that row gets its id and its turn.
        """
        rows = [dict(row) for row in history]
        for turn in turns:
            if not turn.text:
                continue
            stored = next((row for row in rows if row.get("role") == "user" and "message_id" not in row
                           and row.get("content") == turn.text and float(row.get("timestamp") or 0) >= turn.said_at),
                          None)
            if stored is not None:
                stored.update(message_id=turn.message_id, turn=turn.number)
            else:
                rows.append({"role": "user", "content": turn.text, "emotion": "neutral",
                             "timestamp": turn.said_at, "message_id": turn.message_id, "turn": turn.number})
        return rows
