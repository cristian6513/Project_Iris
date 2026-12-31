"""Failed file writes of a turn that no longer matter.

The engine ends its answer with a notice when a ``write_file`` failed, and IRIS tells the person
that instead of the answer (``core.response_text``): nothing may be announced as done when it was
not. Iris also writes each request for an app to a temporary file. When an old one with that name
is still there the engine refuses to overwrite it, she writes the request to another file and sends
that one. The move was played and the person read «Hubo un problema al guardar un archivo»
(Iris Chess, 2026-12-30).

``TurnWrites`` listens to the turn's tool events and removes the notice only when every failed
write in it

- was for a temporary file (the engine's ``cache/scratch`` or Windows' ``Temp``),
- was written again, later in the turn and with the same request, to another file, and
- that other file was then used by a command that ended well.

Anything else keeps the notice: a file of the person's, a request that never reached the app, a
list the engine cut short.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from core.response_text import split_failed_writes

_TEMP_FOLDER = re.compile(r'/(?:cache/scratch|appdata/local/temp)/', re.IGNORECASE)
_FINISHED = {'tool.completed': True, 'tool.failed': False}
_MAX_CALLS = 400


def _plain(path: Any) -> str:
    return re.sub(r'/+', '/', str(path or '').strip().replace('\\', '/')).casefold()


def _request(content: Any) -> Any:
    """What a written file asks for: an IRIS request by its schema, app and action, else its text."""
    text = str(content or '').strip()
    try:
        document = json.loads(text)
    except (ValueError, RecursionError):
        return text
    if isinstance(document, dict) and str(document.get('schema') or '').startswith('iris.'):
        return document['schema'], document.get('app'), document.get('action')
    return text


class TurnWrites:
    """The ``write_file`` and ``terminal`` calls of one turn, in order."""

    def __init__(self) -> None:
        self._calls: list[dict[str, Any]] = []

    def note(self, event: str, data: Mapping[str, Any]) -> None:
        """One ``tool.*`` event of the session stream. The end of a call names only its tool, so it
        closes the oldest open one."""
        tool = data.get('tool_name')
        if tool not in ('write_file', 'terminal'):
            return
        if event == 'tool.started':
            args = data.get('args') if isinstance(data.get('args'), Mapping) else {}
            if len(self._calls) < _MAX_CALLS:
                self._calls.append({'tool': tool, 'ended_well': None, 'path': _plain(args.get('path')),
                                    'content': args.get('content'), 'command': _plain(args.get('command'))})
        elif event in _FINISHED:
            for call in self._calls:
                if call['tool'] == tool and call['ended_well'] is None:
                    call['ended_well'] = _FINISHED[event]
                    return

    def _replaced(self, path: str) -> bool:
        path = _plain(path)
        if not _TEMP_FOLDER.search(path):
            return False
        failed = [index for index, call in enumerate(self._calls)
                  if call['tool'] == 'write_file' and call['path'] == path and call['ended_well'] is False]
        if not failed:
            return False
        last = failed[-1]
        request = _request(self._calls[last]['content'])
        for index, call in enumerate(self._calls[last + 1:], last + 1):
            if (call['tool'] == 'write_file' and call['ended_well'] and call['path'] and call['path'] != path
                    and _request(call['content']) == request):
                if any(later['tool'] == 'terminal' and later['ended_well'] and call['path'] in later['command']
                       for later in self._calls[index + 1:]):
                    return True
        return False

    def settle(self, text: str) -> str:
        """The engine's answer, without its notice when every failed write in it was replaced."""
        answer, paths = split_failed_writes(text)
        if paths and answer and all(self._replaced(path) for path in paths):
            return answer
        return text


__all__ = ['TurnWrites']
