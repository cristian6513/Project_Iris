"""Know at once that the AI service is failing, while the engine tries again by itself.

The engine tries several times before it gives up, which is right, but it says nothing meanwhile: the
person saw «Pensando…» for half a minute (an AI that is down) or for a whole one (no connection) and
only then the reason (audit 2026-12-23, N05). Its session stream does not carry those attempts. Its
own log does, one line per attempt with the conversation's id, so while a turn runs Iris reads what is
added to it.

It only informs: nothing here retries, stops or changes a turn, and only the engine of this PC is
read. If a later engine words those lines differently nothing is shown, as before.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

EVERY = 0.5
MAX_READ = 256 * 1024

_LINE = re.compile(
    r"\[(?P<session>[^\]\s]+)\] agent\.conversation_loop: "
    r"(?:API call failed \(attempt \d+/\d+\) error_type=(?P<error>\w+)"
    r"|(?P<again>Retrying API call in |Provider unavailable .*retrying in ))"
)
_NO_ANSWER = ("connect", "timeout", "network")

UNREACHABLE = ("No consigo conectar con tu servicio de IA. Lo estoy intentando otra vez; "
               "puedes esperar o pulsar «Detener».")
FAILING = ("Tu servicio de IA está fallando. Lo estoy intentando otra vez; "
           "puedes esperar o pulsar «Detener».")


def log_path(home: Path) -> Path:
    """Warnings and errors only: small, and it has both lines."""
    return home / "logs" / "errors.log"


def size(log: Path) -> int:
    try:
        return log.stat().st_size
    except OSError:
        return 0


def _added(log: Path, start: int) -> tuple[bytes, int]:
    """What was written after ``start``, whole lines only, and where to go on."""
    end = size(log)
    if end < start:  # the engine began a new file
        start = 0
    if end == start:
        return b"", start
    try:
        with log.open("rb") as handle:
            handle.seek(max(start, end - MAX_READ))
            data = handle.read(MAX_READ)
            position = handle.tell()
    except OSError:
        return b"", start
    whole = data.rfind(b"\n") + 1
    return data[:whole], position - (len(data) - whole)


async def follow(session_id: str, log: Path, start: int, tell: Callable[[str], Awaitable[None]],
                 *, every: float = EVERY) -> None:
    """Call ``tell`` with what to say on every new attempt of that conversation, until cancelled."""
    error = ""
    while True:
        data, start = await asyncio.to_thread(_added, log, start)
        for match in _LINE.finditer(data.decode("utf-8", "replace")):
            if match["session"] != session_id:
                continue
            if match["again"]:
                await tell(UNREACHABLE if any(word in error for word in _NO_ANSWER) else FAILING)
            else:
                error = match["error"].casefold()
        await asyncio.sleep(every)
