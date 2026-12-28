"""Keep the AI engine up: restart it when it dies by itself, never when somebody stopped it.

Core used to notice a dead engine only when the next message failed, and nothing started it again
until the app was reopened (audit 2026-12-20, §4). ``EngineSupervisor`` runs inside Core and watches
the engine IRIS itself started:

* ``record_engine`` writes ``engine-process.json`` when an engine is spawned (wizard/app.py) and
  every deliberate stop removes it first (``forget_engine``): «Detener», a restart to apply a
  change, an update, the uninstaller. So a record whose process is gone means a crash, and no
  record means there is nothing to supervise (a first run, an engine somebody else started).
* An engine that closed itself in order (``hermes gateway stop``, a channel's restart) says so in
  its own files; that is not a crash either.
* Nor is an engine that was already gone when Core opened: the PC lost power or was turned off with
  IRIS open. It is started, and nobody is told that it «closed by itself» (audit 2026-12-23, N12).
* The restart goes through the wizard's launcher and the shared start lock, and checks the record
  again once it holds the lock: another window that got there first leaves nothing to do, so two
  engines never run.

While an engine is on its way a message waits for it and is answered by itself
(``wait_while_starting``): it had not been sent yet, so nothing is repeated.

Waits grow between attempts and there is a limit. Then it is the person's turn: the chat and the
home show what happened and «Reiniciar motor». A lost turn is never sent again from here; Hermes
holds its conversation and the chat offers «Recuperar conversación» (core/hermes_lost_turn.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import os
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from core.config import get_iris_home
from core.safe_errors import log_failure
from core.service_start_lock import recorded_process_gone

logger = logging.getLogger("IRIS.engine")

RECORD_NAME = "engine-process.json"
MAX_STATE_BYTES = 1024 * 1024
# Seconds before each automatic restart; its length is the limit of attempts.
BACKOFF = (3.0, 10.0, 30.0, 60.0, 120.0)
# An engine that answered this long is healthy again: the next crash starts counting from zero.
STABLE_AFTER = 600.0
# Alive but not answering for this long: only the person may decide to cut what it is doing.
UNRESPONSIVE_AFTER = 240.0
TICK = 5.0
# While it starts somebody may be waiting for it: a message, or the person looking at the room.
STARTING_TICK = 0.5
HEALTHY_PROBE = 15.0
# The longest a message waits for an engine that is starting.
MESSAGE_WAIT = 300.0
# An activation that began longer ago than this no longer holds the engine down.
UPDATE_HOLD = 900.0

_STARTED = frozenset({"ok", "success", "started", "running"})
# Trying again cannot fix these: they wait for the person.
_SETUP = {
    "missing_provider": "Falta elegir tu IA. Elígela en Configuración, "
                        "«Inteligencia artificial», y pulsa «Reiniciar motor».",
    "missing_api_key": "Falta la clave de tu proveedor de IA. Añádela en Configuración, "
                       "«Inteligencia artificial», y pulsa «Reiniciar motor».",
    "missing_oauth": "Tu proveedor de IA necesita que inicies sesión otra vez. Hazlo en Configuración, "
                     "«Inteligencia artificial», y pulsa «Reiniciar motor».",
    "security_ack_required": "Falta aceptar el aviso de seguridad del motor de IA. Acéptalo en "
                             "Configuración y pulsa «Reiniciar motor».",
    "hermes_not_found": "Falta el motor de IA. Repara IRIS con su instalador.",
}
# The preflight's own sentences for a local or external provider that is not running.
_PREFLIGHT = frozenset({"local_server_unavailable", "local_model_missing", "local_model_not_found",
                        "local_endpoint_missing", "external_cli_missing", "external_command_invalid"})
_PORT_TAKEN = "Otro programa está usando el puerto del motor de IA. Ciérralo y pulsa «Reiniciar motor»."
_NOT_OURS = ("No reinicié el motor de IA porque no pude confirmar que sea el de IRIS. "
             "Reinicia el PC y vuelve a abrir IRIS.")
_GAVE_UP = ("No pude reiniciar el motor de IA. Pulsa «Reiniciar motor» para intentarlo otra vez; "
            "si sigue igual, abre Diagnóstico.")
_UNRESPONSIVE = ("El motor de IA lleva varios minutos sin responder. Puedes esperar o pulsar «Reiniciar motor»; "
                 "si está terminando una respuesta, se cortará.")
_STARTING = "Estoy preparando la IA. Ya puedes escribirme: te contesto en cuanto esté lista."
_NEEDS_PERSON = frozenset({"failed", "setup", "unresponsive"})
_ON_ITS_WAY = frozenset({"starting", "restarting"})


# ── The engine IRIS started ─────────────────────────────────────

@dataclass(frozen=True)
class EngineRecord:
    pid: int
    created_at: float


def _record_path() -> Path:
    return get_iris_home() / RECORD_NAME


def record_engine(pid: int) -> bool:
    """Remember the engine this process just spawned. Best effort: without it, it is not supervised."""
    import psutil

    temporary = ""
    try:
        process = psutil.Process(pid)
        # Only our own child: the PID must be the one Popen returned, never a guess.
        if process.ppid() != os.getpid():
            return False
        payload = {"schema": 1, "pid": pid, "created_at": float(process.create_time())}
        path = _record_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".engine-", suffix=".json", dir=path.parent)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(payload, output)
        os.replace(temporary, path)
        return True
    except (psutil.Error, OSError, ValueError, TypeError) as exc:
        logger.info("The engine will not be supervised: %s", type(exc).__name__)
        with contextlib.suppress(OSError):
            if temporary:
                os.unlink(temporary)
        return False


def read_record() -> EngineRecord | None:
    data = _small_json(_record_path())
    pid, created = data.get("pid"), data.get("created_at")
    if (type(pid) is not int or pid <= 0 or type(created) not in {int, float}
            or not math.isfinite(created) or created <= 0):
        return None
    return EngineRecord(pid, float(created))


def forget_engine(record: EngineRecord | None = None) -> None:
    """The engine is no longer wanted by IRIS: called before every deliberate stop."""
    if record is not None and read_record() != record:
        return  # A newer engine took its place meanwhile.
    try:
        _record_path().unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not clear the engine record: %s", type(exc).__name__)


def engine_gone(record: EngineRecord) -> bool:
    """True only when that engine provably ended (an uninspectable process counts as alive)."""
    import psutil

    if recorded_process_gone(record.pid, record.created_at):
        return True
    try:  # POSIX keeps an unwaited child as a zombie.
        return psutil.Process(record.pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True
    except (psutil.Error, OSError):
        return False


def engine_running() -> bool:
    """Whether the engine IRIS started still exists, also while it has not opened its port."""
    record = read_record()
    return record is not None and not engine_gone(record)


def _small_json(path: Path) -> dict[str, Any]:
    try:
        if path.stat().st_size > MAX_STATE_BYTES:
            return {}
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _epoch(value: Any) -> float:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return 0.0
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


def closed_in_order(record: EngineRecord, home: Path) -> bool:
    """Whether the engine says it was asked to close (its lifecycle files), instead of dying.

    Hermes rewrites both files at every start, so one written after this engine began speaks of it.
    A killed process leaves ``phase: running``; a failure or a watchdog, another code or reason.
    """
    life = _small_json(home / "state" / "gateway.lifecycle.json")
    if life.get("phase") == "exited" and _epoch(life.get("exited_at")) >= record.created_at - 1:
        return life.get("exit_code") in (0, None) and life.get("exit_reason") == "graceful_shutdown"
    state = _small_json(home / "gateway_state.json")
    return (state.get("gateway_state") in {"draining", "stopped"}
            and _epoch(state.get("updated_at")) >= record.created_at - 1)


def update_in_progress() -> bool:
    """An activation of another IRIS version is stopping these services (core/iris_updates.py)."""
    from core import iris_install

    try:
        install = iris_install.find_install()
        pending = iris_install.read_state(install).get("pending") if install else None
    except Exception:  # An unreadable installation never blocks the engine.
        return False
    return bool(pending) and time.time() - _epoch(pending.get("started_at")) < UPDATE_HOLD


# ── The wizard's launcher ───────────────────────────────────────

def _payload(response: Any) -> dict[str, Any]:
    try:
        data = json.loads(bytes(response.body))
    except (AttributeError, TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


async def _launch(record: EngineRecord | None) -> dict[str, Any]:
    from wizard.app import restart_dead_gateway, start_gateway

    return _payload(await (start_gateway() if record is None else restart_dead_gateway(record)))


async def _relaunch() -> dict[str, Any]:
    from wizard.app import restart_gateway

    return _payload(await restart_gateway())


async def _healthy() -> bool:
    from core.config import IRISConfig
    from core.local_ports import port_closed
    from wizard.health_check import check_gateway_health

    config = await asyncio.to_thread(IRISConfig.load)
    url = httpx.URL(config.hermes_url or "http://127.0.0.1:8642")
    if await port_closed(url.host, url.port or 8642):
        return False
    return bool((await check_gateway_health(str(url))).get("ok"))


def _hermes_home() -> Path:
    from core.workspace_sync import get_hermes_home

    return get_hermes_home()


# ── Supervision ─────────────────────────────────────────────────

def _stop_if_cancelled() -> None:
    """``wait_for`` (Python 3.11) and the HTTP client's connection race can swallow a cancellation
    that arrives as they finish; the supervision would then outlive Core's shutdown."""
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


class EngineSupervisor:
    """One per Core. ``announce`` receives ``public()`` on every change."""

    def __init__(
        self,
        *,
        announce: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        launch: Callable[[EngineRecord | None], Awaitable[dict[str, Any]]] = _launch,
        relaunch: Callable[[], Awaitable[dict[str, Any]]] = _relaunch,
        healthy: Callable[[], Awaitable[bool]] = _healthy,
        hermes_home: Callable[[], Path] = _hermes_home,
        updating: Callable[[], bool] = update_in_progress,
        backoff: tuple[float, ...] = BACKOFF,
        stable_after: float = STABLE_AFTER,
        unresponsive_after: float = UNRESPONSIVE_AFTER,
        tick: float = TICK,
        healthy_probe: float = HEALTHY_PROBE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.announce = announce
        self._launch, self._relaunch, self._healthy = launch, relaunch, healthy
        self._hermes_home, self._updating = hermes_home, updating
        self.backoff, self.stable_after = tuple(backoff), stable_after
        self.unresponsive_after, self.tick, self.healthy_probe = unresponsive_after, tick, healthy_probe
        self._clock = clock
        self.state, self.message = "off", ""
        self.attempts = 0
        self._record: EngineRecord | None = None
        self._ours: EngineRecord | None = None  # the engine this supervisor started last
        self._gave_up: EngineRecord | None = None
        self._unseen: EngineRecord | None = None  # never seen alive by this Core
        self._looked = False
        self._healthy_since: float | None = None
        self._silent_since: float | None = None
        self._next_probe = 0.0
        self._holds = 0
        self._starting = False
        self._manual: asyncio.Task | None = None
        self._wake = asyncio.Event()

    def public(self) -> dict[str, Any]:
        """What the interface shows; no paths, codes or exceptions."""
        return {
            "state": self.state, "message": self.message,
            "attempt": self.attempts, "max_attempts": len(self.backoff),
            "can_restart": self.state in _NEEDS_PERSON,
        }

    def spoken(self) -> str:
        """What Iris answers when a message arrives without an engine ('' when nothing special)."""
        if self.state in {"restarting", "starting"}:
            return ("El motor de IA se cerró y lo estoy reiniciando. Espera unos segundos y vuelve a escribirme."
                    if self.state == "restarting" else
                    "El motor de IA todavía está arrancando. Espera un momento y vuelve a escribirme.")
        if self.state in _NEEDS_PERSON:
            return "El motor de IA no está funcionando. En el chat de IRIS OS tienes el motivo y «Reiniciar motor»."
        return ""

    @contextlib.contextmanager
    def hold(self) -> Iterator[None]:
        """No automatic restart while the block runs (an engine update stops and starts it itself)."""
        self._holds += 1
        try:
            yield
        finally:
            self._holds -= 1

    @property
    def _paused(self) -> bool:
        return self._holds > 0 or (self._manual is not None and not self._manual.done())

    async def _set(self, state: str, message: str = "") -> None:
        if (state, message) == (self.state, self.message):
            return
        if state != self.state:
            logger.info("AI engine: %s -> %s (attempt %d)", self.state, state, self.attempts)
        self.state, self.message = state, message
        if self.announce is not None:
            try:
                await self.announce(self.public())
            except Exception as exc:
                logger.warning("Could not announce the engine state: %s", type(exc).__name__)

    async def run(self) -> None:
        """Watch until cancelled (Core's shutdown ends the supervision, not the engine)."""
        try:
            while True:
                try:
                    await self.step()
                except Exception as exc:
                    log_failure(logger, "Engine supervision step failed", exc)
                self._looked = True
                _stop_if_cancelled()
                await self._wait(min(self.tick, STARTING_TICK) if self.state == "starting" else self.tick)
        finally:
            if self._manual is not None:
                self._manual.cancel()

    async def _wait(self, seconds: float) -> None:
        self._wake.clear()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._wake.wait(), seconds)
        _stop_if_cancelled()

    async def step(self) -> None:
        if self._paused:
            return
        record = await asyncio.to_thread(read_record)
        if record is None:
            self._record = self._gave_up = None
            self.attempts, self._healthy_since, self._silent_since = 0, None, None
            await self._set("off")
            return
        if record != self._record:
            if record != self._ours:
                self.attempts = 0  # Somebody else started this one: a fresh count.
                self._unseen = record
            self._record, self._healthy_since, self._silent_since, self._next_probe = record, None, None, 0.0
        if not await asyncio.to_thread(engine_gone, record):
            self._unseen = None
            await self._watch(record)
            return
        if self._gave_up == record:
            return
        if await asyncio.to_thread(closed_in_order, record, self._hermes_home()):
            logger.info("The AI engine closed in order; it is not restarted")
            await asyncio.to_thread(forget_engine, record)
            await self._set("off")
            return
        await self._recover(record)

    async def _watch(self, record: EngineRecord) -> None:
        now = self._clock()
        if now < self._next_probe:
            return
        healthy = await self._healthy()
        now = self._clock()
        if self._paused:
            return
        if healthy:
            self._silent_since, self._gave_up = None, None
            if self._healthy_since is None:
                self._healthy_since = now
            elif now - self._healthy_since >= self.stable_after:
                self.attempts = 0
            self._next_probe = now + self.healthy_probe
            await self._set("ready")
            return
        self._healthy_since = None
        if self._silent_since is None:
            self._silent_since = now
        if now - self._silent_since >= self.unresponsive_after:
            await self._set("unresponsive", _UNRESPONSIVE)
        elif self.state not in {"ready", "unresponsive"}:
            await self._set("starting", _STARTING)

    async def _recover(self, record: EngineRecord) -> None:
        if self._paused:
            return
        if self.attempts >= len(self.backoff):
            self._gave_up = record
            await self._set("failed", self.message if self.state == "failed" else _GAVE_UP)
            return
        if self._unseen == record:
            # It ended while Core was closed: nobody saw it crash. One start that counts as no attempt.
            logger.info("The AI engine was not running when IRIS opened; starting it")
            await self._set("starting", _STARTING)
        else:
            delay = self.backoff[self.attempts]
            self.attempts += 1
            logger.warning("The AI engine ended unexpectedly; attempt %d of %d in %.0f s",
                           self.attempts, len(self.backoff), delay)
            await self._set("restarting", "El motor de IA se cerró de golpe. Lo estoy reiniciando "
                                          f"(intento {self.attempts} de {len(self.backoff)})…")
            await self._wait(delay)
        # While it waited somebody may have stopped it on purpose, started it or begun an update.
        if self._paused or await asyncio.to_thread(read_record) != record:
            return
        if await asyncio.to_thread(self._updating):
            logger.info("An IRIS update is in progress; the AI engine is left to it")
            self.attempts -= self._unseen != record
            return
        self._unseen = None
        result = await self._run(self._launch, record)
        self._ours = await asyncio.to_thread(read_record)
        await self._settle(result, by_hand=False)

    async def _run(self, action: Callable[..., Awaitable[dict[str, Any]]], *args: Any) -> dict[str, Any]:
        self._starting = True
        try:
            return await action(*args)
        except Exception as exc:
            log_failure(logger, "The AI engine could not be launched", exc)
            return {"status": "error", "code": "launch_failed"}
        finally:
            self._starting = False

    async def _settle(self, result: dict[str, Any], *, by_hand: bool) -> None:
        status, code = str(result.get("status") or ""), str(result.get("code") or "")
        if status == "skipped":
            return  # Another window restarted or stopped it: the next step looks again.
        if status in _STARTED:
            if result.get("already_running"):
                # An engine answers that is not the recorded one: IRIS does not own it.
                record = await asyncio.to_thread(read_record)
                if record is not None and await asyncio.to_thread(engine_gone, record):
                    await asyncio.to_thread(forget_engine, record)
            await self._set("ready")
            return
        if status == "pending" or code == "gateway_not_listening":
            await self._set("starting", _STARTING)
            return
        logger.warning("The AI engine did not start: %s", code or status or "no answer")
        self._gave_up = await asyncio.to_thread(read_record)
        if code in _SETUP:
            await self._set("setup", _SETUP[code])
            return
        if code == "gateway_port_conflict":
            message = _PORT_TAKEN
        elif code in {"gateway_runtime_conflict", "gateway_runtime_unverified"}:
            message = _NOT_OURS
        elif code in _PREFLIGHT and result.get("message"):
            message = str(result["message"])[:400]
        else:
            message = _GAVE_UP
        if by_hand or self.attempts >= len(self.backoff):
            await self._set("failed", message)
        else:
            self._gave_up = None  # Attempts are left: the next step waits longer and tries again.

    async def wait_while_starting(self, limit: float = MESSAGE_WAIT) -> bool:
        """Wait while the engine is on its way. True when it was and now it answers; False at once when
        it already works, nothing is coming or it needs the person."""
        deadline, waited = self._clock() + limit, False
        while (not self._looked or self.state in _ON_ITS_WAY) and self._clock() < deadline:
            waited = True
            await asyncio.sleep(0.05)
        return waited and self.state == "ready"

    async def restart_now(self) -> dict[str, Any]:
        """«Reiniciar motor». Pressing it twice, or from two windows, is one restart."""
        if not self._starting and (self._manual is None or self._manual.done()):
            await self._set("restarting", "Estoy reiniciando el motor de IA. Puede tardar un par de minutos.")
            if self._manual is None or self._manual.done():
                self._manual = asyncio.create_task(self._restart_by_hand(), name="Iris-engine-restart")
        self._wake.set()
        return self.public()

    async def _restart_by_hand(self) -> None:
        self.attempts, self._gave_up = 0, None
        record = await asyncio.to_thread(read_record)
        if await self._healthy():
            await self._set("ready")
            return
        alive = record is not None and not await asyncio.to_thread(engine_gone, record)
        # A silent engine is asked to finish and then replaced; a dead one only needs a start.
        result = await (self._run(self._relaunch) if alive else self._run(self._launch, record))
        self._record = self._ours = await asyncio.to_thread(read_record)
        if result.get("status") == "skipped":
            result = {"status": "pending"}
        await self._settle(result, by_hand=True)


# ── Core's instance and routes ──────────────────────────────────

supervisor: EngineSupervisor | None = None


async def run_engine_supervisor(announce: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
    """Started by core.agent next to its other services."""
    global supervisor
    supervisor = EngineSupervisor(announce=announce)
    try:
        await supervisor.run()
    finally:
        supervisor = None


def public_state() -> dict[str, Any]:
    return supervisor.public() if supervisor is not None else {"state": "off", "can_restart": False}


def on_its_way() -> bool:
    """Whether the engine is starting by itself: nobody has to press anything."""
    return supervisor is not None and supervisor.state in _ON_ITS_WAY


def spoken_state() -> str:
    return supervisor.spoken() if supervisor is not None else ""


async def wait_while_starting() -> bool:
    """For a message (core.websocket_server): whether it had to wait for the engine and it is up now."""
    return supervisor is not None and await supervisor.wait_while_starting()


def hold_engine() -> contextlib.AbstractContextManager[None]:
    return supervisor.hold() if supervisor is not None else contextlib.nullcontext()


router = APIRouter()


@router.get("/api/engine/state")
async def engine_state() -> JSONResponse:
    return JSONResponse(public_state(), headers={"Cache-Control": "no-store"})


@router.post("/api/engine/restart")
async def engine_restart() -> JSONResponse:
    """Like every mutation, only from this computer (Core's middleware)."""
    if supervisor is None:
        return JSONResponse({"state": "failed", "can_restart": True, "message": _GAVE_UP}, status_code=503)
    return JSONResponse(await supervisor.restart_now(), status_code=202, headers={"Cache-Control": "no-store"})
