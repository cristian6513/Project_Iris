"""IRIS' own notes to the model, at the end of a message: its one-time codes, and what was stopped.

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

A second note of the same kind tells the model what the person stopped with
«Detener» before this message (``stopped_note``; core.stopped_requests says when).
It also goes last, and quotes the stopped request: Hermes may join that request to
the new message, or keep nothing of it, and the first words of a conversation are
its preview in Continuity.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

NOTE_HEAD = "[IRIS OS · códigos de este mensaje"
STOPPED_HEAD = "[IRIS OS · petición detenida antes de este mensaje"
_HEADS = (NOTE_HEAD, STOPPED_HEAD)
# One line each; the codes are hex, a quote loses its brackets (``quotable``) and the notes
# have no other "]". A preview Hermes cut short («...») may end inside a note, so the closing
# bracket is optional at the end, or right after one.
_NOTE = re.compile(rf"\s*(?:{'|'.join(map(re.escape, _HEADS))})[^\]\n]*(?:\](?: *\[?(?:\.\.\.|…)$)?|$)")
QUOTE_LENGTH = 500  # a request stopped before the engine got it lives only here
_QUOTE_SAFE = str.maketrans("[]«»", "()\"\"")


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


def quotable(words: str) -> str:
    """The first words of a request, in one line that cannot close the note or its quotes."""
    line = " ".join(words[:QUOTE_LENGTH * 10].translate(_QUOTE_SAFE).split())
    return line if len(line) <= QUOTE_LENGTH else line[:QUOTE_LENGTH].rstrip() + "…"


def stopped_note(requests: Iterable[str]) -> str:
    """What the person stopped before this message, already ``quotable``; "" when nothing.

    An empty one is a request whose words are not kept. The person may be correcting what they
    stopped («no, mejor con la otra carpeta»), so the note never asks to ignore the subject.
    """
    requests = list(requests)
    if not requests:
        return ""
    named = [f"«{words}»" for words in requests if words]
    if len(named) < len(requests):
        named.append("una petición anterior que quedó sin respuesta")
    return (f"{STOPPED_HEAD} (aviso, no lo escribió el usuario): el usuario detuvo {'; '.join(named)}. "
            "Pudo quedar a medias. Aunque arriba parezca pendiente, no lo continúes ni lo repitas si no te lo "
            "pide otra vez. Si ahora lo corrige o lo cambia, haz solo lo que pide ahora.]")


def with_note(text: str, turn_note: str) -> str:
    """``text`` as Hermes receives it: the user's words first, the note after them."""
    if not turn_note:
        return text
    return f"{text}\n\n{turn_note}" if text else turn_note


def strip(text: str) -> str:
    """``text`` without these notes, for anything shown to the user."""
    if "[I" not in (text or ""):
        return text
    clean = _NOTE.sub("", text)
    if (start := clean.rfind("[I")) >= 0:
        # A preview may end inside the first words («[IRIS OS · códi...»). Fewer letters are the
        # person's own unless the dots say it was cut there.
        tail = clean[start:]
        begun = tail.removesuffix("...").removesuffix("…")
        if any(head.startswith(begun) for head in _HEADS) and (begun != tail or begun.startswith("[IRIS OS")):
            clean = clean[:start]
    return text if clean == text else clean.rstrip()
