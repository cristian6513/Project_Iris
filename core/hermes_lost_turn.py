"""A conversation paused by a turn Hermes lost mid-answer, and its recovery.

When Hermes' gateway restarts while it is answering (IRIS closed, the PC slept or crashed, an
update), Hermes 0.23 cannot know whether that turn finished, so it fences it ``unknown`` and
refuses every later message of the conversation with ``unknown_execution``. That is not the
model's fault, and the API key is fine: a new conversation works at once (QA31, a tester's PC,
2026-11-28).

IRIS names the refusal as what it is (``LOST_TURN``) and offers «Recuperar conversación», which
runs ``hermes_lost_turn_worker.py`` in Hermes' own Python: the same gateway calls as ``hermes
sessions discard`` (the lost turn is acknowledged, never replayed), after retiring the messages
that were queued behind it while each one was answered «no respondió».
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any

from core.hermes_runtime import (
    NO_WINDOW,
    get_hermes_repo,
    hermes_python_prefix,
    hermes_subprocess_env,
    hermes_timeout,
)

logger = logging.getLogger(__name__)

HERMES_CODE = "unknown_execution"
LOST_TURN = "lost_turn"
# The engine itself ended during the turn: neither the model nor the key is to blame. IRIS never
# sends that message again by itself (it may already have done something); the next one finds the
# conversation held (``LOST_TURN``) and the chat offers «Recuperar conversación».
ENGINE_LOST = "engine_lost"
_SESSION = re.compile(r"[^\x00-\x1f\x7f]{1,256}")

SPOKEN = (
    "Una respuesta anterior se cortó a medias, por ejemplo porque IRIS se cerró o el PC se "
    "suspendió, y esta conversación quedó en pausa. Pulsa «Recuperar conversación» en el chat "
    "de IRIS OS y vuelve a escribirme."
)

ENGINE_LOST_SPOKEN = (
    "El motor de IA se cerró mientras te respondía y la respuesta quedó a medias. Si me pediste "
    "hacer algo, comprueba si llegó a hacerse antes de repetirlo."
)

MESSAGES = {
    "recovered": "Listo: la conversación sigue. Vuelve a escribir tu mensaje.",
    "nothing": "Esta conversación no estaba en pausa. Ya puedes escribir.",
    "gateway_unavailable": "El motor de IA no está listo todavía. Espera unos segundos y vuelve a intentarlo.",
    "no_session": "No hay una conversación abierta que recuperar.",
    "failed": (
        "No pude recuperar la conversación. Abre «Perfiles y sesiones» y pulsa «Nueva conversación»."
    ),
}


def is_lost_turn_error(code: str | None = "", message: str | None = "") -> bool:
    """Hermes' refusal for a session held by a lost turn, as a code or as the message text."""
    for value in (code, message):
        text = str(value or "").strip()
        if text.split(":", 1)[0].strip() == HERMES_CODE:
            return True
    return False


def _worker_payload(stdout: str) -> dict[str, Any]:
    lines = [line.removeprefix("IRIS_LOST_TURN=") for line in stdout.splitlines()
             if line.startswith("IRIS_LOST_TURN=")]
    try:
        payload = json.loads(lines[-1]) if lines else {}
    except json.JSONDecodeError:
        payload = {}
    return payload if isinstance(payload, dict) else {}


def recover_lost_turn(session_id: str, profile: str | None = None) -> dict[str, Any]:
    """Recover ``session_id`` on the running gateway: ``{ok, status, message, discarded, cancelled}``.

    ``status`` is ``recovered``, ``nothing`` (no lost turn: nothing was touched),
    ``gateway_unavailable``, ``no_session`` or ``failed``.
    """
    def answer(status: str, **extra) -> dict[str, Any]:
        return {"ok": status in {"recovered", "nothing"}, "status": status, "message": MESSAGES[status], **extra}

    if not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
        return answer("no_session")
    try:
        from core.hermes_api_tools import _profile_home

        home, repo = _profile_home(profile), get_hermes_repo().resolve()
        prefix = hermes_python_prefix()
        if not prefix:
            return answer("failed")
        env = hermes_subprocess_env()
        env["HERMES_HOME"] = str(home)
        worker = Path(__file__).with_name("hermes_lost_turn_worker.py")
        result = subprocess.run(
            [*prefix, "-B", str(worker), "--hermes-root", str(repo), "--session", session_id, "--apply"],
            cwd=str(repo), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=hermes_timeout(90), creationflags=NO_WINDOW, check=False,
        )
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        logger.warning("Lost-turn recovery could not run: %s", type(exc).__name__)
        return answer("failed")
    payload = _worker_payload(result.stdout)
    if payload.get("ok") is not True:
        reason = payload.get("reason")
        logger.warning("Lost-turn recovery refused: %s %s", reason, payload.get("error") or "")
        return answer("gateway_unavailable" if reason == "gateway_unavailable" else "failed")
    counts = {key: int(payload.get(key) or 0) for key in ("lost", "discarded", "cancelled")}
    if not counts["lost"]:
        return answer("nothing", **counts)
    logger.info("Lost turn recovered on %s: %s", session_id, counts)
    return answer("recovered", **counts)
