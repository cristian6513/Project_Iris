"""One conversation per day: when Iris starts a new Hermes session for the chat.

Hermes 0.23 never ends a gateway conversation on a timer (its idle/daily reset moved to an
optional plugin), and IRIS used to send every chat turn to one durable session. Hermes'
``session_search`` leaves out the session it is called from, and its compression lineage, while
they are live context, so Iris found "no earlier conversations" and could not tell which lines
were from another day (QA31, 2026-11-28; docs/audits/iris_historial_sesiones_claude_2026-11-28.md).

Rule: the first turn after the day starts (04:00 local time, Hermes' former daily reset hour)
goes to a new session when the active conversation last spoke before that hour, at least an
hour earlier. A conversation that runs past 04:00 is not cut in the middle. Earlier sessions are
never changed: they stay in Hermes, listed in Perfiles y sesiones and found by ``session_search``.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta
from typing import Any

DAY_STARTS_AT_HOUR = 4
QUIET_SECONDS = 3600

# Tests move the clock; nothing else should.
_clock = time.time


def now() -> float:
    return float(_clock())


def day_start(moment: float) -> float:
    """The latest local ``DAY_STARTS_AT_HOUR``:00 at or before ``moment``."""
    local = datetime.fromtimestamp(moment)
    start = local.replace(hour=DAY_STARTS_AT_HOUR, minute=0, second=0, microsecond=0)
    if start > local:
        start -= timedelta(days=1)
    return start.timestamp()


def is_new_day(last_active: float | None, moment: float | None = None) -> bool:
    """True when a conversation last active at ``last_active`` belongs to an earlier day.

    Unknown activity (``None``: a new or empty session, or Hermes did not say) never starts a
    new session: the turn goes to the active conversation, as before.
    """
    if last_active is None:
        return False
    moment = now() if moment is None else moment
    return last_active < day_start(moment) and moment - last_active >= QUIET_SECONDS


def day_session_id(base: str, moment: float) -> str:
    """``<base>-<yyyymmdd>-<8 hex>``: readable in Hermes, unique if two start the same day."""
    return f"{base}-{datetime.fromtimestamp(moment):%Y%m%d}-{uuid.uuid4().hex[:8]}"


def last_active_of(session: Any) -> float | None:
    """When a Hermes session row (``GET /api/sessions/{id}``) last had a message.

    ``None`` for a session without messages: an empty conversation is used, not left behind.
    """
    if not isinstance(session, dict):
        return None
    try:
        if int(session.get("message_count") or 0) <= 0:
            return None
    except (TypeError, ValueError):
        return None
    for key in ("last_active", "started_at"):
        value = session.get(key)
        try:
            stamp = float(value)
        except (TypeError, ValueError):
            try:
                stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError):
                continue
        if stamp > 1e12:  # milliseconds
            stamp /= 1000.0
        if 0 < stamp < float("inf"):
            return stamp
    return None


__all__ = [
    "DAY_STARTS_AT_HOUR",
    "QUIET_SECONDS",
    "day_session_id",
    "day_start",
    "is_new_day",
    "last_active_of",
    "now",
]
