"""What the person stopped with «Detener», kept until the AI has been told (2026-12-22).

A request stopped while the AI was thinking or using a tool stays in the engine's history without
an answer. The engine then joins it to the next message, because two user messages in a row are not
allowed, and the AI read «<stopped request> <new message>» as a single request: it could do again
what the person had just stopped, like deleting a folder.

So the next message that reaches the AI in that conversation says what was stopped
(``core.turn_codes.stopped_note``). What is kept, and why:

- By conversation: a message in another one says nothing, and coming back says it then.
- Until a message is answered. If that message is stopped too, or the engine fails, the one after it
  names everything still pending; once answered, the notice is in the engine's history and is not
  sent again.
- In IRIS' own database, so it survives closing IRIS. Only the first words are kept, and
  ``forget_words`` drops them when the person deletes the chat history.

Only a request the engine had received counts: one removed while it waited for its turn never
reached the AI, and stopping the voice of a finished reply leaves nothing pending.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from core.turn_codes import quotable

logger = logging.getLogger(__name__)

PREFERENCE = "continuity.stopped_requests"
MAX_REQUESTS = 10  # in one conversation, all stopped with no answer in between
MAX_CONVERSATIONS = 20


@dataclass(frozen=True, slots=True, eq=False)
class Sent:
    """A request on its way through the engine."""

    conversation: str
    words: str  # as the notice would quote it; "" when it is not to be kept
    earlier: tuple[str, ...]  # what this message tells the AI was stopped before it


class StoppedRequests:
    def __init__(self, memory: Any) -> None:
        self._memory = memory
        self._stopped: dict[str, list[str]] = {}
        self._loaded = False
        self._sent: Sent | None = None

    async def begin(self, conversation: str, words: str) -> Sent:
        """A request goes to the engine now: what it must say, and what «Detener» stops from here on."""
        await self._load()
        self._sent = Sent(conversation, quotable(words), tuple(self._stopped.get(conversation, ())))
        return self._sent

    def stop(self) -> None:
        """The person stopped the request the engine has now, if any. At once: its task is cancelled next."""
        sent, self._sent = self._sent, None
        if sent is None:
            return
        requests = [*self._stopped.pop(sent.conversation, []), sent.words]
        self._stopped[sent.conversation] = requests[-MAX_REQUESTS:]
        while len(self._stopped) > MAX_CONVERSATIONS:
            del self._stopped[next(iter(self._stopped))]

    def finish(self, sent: Sent, *, answered: bool) -> bool:
        """The request ended. True when its notice was delivered, and is therefore forgotten here."""
        if self._sent is sent:
            self._sent = None
        if not answered or not sent.earlier:
            return False
        rest = self._stopped.pop(sent.conversation, [])[len(sent.earlier):]
        if rest:
            self._stopped[sent.conversation] = rest
        return True

    async def copy(self, source: str, target: str) -> None:
        """A copied conversation brings its unanswered requests with it."""
        await self._load()
        if source in self._stopped:
            self._stopped[target] = list(self._stopped[source])
            await self.save()

    async def forget_words(self) -> None:
        """The person deleted chat history: keep that something was stopped, not what it said."""
        await self._load()
        if self._stopped:
            self._stopped = {key: [""] * len(requests) for key, requests in self._stopped.items()}
            await self.save()

    async def save(self) -> None:
        try:
            await self._memory.save_preference(PREFERENCE, json.dumps(self._stopped, ensure_ascii=False))
        except Exception as exc:
            logger.warning("Could not keep what the person stopped (%s); a restart will forget it",
                           type(exc).__name__)

    async def _load(self) -> None:
        if self._loaded:
            return
        try:
            stored = json.loads(await self._memory.get_preference(PREFERENCE, "") or "{}")
        except Exception as exc:
            logger.warning("Could not read what the person stopped (%s)", type(exc).__name__)
            stored = {}
        if self._loaded:  # another turn read it meanwhile
            return
        self._loaded = True
        for key, requests in (stored.items() if isinstance(stored, dict) else ()):
            if isinstance(requests, list) and requests:
                self._stopped[key] = [quotable(words) if isinstance(words, str) else ""
                                      for words in requests[-MAX_REQUESTS:]]
