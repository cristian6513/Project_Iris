"""The asyncio event loop of IRIS' own servers (Core, the desktop window and the setup wizard).

On Windows, Python's Proactor loop closes the *listening* socket when one connection fails while
it is being accepted: a client that hangs up as it enters gives ``WinError 64`` (seen 2026-12-22).
The process stays alive and nobody can connect to it again.

Only that accept is repeated here, so asyncio never sees the failure and keeps listening. When the
listening socket itself is broken, the error goes on to asyncio, which reports and closes it.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import sys
from collections.abc import Coroutine
from typing import Any, TypeVar

logger = logging.getLogger("IRIS.event_loop")

_T = TypeVar("_T")

# Windows queues up to 200 connections and all of them can be dead already. They are taken out
# without waiting, or a good client would wait behind them; only a longer run of failures pauses.
FAILURES_BEFORE_PAUSE = 256
FIRST_PAUSE = 0.05
LONGEST_PAUSE = 1.0

if sys.platform == "win32":

    def _still_listening(listener: socket.socket) -> bool:
        try:
            return bool(listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))
        except OSError:
            return False

    class _Proactor(asyncio.IocpProactor):
        def accept(self, listener):
            # Cancelling the task cancels the pending accept, as asyncio does when a server closes.
            return asyncio.get_running_loop().create_task(self._accept(listener))

        async def _accept(self, listener):
            failures, pause = 0, FIRST_PAUSE
            while True:
                try:
                    return await super().accept(listener)
                except OSError as exc:
                    if not _still_listening(listener):
                        raise
                    failures += 1
                    if failures == 1:
                        logger.info("A connection was lost while it was being accepted (%s); still listening", exc)
                    if failures % FAILURES_BEFORE_PAUSE:
                        wait = 0.0
                    else:
                        wait, pause = pause, min(pause * 2, LONGEST_PAUSE)
                        if wait < LONGEST_PAUSE:
                            logger.warning("%d connections in a row could not be accepted (%s)", failures, exc)
                await asyncio.sleep(wait)

    class _Loop(asyncio.ProactorEventLoop):
        def __init__(self) -> None:
            super().__init__(_Proactor())

        def call_exception_handler(self, context: dict[str, Any]) -> None:
            # IocpProactor.accept also awaits each connection in a coroutine of its own, whose error
            # nobody retrieves: a traceback for every failure that was already dealt with above.
            coroutine = getattr(context.get("future"), "get_coro", lambda: None)()
            if getattr(coroutine, "__name__", "") != "accept_coro":
                super().call_exception_handler(context)


def run(main: Coroutine[Any, Any, _T]) -> _T:
    """``asyncio.run`` with a loop that keeps listening after a connection fails."""
    if sys.platform != "win32":  # Other systems' loops already go on after a lost connection.
        return asyncio.run(main)
    with asyncio.Runner(loop_factory=_Loop) as runner:
        return runner.run(main)
