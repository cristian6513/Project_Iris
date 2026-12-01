"""Where a local turn's one-time codes reach the model: at the end of that turn's message.

The «código de turno» (core.visual_requests, and core.desktop_actions with the same
value) and the «código de tarea» (core.background_tasks) used to travel only in
the turn's side context, at the
end of the system message. Hermes 0.23.3 does send that system message with
every request (captured with a mock provider, 2026-11-28), but in QA31 the model
kept reusing the first code it had run: the conversation history keeps its
earlier ``--turn <code>`` command and the tool result, while the new code sat
at the end of a long system prompt. It called the old code "the only one it
got" and stopped, as the rejection told it to.

So each code now rides in a short note after the user's words in the message
sent to Hermes, the nearest place to the request, and says that only this
message's codes serve. The note never reaches IRIS' chat or IRIS' memory: Core
adds it to the Hermes message only (``IRISAgent._think(turn_note=...)``), and
``strip`` removes it from transcripts read back from Hermes. The rules and the
commands stay in the side context, which no longer changes on every turn, so the
system prompt and the history before the new message stay cacheable.
"""

from __future__ import annotations

import re

NOTE_HEAD = "[IRIS OS · códigos de este mensaje"
# One line; the codes are hex and the note has no other "]". A preview Hermes cut
# short may end inside the note, so the closing bracket is optional at the end.
_NOTE = re.compile(r"\s*\[IRIS OS · códigos de este mensaje[^\]\n]*(?:\]|$)")


def note(*, turn: str = "", task: str = "") -> str:
    """The note with this message's codes, or "" when the turn offers none."""
    codes = [label for label in (
        f"código de turno «{turn}»" if turn else "",
        f"código de tarea «{task}»" if task else "",
    ) if label]
    if not codes:
        return ""
    return (f"{NOTE_HEAD}, no son del usuario y no se los repitas: {'; '.join(codes)}. "
            "Los de mensajes anteriores ya no sirven.]")


def with_note(text: str, turn_note: str) -> str:
    """``text`` as Hermes receives it: the user's words first, the note after them."""
    if not turn_note:
        return text
    return f"{text}\n\n{turn_note}" if text else turn_note


def strip(text: str) -> str:
    """``text`` without the note, for anything shown to the user."""
    if NOTE_HEAD not in (text or ""):
        return text
    return _NOTE.sub("", text).rstrip()
