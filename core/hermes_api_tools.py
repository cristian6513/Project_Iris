"""Repair only Iris' API tool selection, using the installed Hermes resolver.

The same worker applies Permisos' engine blocks (``capability_permissions.engine_blocks``)
as ``agent.disabled_toolsets`` entries, which Hermes honours on every surface, keeps Nous'
hosted connectors off while Permisos blocks them, and keeps Nous' free-tier guest off while a
profile never chose (Hermes 0.23+). ``ensure_connectors_policy`` runs only the connectors step,
before the gateway and Wake's ``hermes serve`` start. Both also move the places that name a Gemini
model Google retired to Gemini 3.8 Flash; ``core.retired_models`` handles the worker's report
(``retired_models``): the conversation models, the selector's list and one notice in the Bandeja.

Raw toolset names are not proof: ``all``, ``*`` and plugin composites can bring
back an excluded tool. Cache only the worker's verified file hashes, by home,
runtime and blocks; a config/env/managed-policy edit requires another verification.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import threading
import time
from pathlib import Path

from core.hermes_runtime import (
    API_SERVER_TOOLS_OFF,
    NO_WINDOW,
    get_hermes_config_path,
    get_hermes_repo,
    hermes_python_prefix,
    hermes_subprocess_env,
    hermes_timeout,
)

logger = logging.getLogger(__name__)
_lock = threading.RLock()
_verified: dict[tuple[str, str], tuple[str, dict[str, str | None]]] = {}


def _hash_file(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _profile_home(profile: str | None) -> Path:
    from core.hermes_continuity import valid_profile_name

    home = get_hermes_config_path().parent.resolve()
    name = str(profile or "").strip().lower()
    if not name or name == "default":
        return home
    if not valid_profile_name(name):
        raise ValueError("Invalid Hermes profile")
    target = (home / "profiles" / name).resolve(strict=True)
    if not target.is_relative_to(home / "profiles") or not target.is_dir():
        raise ValueError("Hermes profile is outside its home")
    return target


def _permission_blocks(home: Path | None = None) -> tuple[str, ...]:
    """Permisos' blocks; with ``home``, also ``plugin:*`` while an engine plugin of that profile
    is not allowed (``core.engine_plugins``: the worker reads which toolsets from the record)."""
    from core.capability_permissions import engine_blocks

    blocks = engine_blocks()
    if home is not None:
        from core.engine_plugins import ENGINE_PLUGINS_ALL, blocked_plugins

        if blocked_plugins(home):
            blocks = (*blocks, ENGINE_PLUGINS_ALL)
    return blocks


def _run_worker(repo: Path, prefix: list[str], env: dict[str, str], *extra: str,
                blocks: tuple[str, ...]) -> tuple[int, dict]:
    worker = Path(__file__).with_name("hermes_api_tools_worker.py")
    result = subprocess.run(
        [
            *prefix,
            "-B",
            str(worker),
            "--hermes-root",
            str(repo),
            "--blocked",
            *API_SERVER_TOOLS_OFF,
            "--permission-blocks",
            *blocks,
            *extra,
        ],
        cwd=str(repo),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=hermes_timeout(60),
        creationflags=NO_WINDOW,
        check=False,
    )
    lines = [
        line.removeprefix("IRIS_API_TOOLS=")
        for line in result.stdout.splitlines()
        if line.startswith("IRIS_API_TOOLS=")
    ]
    payload = json.loads(lines[-1]) if lines else {}
    return result.returncode, payload if isinstance(payload, dict) else {}


def _note_retired_models(payload: dict, profile: str | None) -> None:
    """The worker's ``retired_models`` report to ``core.retired_models``; never raises."""
    if "retired_models" not in payload:
        return
    try:
        from core.retired_models import apply_engine_report

        apply_engine_report(payload["retired_models"], profile)
    except Exception:
        logger.warning("Retired model report not handled", exc_info=True)


def ensure_connectors_policy(profile: str | None = None) -> str:
    """Nous' hosted connectors as Permisos says, before the gateway or Wake's ``hermes serve`` start.

    While «Conectores en la nube» is blocked the profile gets ``tools.connectors.enabled: false``;
    when it is allowed, Iris puts back what it replaced (``apply_connectors_policy``). Respects a
    managed config and uses Hermes' own writer, so it runs in the engine's Python (~0.3 s).
    Returns the worker's outcome (``off``, ``restored``, ``unchanged``, ``managed``, ``absent``...),
    ``unavailable`` without an engine, or ``failed``. Never raises: a start does not wait on it,
    and every chat turn checks again (``ensure_api_tools``).
    """
    try:
        home, repo = _profile_home(profile), get_hermes_repo().resolve()
        prefix = hermes_python_prefix()
        if not prefix:
            return "unavailable"
        env = hermes_subprocess_env()
        env["HERMES_HOME"] = str(home)
        with _lock:  # never beside a turn's verification of the same profile
            _, payload = _run_worker(repo, prefix, env, "--connectors-only", blocks=_permission_blocks())
        _note_retired_models(payload, profile)
        outcome = payload.get("connectors")
        return outcome if isinstance(outcome, str) and outcome.isidentifier() else "failed"
    except Exception:
        return "failed"


# Refusals that asking again cannot change: the profile's config or the engine say so.
_FINAL_REFUSALS = frozenset({"toolsets", "blocks", "held", "managed", "composite", "config", ""})


def _verify(profile: str | None) -> tuple[bool, str, bool]:
    """(verified, reason for the log, worth another try)."""
    try:
        home, repo = _profile_home(profile), get_hermes_repo().resolve()
        prefix = hermes_python_prefix()
        if not prefix:
            return False, "", False  # no engine here (the wizard has not run): nothing went wrong
        blocks = _permission_blocks(home)
        env = hermes_subprocess_env()
        env["HERMES_HOME"] = str(home)
        # Never log this hash's input: an environment can contain credentials.
        environment = hashlib.sha256(json.dumps([sorted(env.items()), blocks]).encode()).hexdigest()
        key = (str(home), str(repo))
        with _lock:
            cached = _verified.get(key)
            if (
                cached
                and cached[0] == environment
                and all(_hash_file(Path(path)) == digest for path, digest in cached[1].items())
            ):
                return True, "", False
            returncode, payload = _run_worker(repo, prefix, env, blocks=blocks)
            _note_retired_models(payload, profile)
            hashes = payload.get("files")
            if returncode or payload.get("ok") is not True or not isinstance(hashes, dict):
                if not payload:
                    return False, f"la comprobación terminó sin respuesta (código {returncode})", True
                why = payload.get("why")
                why = why if isinstance(why, str) and why.isidentifier() else ""
                return False, f"el motor de IA no la aceptó ({why or 'sin detalle'})", why not in _FINAL_REFUSALS
            # A write after verification is not accepted as the worker's result.
            if str(home / "config.yaml") not in hashes or any(
                _hash_file(Path(path)) != digest for path, digest in hashes.items()
            ):
                return False, "la configuración cambió mientras se comprobaba", True
            _verified[key] = (environment, hashes)
            return True, "", False
    except subprocess.TimeoutExpired:
        return False, "la comprobación tardó demasiado", False
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        detail = f" ({exc.strerror})" if isinstance(exc, OSError) and exc.strerror else ""
        return False, type(exc).__name__ + detail, isinstance(exc, OSError)


def ensure_api_tools(profile: str | None = None) -> bool:
    """False means no verified policy: the caller must not start a chat turn or a run.

    A failure that may pass (the engine's Python did not answer, somebody was writing the config)
    is tried once more; the reason of the last one goes to the log, without profile text.
    """
    for last in (False, True):
        verified, reason, again = _verify(profile)
        if verified:
            return True
        if last or not again:
            if reason:
                logger.warning("No se verificaron las herramientas del chat: %s.", reason)
            return False
        logger.info("Herramientas del chat: segundo intento, %s.", reason)
        time.sleep(0.2)
    return False
