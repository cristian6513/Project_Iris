"""The one way IRIS installs an AI skill or an MCP server: the person answers in a Windows box.

«Habilidades de IA» and the chat (``scripts/install_request.py`` of the iris-os skill) both arrive
at ``POST /api/ai-installs``. The engine downloads and scans (``skill_installs_worker.py``, its own
installer), Core shows the name, the origin and what the scan found (``core.install_confirmation``),
and only «Instalar» lets the engine go on. The AI can ask for it; it cannot answer: Windows draws the
box, outside every page, tool and file the AI reaches.

The engine's own commands for the same thing (``hermes skills install``, ``hermes mcp add``…) are on
the engine's list of commands the AI may never run (``approvals.deny``), which not even its mode
without questions skips: ``core/hermes_api_tools_worker.py`` keeps them there. The approval mode and
Permisos do not change.

Not covered: files the AI writes by hand (a copied or cloned skill folder, ``config.yaml`` edited from
a script) and what a person runs in their own terminal.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from core import skill_policy
from core.install_confirmation import InstallConfirmation, McpRequest, SkillRequest

logger = logging.getLogger("IRIS.skill_installs")

SCHEMA = "iris.install-request/v1"
WORKER = "skill_installs_worker.py"
STEP_TIMEOUT_S = 150.0  # to download and scan, and again to install; the box has its own limit
MAX_SHOWN = 400  # a longer command would not fit whole in the box, so it is refused
SKILL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+:/-]{0,299}")
MCP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
SAVED_KEY = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]{0,63}\}")  # the engine puts its saved value there
MCP_URL = re.compile(r"https?://[A-Za-z0-9.\[\]:-]+(?:/[\x21-\x7e]*)?")

# The engine's kinds of finding (tools/skills_guard.py), as the box says them.
FINDINGS = {
    "exfiltration": "podría sacar datos de tu equipo", "credential_exposure": "trae claves escritas dentro",
    "injection": "trae órdenes para manipular a la IA", "destructive": "puede borrar o cambiar archivos",
    "persistence": "puede dejar algo encendido en tu equipo", "network": "abre conexiones de red",
    "obfuscation": "trae código disfrazado", "execution": "ejecuta programas",
    "privilege_escalation": "pide permisos de administrador", "supply_chain": "descarga otros programas",
    "traversal": "usa carpetas fuera de la suya", "mining": "menciona minar criptomonedas",
    "structural": "trae archivos poco habituales",
}
_NOT_FOUND = "No la encontré en su página de origen. Puede que la hayan quitado o que cambiara de nombre."
_BROKEN = "No se instaló: a esa habilidad le faltan archivos o no están bien hechos."
MESSAGES = {
    "invalid_request": "La petición de instalación no es válida.",
    "refused_source": "IRIS no instala habilidades de ese sitio.",
    "declined": "No se instaló: elegiste «No» en la ventana de Windows.",
    "timeout": "No se instaló: nadie respondió en la ventana de Windows.",
    "unavailable": "No se pudo mostrar la ventana de Windows, así que no se instaló nada.",
    "busy": "Ya hay una instalación en marcha. Responde a su ventana de Windows o espera a que termine.",
    "already_installed": "Ya está instalada.",
    "scan_blocked": "No se instaló: el revisor del motor de IA encontró señales de peligro y no la deja pasar.",
    "not_found": _NOT_FOUND, "stale_index": _NOT_FOUND,
    "ambiguous": "Hay varias habilidades con ese nombre. Elige una en «Habilidades de IA» o usa su identificador completo.",
    "invalid_name": _BROKEN, "invalid_bundle": _BROKEN,
    "filesystem_error": "No se pudieron guardar los archivos. Revisa el espacio libre del disco y prueba otra vez.",
    "rate_limited": "GitHub no acepta más descargas por ahora. Prueba otra vez en una hora.",
    "auth_rejected": "GitHub rechazó la clave guardada en el motor de IA.",
    "fetch_failed": "No se pudo descargar. Revisa tu conexión a internet y prueba otra vez.",
    "too_long": "No se instaló: la orden es demasiado larga para enseñarla entera en la ventana.",
    "managed": "La configuración del motor de IA no se puede cambiar desde IRIS.",
    "slow": "El motor de IA tardó demasiado y no se instaló nada. Prueba otra vez.",
    "no_engine": "El motor de IA no está instalado en este equipo.",
    "unknown": "No se pudo instalar. Prueba otra vez.",
}

Runner = Callable[[dict[str, Any], Callable[[dict[str, Any]], bool]], dict[str, Any]]


class InvalidRequest(ValueError):
    """``code``: a key of MESSAGES."""


def parse_request(body: Any) -> dict[str, Any]:
    """The worker's request, from the page's or the chat's body; nothing else of the body is used."""
    if not isinstance(body, dict) or body.get("schema") != SCHEMA or set(body) not in ({"schema", "skill"}, {"schema", "mcp"}):
        raise InvalidRequest("invalid_request")
    if "skill" in body:
        identifier = body["skill"]
        if not isinstance(identifier, str) or not SKILL_ID.fullmatch(identifier):
            raise InvalidRequest("invalid_request")
        if skill_policy.refusal(identifier):
            raise InvalidRequest("refused_source")
        return {"op": "skill", "id": identifier}
    mcp = body["mcp"]
    if not isinstance(mcp, dict) or not isinstance(mcp.get("name"), str) or not MCP_NAME.fullmatch(mcp["name"]):
        raise InvalidRequest("invalid_request")
    if set(mcp) == {"name", "url"}:
        if not isinstance(mcp["url"], str) or not MCP_URL.fullmatch(mcp["url"]):
            raise InvalidRequest("invalid_request")
        config: dict[str, Any] = {"url": mcp["url"]}
    else:
        command, args, env = mcp.get("command"), mcp.get("args", []), mcp.get("env", {})
        if (set(mcp) - {"name", "command", "args", "env"} or not isinstance(command, str) or not command.strip()
                or not isinstance(args, list) or not all(isinstance(item, str) for item in args)
                or not isinstance(env, dict)
                or not all(isinstance(key, str) and ENV_NAME.fullmatch(key) and isinstance(value, str)
                           for key, value in env.items())):
            raise InvalidRequest("invalid_request")
        config = {"command": command.strip(), **({"args": args} if args else {}), **({"env": env} if env else {})}
    saved, settings = shown_env(config)
    if max(len(shown_target(config)), len(", ".join(saved)), len("; ".join(settings))) > MAX_SHOWN:
        raise InvalidRequest("too_long")
    return {"op": "mcp", "name": mcp["name"], "config": config}


def shown_target(config: dict[str, Any]) -> str:
    """The address, or the whole command, with quotes where a part has spaces."""
    return config.get("url") or subprocess.list2cmdline([config["command"], *config.get("args", [])])


def shown_env(config: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The names it takes from the engine's saved keys (``${NAME}``), and every other value in full:
    ``NODE_OPTIONS`` or ``npm_config_registry`` change what the command runs, so the box shows them."""
    env = config.get("env", {})
    saved = tuple(name for name, value in env.items() if SAVED_KEY.fullmatch(value))
    return saved, tuple(f"{name}={value}" for name, value in env.items() if name not in saved)


def box_request(request: dict[str, Any], review: dict[str, Any]) -> SkillRequest | McpRequest:
    if request["op"] == "mcp":
        config = request["config"]
        saved, settings = shown_env(config)
        return McpRequest(name=request["name"], target=shown_target(config), remote="url" in config,
                          env=saved, settings=settings)
    findings = review.get("findings") if isinstance(review.get("findings"), dict) else {}
    return SkillRequest(name=str(review.get("name") or ""), origin=str(review.get("origin") or request["id"]),
                        official=review.get("official") is True, trusted=review.get("trust") == "trusted",
                        findings=tuple(FINDINGS.get(kind, "trae algo poco habitual") for kind in sorted(findings)))


def run_worker(request: dict[str, Any], ask: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """The engine's installer (skill_installs_worker.py). ``ask`` blocks until the person answers."""
    from core.hermes_runtime import NO_WINDOW, get_hermes_repo, hermes_python_prefix, hermes_subprocess_env

    prefix = hermes_python_prefix()
    if not prefix:
        return {"ok": False, "code": "no_engine"}
    root = get_hermes_repo().resolve()
    process = subprocess.Popen([*prefix, "-B", str(Path(__file__).with_name(WORKER)), "--hermes-root", str(root)],
                               cwd=str(root), env=hermes_subprocess_env(), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                               errors="replace", creationflags=NO_WINDOW)
    expired = threading.Event()

    def limit() -> threading.Timer:
        timer = threading.Timer(STEP_TIMEOUT_S, lambda: (expired.set(), process.kill()))
        timer.daemon = True
        timer.start()
        return timer

    answer: dict[str, Any] = {}
    timer = limit()
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            if line.startswith("IRIS_INSTALL_REVIEW="):
                timer.cancel()
                accepted = ask(json.loads(line.partition("=")[2]))
                timer = limit()
                process.stdin.write("yes\n" if accepted else "no\n")
                process.stdin.flush()
            elif line.startswith("IRIS_INSTALL_RESULT="):
                answer = json.loads(line.partition("=")[2])
        process.wait()
    except (OSError, ValueError):
        logger.warning("The install worker stopped halfway", exc_info=True)
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
    if expired.is_set():
        return {"ok": False, "code": "slow"}
    return answer or {"ok": False, "code": "unknown"}


class SkillInstalls:
    """One installation at a time. ``install`` answers when it ended, with what to tell the person."""

    def __init__(self, *, confirmation: InstallConfirmation, runner: Runner = run_worker,
                 on_change: Callable[[], None] | None = None) -> None:
        self.confirmation, self.runner, self.on_change = confirmation, runner, on_change
        self._lock = threading.Lock()

    async def install(self, body: Any) -> dict[str, Any]:
        try:
            request = parse_request(body)
        except InvalidRequest as exc:
            return self._answer(str(exc))
        if not self._lock.acquire(blocking=False):
            return self._answer("busy")
        loop = asyncio.get_running_loop()
        said = {"answer": ""}

        def ask(review: dict[str, Any]) -> bool:  # in the worker's thread
            box = box_request(request, review)
            said["answer"] = asyncio.run_coroutine_threadsafe(self.confirmation.ask(box), loop).result()
            return said["answer"] == "yes"

        def run() -> dict[str, Any]:
            try:
                return self.runner(request, ask)
            finally:
                self._lock.release()

        try:
            outcome = await asyncio.to_thread(run)
        except Exception:
            logger.warning("An AI skill or MCP server could not be installed", exc_info=True)
            return self._answer("unknown")
        if outcome.get("ok") is not True:
            code = str(outcome.get("code") or "unknown")
            if code == "declined" and said["answer"] in ("timeout", "busy", "unavailable"):
                code = said["answer"]
            if code == "unknown":
                logger.warning("An AI skill or MCP server could not be installed: %s", outcome.get("why") or "no answer")
            return self._answer(code)
        if self.on_change is not None:
            self.on_change()
        name = str(outcome.get("name") or "")
        return {"schema": SCHEMA, "status": "installed", "name": name,
                "message": f"«{name}» está instalada. Úsala desde tu próximo mensaje." if request["op"] == "skill"
                else f"«{name}» está instalado. El motor de IA lo conecta solo, en un minuto."}

    @staticmethod
    def _answer(code: str) -> dict[str, Any]:
        code = code if code in MESSAGES else "unknown"
        status = code if code in ("declined", "timeout", "busy", "unavailable", "already_installed") else "failed"
        return {"schema": SCHEMA, "status": status, "code": code, "message": MESSAGES[code]}


def create_skill_installs_router(service: SkillInstalls) -> APIRouter:
    from core.request_security import is_loopback_host

    router = APIRouter()

    @router.post("/api/ai-installs")
    async def install(request: Request) -> JSONResponse:
        # No turn code: the box is the permission, whoever asks. The middleware refuses other sites.
        if not request.client or not is_loopback_host(request.client.host):
            raise HTTPException(403, "Las habilidades de IA solo se instalan desde este equipo.")
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            body = None
        return JSONResponse(await service.install(body), headers={"Cache-Control": "no-store, private"})

    return router
