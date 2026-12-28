"""A long reply's voice in parts: the first one plays while the next ones are made.

Voice, mouth and text start together (the owner's choice), so a reply used to stay invisible until
its whole audio existed: 1,400 letters took 19 s (audit 2026-12-23, N04). How each voice goes:

* Microsoft: one request, as always. Its stream says where every sentence ends, and the audio is
  cut there, inside the pause (``EdgeTTSProvider.sentences``). The intonation is the one of the
  whole reply, and joining the parts gives back the same bytes. If the whole reply arrives within
  ``PATIENCE`` it goes in one piece.
* Paid voices in the cloud: one request per group of sentences, one at a time and one ahead. They
  charge by the letter, so the groups cost what the whole reply did, and a reply that is stopped
  leaves the rest unasked. A request that fails is never repeated.
* Voices made on this PC: larger groups, so a cloned voice changes as little as possible, and the
  reply starts once what is ready covers what is missing (``covers_the_rest``): a slow voice makes
  the person wait more at the start rather than between sentences.
* The Windows voice makes 1,400 letters in under a second: always whole.

Text is only ever cut between sentences (``split_for_voice``); when in doubt it is not cut.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from core.speech_text import text_for_speech

logger = logging.getLogger("IRIS.tts")

# Up to here a reply goes whole, by the same path as always: one or two sentences, whose complete
# audio takes Microsoft some 2 s (measured 2026-12-23; from 140 letters on it takes longer).
WHOLE_UP_TO = 120
# A reply that is ready this soon is not cut, and its first part never waits longer than this for more.
PATIENCE = 1.0
# The least audio a first part may have: the time the next one has to arrive.
FIRST_PART_SECONDS = 2.0
# A voice's pace changes from one group to the next: room for it (``covers_the_rest``).
MARGIN = 1.25


@dataclass(slots=True)
class SpokenPart:
    audio: bytes
    visemes: list[dict[str, Any]] = field(default_factory=list)
    text: str = ""         # what she says in it: the mouth takes its vowels from here
    seconds: float = 0.0   # 0: this voice does not say how long its audio lasts
    lead: bytes = b""      # audio a decoder needs before this part when it does not follow the previous one


@dataclass(frozen=True, slots=True)
class Pieces:
    """How a voice that makes one audio per request splits a reply (letters)."""

    whole_up_to: int
    sizes: tuple[int, ...]         # the first group, the second… and the last one for all the others
    ahead: int | None = 1          # parts made in advance; None: as many as there are
    waits_for_cover: bool = False  # starts once it can go on without gaps
    finish_within: float = 0.0     # seconds a request may go on after its reply was stopped


CLOUD = Pieces(whole_up_to=260, sizes=(90, 220, 450))
LOCAL = Pieces(whole_up_to=260, sizes=(160, 300), ahead=None, waits_for_cover=True)
# Cancelling a request makes an isolated engine load its model again: let a short one finish.
ISOLATED = Pieces(whole_up_to=260, sizes=(160, 300), ahead=None, waits_for_cover=True, finish_within=8.0)


class VoiceCut(Exception):
    """The voice ended before the reply did. Its text is a sentence for the person, or empty."""


# ── Where a text may be cut ─────────────────────────────────────

# Spanish first, then the other languages IRIS speaks. Without the final point, in lower case.
_ABBREVIATIONS = frozenset("""
    sr sra srta sres dr dra dres d dña ud uds vd vds lic ing arq prof profa gral cnel cap tte sto sta san
    p pág págs pag pags ej núm num nro no n° art arts cap caps vol vols ed eds fig figs tel tels tlf av avda
    avd c ctra pza dpto depto izq dcha apdo aprox máx mín max min etc vs cf cfr ss sig sigs op cit ibíd
    a.c d.c a.m p.m ee uu ee.uu s.a s.l s.a.s c.v cía cia inc ltd corp co dept est jr mr mrs ms st mt rev
    hon gov gen col sgt lt m mme mlle env ex bzw usw z.b ca nr str ecc sig.ra dott q.v i.e e.g
    ene feb mar abr may jun jul ago sep sept oct nov dic jan apr aug dec lun mié jue vie sáb dom
""".split())
_END = re.compile(r"[.!?]+[\"'»”’)\]]*(?=\s)|[。！？]+[」』”’）]*|\n")
_PAIRS = {"¿": "?", "¡": "!", "(": ")", "[": "]", "«": "»", "“": "”"}


def _ends_a_sentence(text: str, start: int, end: int) -> bool:
    """Whether the mark at ``text[start:end]`` closes a sentence and another one begins after it."""
    mark = text[start:end]
    following = text[end:].lstrip()
    if following and (following[0].islower() or following[0] in ",;:"):
        return False
    if mark == "\n":
        return True
    line = text[text.rfind("\n", 0, start) + 1:start]
    if ".." in mark or line.endswith("…"):
        return False
    if mark[0] == ".":
        word = line.rsplit(None, 1)[-1] if line.strip() else ""
        bare = word.lstrip("\"'«“‘(¿¡[").lower()
        if not bare or bare in _ABBREVIATIONS or bare.rsplit("-", 1)[-1] in _ABBREVIATIONS:
            return False
        if len(bare) == 1 or re.fullmatch(r"(?:\w\.)+\w", bare):  # initials: «J. R.», «U.S.»
            return False
        if bare.isdigit() and len(bare) < 3 or word == line.strip() and len(bare) <= 3:
            return False  # «1. Abre…», «iv. Cierra…»: the number of a list
    said = line + mark
    if any(said.count(opening) > said.count(closing) for opening, closing in _PAIRS.items()):
        return False  # inside «¿…», «(…» or a quotation
    return said.count('"') % 2 == 0


_CODE = re.compile(r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})[^\n]*\n(.*?)(?:^[ \t]{0,3}\1|\Z)|`([^`\n]+)`")


def code_in(reply: str) -> list[str]:
    """The code of a reply as the voice reads it: ``split_for_voice`` never cuts inside."""
    spoken = (text_for_speech(match.group(2) or match.group(3) or "") for match in _CODE.finditer(reply))
    return [code for code in spoken if re.search(r"\s", code)]


def split_for_voice(text: str, sizes: tuple[int, ...], unbroken: list[str] | None = None) -> list[str]:
    """``text`` in groups of whole sentences, each of about its ``sizes`` letters (the last one repeats).

    Only the spaces between groups are lost. A text without a safe place to cut comes back whole.
    """
    closed: list[tuple[int, int]] = []
    cursor = 0
    for code in unbroken or []:
        found = text.find(code, cursor)
        if found < 0:
            return [text]  # what must stay together cannot be located
        cursor = found + len(code)
        closed.append((found, cursor))
    sentences, begin = [], 0
    for match in _END.finditer(text):
        if match.end() <= begin or not _ends_a_sentence(text, match.start(), match.end()):
            continue
        if any(start < match.end() < end for start, end in closed):
            continue
        sentence = text[begin:match.end()].strip()
        if any(char.isalnum() for char in sentence):
            sentences.append(text[begin:match.end()])
            begin = match.end()
    if text[begin:].strip():
        tail = text[begin:]
        if sentences and not any(char.isalnum() for char in tail):
            sentences[-1] += tail
        else:
            sentences.append(tail)
    groups: list[str] = []
    for sentence in sentences:
        wanted = sizes[min(max(len(groups), 1), len(sizes)) - 1]
        if groups and len(groups[-1].strip()) < wanted and (
            len(groups) == 1 or len((groups[-1] + sentence).strip()) <= wanted * 1.5
        ):
            groups[-1] += sentence
        else:
            groups.append(sentence)
    # A last crumb («¡Listo!») belongs to the group before it.
    if len(groups) > 2 and len(groups[-1].strip()) < min(40, sizes[0]):
        groups[-2:] = [groups[-2] + groups[-1]]
    if "".join(groups) != text:
        return [text]
    return [group.strip() for group in groups]


def covers_the_rest(ready: float, missing: float, next_piece: float, pace: float) -> bool:
    """Whether ``ready`` seconds of audio can play while the ``missing`` ones are made.

    ``pace``: seconds of work per second of audio. ``next_piece``: audio of the group being made.
    A voice slower than its own speech needs the difference in advance.
    """
    if missing <= 0:
        return True
    pace *= MARGIN
    return ready >= missing * max(0.0, pace - 1.0) + min(next_piece, missing) * pace


# ── The parts of one reply ──────────────────────────────────────

_finishing: set[asyncio.Task[Any]] = set()  # requests of stopped replies (``Pieces.finish_within``)


class SpokenReply:
    """The parts of one reply, made in the background and taken in order with ``next``."""

    def __init__(
        self,
        source: AsyncGenerator[SpokenPart, None],
        *,
        join: bool = False,
        may_start: Callable[[list[SpokenPart]], bool] = bool,
        patience: float = 0.0,
        ahead: int | None = None,
        finish_within: float = 0.0,
        stopped: Callable[[], bool] = lambda: False,
    ) -> None:
        self._source, self._join, self._may_start = source, join, may_start
        self._patience, self._ahead, self._finish_within = patience, ahead, finish_within
        self._stopped = stopped
        self._ready: list[SpokenPart] = []
        self._given = 0
        self._closed = False
        self._changed = asyncio.Event()
        self._room = asyncio.Event()
        self.failed = False   # the voice ended before the reply did
        self.failure = ""     # why, when it can be told
        self._work = asyncio.create_task(self._pump(), name="Iris-voice-parts")

    @property
    def stopped(self) -> bool:
        """Somebody stopped this reply: nothing else of it may sound."""
        return self._closed or self._stopped()

    async def _pump(self) -> None:
        try:
            async for part in self._source:
                if self._closed:
                    return
                self._ready.append(part)
                self._changed.set()
                while self._ahead is not None and len(self._ready) >= self._ahead and not self._closed:
                    self._room.clear()
                    await self._room.wait()
                if self._closed:
                    return
        except VoiceCut as exc:
            self.failed, self.failure = True, str(exc)
        except Exception as exc:  # what an engine says never reaches the person
            self.failed = True
            logger.error("The voice stopped halfway: %s", type(exc).__name__)
        finally:
            with contextlib.suppress(Exception):
                await self._source.aclose()

    @property
    def _finished(self) -> bool:
        return self._work.done()

    async def _wait_until(self, enough: Callable[[], bool]) -> None:
        while not self._finished and not enough():
            self._changed.clear()
            if enough():
                return
            change = asyncio.ensure_future(self._changed.wait())
            try:
                await asyncio.wait({self._work, change}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                change.cancel()

    async def next(self) -> SpokenPart | None:
        """The next part as soon as it exists; None once there is nothing else to say."""
        if self._closed:
            return None
        if not self._given:
            if self._patience:
                await asyncio.wait({self._work}, timeout=self._patience)
            await self._wait_until(lambda: self._may_start(self._ready))
        else:
            await self._wait_until(lambda: bool(self._ready))
        if self._closed or not self._ready:
            return None
        taken = self._ready if self._join else self._ready[:1]
        self._ready = [] if self._join else self._ready[1:]
        self._room.set()
        whole = SpokenPart(
            audio=(taken[0].lead if self._given else b"") + b"".join(part.audio for part in taken),
            visemes=taken[0].visemes if len(taken) == 1 else [],
            text=" ".join(part.text for part in taken if part.text),
            seconds=sum(part.seconds for part in taken),
        )
        self._given += len(taken)
        return whole

    def close(self) -> None:
        """No more parts: the reply ended, or somebody stopped it. What was ready is dropped."""
        if self._closed:
            return
        self._closed = True
        self._ready.clear()
        self._room.set()
        self._changed.set()
        if self._work.done():
            return
        if not self._finish_within:
            self._work.cancel()
            return
        ending = asyncio.create_task(self._let_it_finish(), name="Iris-voice-ending")
        _finishing.add(ending)
        ending.add_done_callback(_finishing.discard)

    async def _let_it_finish(self) -> None:
        try:
            await asyncio.wait({self._work}, timeout=self._finish_within)
        finally:
            self._work.cancel()


# ── Voices that make one audio per request ──────────────────────

Synthesize = Callable[[str], Awaitable[tuple[bytes, list[dict[str, Any]], str]]]


def spoken_pieces(
    texts: list[str],
    synthesize: Synthesize,
    pieces: Pieces,
    *,
    length: Callable[[bytes], Awaitable[float]],
    stopped: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> SpokenReply:
    """``texts`` said one by one. ``synthesize`` returns (audio, visemes, why it failed); it is asked
    for each text once. ``length``: seconds of an audio, for the voices that wait to cover the rest."""
    made: dict[str, float] = {"letters": 0.0, "seconds": 0.0, "pace": 0.0}

    async def source() -> AsyncGenerator[SpokenPart, None]:
        for text in texts:
            begin = clock()
            audio, visemes, failure = await synthesize(text)
            if not audio:
                raise VoiceCut(failure)
            seconds = await length(audio) if pieces.waits_for_cover else 0.0
            if seconds > 0:
                made["letters"] += len(text)
                made["seconds"] += seconds
                made["pace"] = (clock() - begin) / seconds  # the last one: the first also loads the model
            yield SpokenPart(audio, visemes, text, seconds)

    def may_start(ready: list[SpokenPart]) -> bool:
        if not ready:
            return False
        if not pieces.waits_for_cover:
            return True
        if not made["seconds"]:
            return False  # its length is unknown: wait for all of it
        pending = [len(text) for text in texts[len(ready):]]
        per_letter = made["seconds"] / made["letters"]
        return covers_the_rest(
            sum(part.seconds for part in ready), sum(pending) * per_letter,
            (pending[0] if pending else 0) * per_letter, made["pace"],
        )

    return SpokenReply(source(), may_start=may_start, ahead=pieces.ahead,
                       finish_within=pieces.finish_within, stopped=stopped)


# ── The voice of one reply, whole or in parts ───────────────────

class ReplyVoice:
    """What ``IRISAgent._respond`` speaks with. Released however the reply ends."""

    def __init__(self, tts: Any, *, in_parts: bool) -> None:
        self._tts, self._in_parts = tts, in_parts
        self.parts: SpokenReply | None = None
        self.text = ""        # what the first audio says, when it is not the whole reply

    async def __aenter__(self) -> ReplyVoice:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self.parts is not None:
            self.parts.close()

    async def first(self, text: str, emotion: str) -> tuple[bytes, list[dict[str, Any]]]:
        """The audio the reply starts with: all of it, unless this voice and this reply go in parts."""
        split = getattr(self._tts, "speak_in_parts", None) if self._in_parts else None
        self.parts = await split(text, emotion=emotion) if split is not None else None
        if self.parts is None:
            return await self._tts.speak(text, emotion=emotion)
        part = await self.parts.next()
        if part is None:
            self._tts.last_failure = self.parts.failure
            return b"FALLBACK_FAILED", []
        self.text = part.text
        return part.audio, part.visemes

    async def rest(self, play: Callable[[SpokenPart], Awaitable[bool]]) -> None:
        """The other parts, each after the previous one ended. ``play`` returns whether to go on."""
        while self.parts is not None:
            turn = asyncio.current_task()
            if turn is not None and turn.cancelling():
                # «Detener» at the very moment a part ended: Python 3.11's wait_for keeps the end, not the stop.
                raise asyncio.CancelledError
            part = await self.parts.next()
            if part is None:
                return
            if self.parts.stopped or not await play(part):
                self.parts.close()

    @property
    def cut_short(self) -> bool:
        """The voice failed after having started: part of the reply was not said."""
        return self.parts is not None and self.parts.failed and not self.parts.stopped
