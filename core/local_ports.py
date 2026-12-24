"""Whether a port of this PC is closed, without Windows' two-second wait.

Connecting to a closed port of this PC takes about 2 s on Windows, which asks again before it gives
up; IRIS did it four or five times while it opened (audit 2026-12-23, N05). The system's own table of
open ports has the answer in under a millisecond and connects to nothing.
"""

from __future__ import annotations

import asyncio
import os

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
# What is open on this PC answers in milliseconds.
QUICK_CONNECT = 0.3


def nobody_listens(port: int) -> bool:
    """True only when Windows says so. False means «connect and see», as on every other system,
    where a closed port is refused at once."""
    if os.name != "nt":
        return False
    try:
        import psutil

        return not any(item.status == psutil.CONN_LISTEN and item.laddr and item.laddr.port == port
                       for item in psutil.net_connections("tcp"))
    except Exception:  # without the table, the slow way still knows
        return False


async def port_closed(host: str, port: int) -> bool:
    """``nobody_listens`` for a port that may not belong to a Windows program: with its network
    shared, a program inside WSL answers here and is not in the table, so a short attempt confirms it."""
    if host not in LOOPBACK or not nobody_listens(port):
        return False
    try:
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), QUICK_CONNECT)
    except (OSError, asyncio.TimeoutError):
        return True
    writer.close()
    return False
