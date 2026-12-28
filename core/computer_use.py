"""Permisos › «Control del equipo»: the engine's own computer use, with the driver IRIS ships.

The engine (``tools/computer_use``) offers its ``computer_use`` tool only when its driver,
``cua-driver`` (github.com/trycua/cua, MIT), resolves. IRIS bundles that driver: the build
fetches the release archive pinned by version and SHA-256 in ``scripts/runtime_sources.json``
(``cua_driver``) and stages it in ``tools/cua-driver`` with its licence in the credits
(``scripts/prepare_private_runtime.py``). Nothing is downloaded on the person's PC:

- ``core.hermes_runtime.hermes_subprocess_env`` always names the driver for the engine
  (``HERMES_CUA_DRIVER_CMD``, ``driver_command``), so the engine never reaches for its package
  manager to fetch one; packaged IRIS also turns the engine's lazy installs off.
- «Bloquear» blocks: ``computer.control`` puts ``computer_use`` in ``agent.disabled_toolsets``
  on every surface. «Preguntar» (the default) and «Permitir» leave the tool on for the chat.
- The driver's usage statistics stay off (``CUA_DRIVER_RS_TELEMETRY_ENABLED=0``), and IRIS never
  registers its Windows logon task: the engine starts the driver only while a turn uses it.
- The engine asks before every click, drag, scroll, key or text (``approval.request`` with a
  ``cua:<action>:<mode>`` key). In a person's local chat turn Core shows that question in Iris'
  window (``approval_dialog``) and answers the engine once or no (``approval_body``); anywhere
  IRIS cannot ask, it answers no.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

CAPABILITY = "computer.control"
DRIVER = "cua-driver"
# Where the build stages the driver, under the packaged base (or the development checkout).
DRIVER_PATH = ("tools", "cua-driver", "cua-driver.exe")
# Development only: a driver the developer keeps elsewhere. A packaged IRIS uses its own.
DEVELOPMENT_DRIVER_ENV = "IRIS_CUA_DRIVER"


def driver_command(runtime: Any = None) -> str:
    """The driver the engine must use, present or not: never empty, so the engine never fetches one.

    A missing file only means the engine leaves its ``computer_use`` tool out (it checks the path).
    """
    if runtime is None:
        from core.runtime_descriptor import get_runtime

        runtime = get_runtime()
    if not getattr(runtime, "packaged", False):
        chosen = os.environ.get(DEVELOPMENT_DRIVER_ENV, "").strip()
        if chosen:
            return str(Path(chosen).expanduser().absolute())
        base = Path(getattr(runtime, "iris_root", None) or Path(__file__).resolve().parents[1])
    else:
        base = Path(runtime.base)
    return str(base.joinpath(*DRIVER_PATH))


def bundled_driver(runtime: Any = None) -> Path | None:
    """The driver file when it is an ordinary file (no link), else None."""
    path = Path(driver_command(runtime))
    try:
        return path if path.is_file() and not path.is_symlink() else None
    except OSError:
        return None


def control_mode(snapshot: dict[str, Any]) -> str:
    """«Control del equipo»'s mode in a Permisos snapshot: deny, ask or allow."""
    row = next((row for row in snapshot.get("capabilities") or () if row.get("id") == CAPABILITY), None)
    mode = str((row or {}).get("mode") or "")
    return mode if mode in ("deny", "ask", "allow") else "deny"


# ── Approvals the engine asks for (``approval.request`` in a chat turn) ──

ACTION_WORDS = {
    "click": "hacer clic",
    "double_click": "hacer doble clic",
    "right_click": "hacer clic con el botón derecho",
    "middle_click": "hacer clic con la rueda del ratón",
    "drag": "arrastrar con el ratón",
    "scroll": "desplazar la pantalla",
    "type": "escribir un texto",
    "key": "pulsar teclas",
    "set_value": "cambiar un valor en una app",
    "focus_app": "traer una app al frente",
    "bring_to_front": "traer una ventana al frente",
}
TYPING = frozenset({"type", "key", "set_value", "drag"})
_PATTERN = re.compile(r"cua:([a-z_]{1,32}):(background|foreground)")
_DESCRIPTION = re.compile(r"Allow computer_use to perform `([a-z_]{1,32})`\?")
_INVISIBLE = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")
APPROVAL_DIALOG_MAX_S = 110.0
APPROVAL_MARGIN_S = 15.0


def _visible(value: Any, limit: int) -> str:
    text = " ".join(_INVISIBLE.sub(" ", str(value or "")).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def approval_from_event(data: dict[str, Any]) -> dict[str, Any] | None:
    """A computer-use approval from the engine's ``approval.request`` event, or None for any other.

    The action comes from the ``cua:<action>:<mode>`` key (or the engine's fixed description); only
    the summary (where it clicks, what it types) is the run's own text, shown as it came.
    """
    if not isinstance(data, dict):
        return None
    keys = [data.get("pattern_key"), *(data.get("pattern_keys") or ())]
    match = next((found for key in keys if isinstance(key, str) and (found := _PATTERN.fullmatch(key))), None)
    command = str(data.get("command") or "")
    if match is not None:
        action, mode = match.group(1), match.group(2)
    else:
        described = _DESCRIPTION.fullmatch(str(data.get("description") or "").strip())
        if described is None or not command.startswith("computer_use:"):
            return None
        action = described.group(1)
        mode = "foreground" if "[FOREGROUND" in command else "background"
    run_id, request_id = str(data.get("run_id") or "").strip(), str(data.get("request_id") or "").strip()
    if not run_id or len(run_id) > 256 or not request_id or len(request_id) > 256:
        return None
    choices = {str(choice) for choice in data.get("choices") or ("once", "deny")}
    if not {"once", "deny"} <= choices:
        return None
    generation = data.get("execution_generation")
    try:
        timeout_s = max(0.0, float(data.get("timeout_s") or 300))
    except (TypeError, ValueError):
        timeout_s = 300.0
    summary = command.removeprefix("computer_use:").replace("[FOREGROUND — briefly raises the window / changes focus]", "")
    return {"run_id": run_id, "request_id": request_id, "generation": generation if type(generation) is int else None,
            "action": action, "mode": mode, "summary": _visible(summary, 200), "timeout_s": timeout_s}


def is_computer_use_step(prompt: dict[str, Any]) -> bool:
    """Whether an approval is a computer-use step, in any shape the engine shows one.

    A background run's status keeps only the command and the description (``core.background_tasks``),
    so both count, like the ``cua:`` key of a chat turn's event.
    """
    if not isinstance(prompt, dict):
        return False
    keys = [prompt.get("pattern_key"), *(prompt.get("pattern_keys") or ())]
    return (any(isinstance(key, str) and _PATTERN.fullmatch(key) for key in keys)
            or str(prompt.get("command") or "").strip().startswith("computer_use:")
            or _DESCRIPTION.fullmatch(" ".join(str(prompt.get("description") or "").split())) is not None)


def approval_timeout(request: dict[str, Any]) -> float:
    """How long Iris' dialog stays open: under two minutes, ending before the engine stops waiting."""
    return max(20.0, min(APPROVAL_DIALOG_MAX_S, float(request.get("timeout_s") or 300) - APPROVAL_MARGIN_S))


def action_words(request: dict[str, Any]) -> str:
    return ACTION_WORDS.get(request.get("action", ""), "usar el ratón o el teclado")


def approval_dialog(request: dict[str, Any], question: str = "") -> dict[str, str]:
    """IRIS OS' words for one computer-use step: written here, never by the model."""
    asked = f" para responder a «{_visible(question, 120)}»" if question else ""
    front = (" Traerá esa ventana al frente un momento."
             if request.get("mode") == "foreground" or request.get("action") in ("focus_app", "bring_to_front") else "")
    detail = f" Lo que pide el motor de IA: «{request['summary']}»." if request.get("summary") else ""
    return {
        "title": "Iris quiere usar tu ratón o tu teclado",
        "message": (f"Iris quiere {action_words(request)} en tu equipo{asked}.{front}{detail} Se permite solo "
                    "esta vez. Puedes bloquearlo en Permisos, «Control del equipo»."),
        "confirm_label": "Permitir una vez",
        "cancel_label": "No",
        "icon": "desktop",
        "tone": "danger" if request.get("action") in TYPING else "default",
    }


def generation_from_run(data: Any, request_id: str) -> int | None:
    """The execution generation the engine's session authority wants back (``GET /v1/runs/{id}``)."""
    if not isinstance(data, dict):
        return None
    for prompt in data.get("pending_controls") or ():
        if isinstance(prompt, dict) and prompt.get("kind") == "approval" and prompt.get("prompt_id") == request_id:
            generation = prompt.get("execution_generation", data.get("execution_generation"))
            return generation if type(generation) is int else None
    return None


def approval_body(request: dict[str, Any], choice: str) -> dict[str, Any]:
    """``POST /v1/runs/{id}/approval``: only once or deny, never for the session or for good."""
    if choice not in ("once", "deny"):
        raise ValueError("choice")
    body: dict[str, Any] = {"request_id": request["request_id"], "choice": choice}
    if request.get("generation") is not None:
        body["execution_generation"] = int(request["generation"])
    return body
