"""Hermes Doctor checks for IRIS' setup center.

This module keeps the setup/health logic separate from the IRIS OS UI.
It only inspects Hermes through shared runtime helpers and returns a secret-free
report that the frontend can render later as a setup center.
"""

from __future__ import annotations

import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.hermes_runtime import (
    clean_cli_output,
    get_hermes_config_path,
    get_hermes_env_path,
    get_hermes_home,
    get_hermes_repo,
    resolve_hermes_cli,
    run_hermes_cli,
)
from core.hermes_compatibility import hermes_compatibility
from core.safe_errors import log_failure, told

logger = logging.getLogger("IRIS.doctor")

# The person waits this long for the engine's commands, at most. `status` alone takes 7-10 s on the
# reference PC. One that is still working then is told as late, never as broken.
COMMANDS_WAIT_S = 25
_LATE = {"success": False, "returncode": None, "output": "", "timed_out": True,
         "error": "El motor de IA tardó más de lo normal en responder."}
_TRY_AGAIN = "Espera un momento y pulsa «Actualizar»."
_REINSTALL = "Vuelve a instalar IRIS OS con su instalador: tus datos se conservan."


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _line_value(output: str, label: str) -> str:
    pattern = rf"^\s*{re.escape(label)}\s*:\s*(.+?)\s*$"
    match = re.search(pattern, output or "", flags=re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def _path_state(path: Path) -> dict[str, Any]:
    exists = path.exists()
    meta: dict[str, Any] = {
        "path": str(path),
        "exists": exists,
        "kind": "missing",
    }
    if not exists:
        return meta

    try:
        stat = path.stat()
        meta.update({
            "kind": "directory" if path.is_dir() else "file",
            "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
        })
        if path.is_file():
            meta["size_bytes"] = stat.st_size
    except OSError as exc:
        meta["error"] = told(logger, exc, "No se pudo leer.")
    return meta


def _check(
    check_id: str,
    label: str,
    status: str,
    summary: str,
    *,
    detail: str = "",
    recommendation: str = "",
    actions: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": check_id,
        "label": label,
        "status": status,
        "summary": summary,
        "detail": detail,
        "recommendation": recommendation,
        "actions": actions or [],
        "meta": meta or {},
    }


def _output_excerpt(result: dict[str, Any], limit: int = 700) -> str:
    text = clean_cli_output(str(result.get("error") or result.get("output") or ""))
    if len(text) > limit:
        return text[:limit].rstrip() + "..."
    return text


def _command_summary(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "success": bool(result.get("success")),
        "returncode": result.get("returncode"),
        "error": _output_excerpt(result, 500) if not result.get("success") else "",
        "cli_path": result.get("cli_path") or "",
    }


def _parse_status(output: str) -> dict[str, str]:
    return {
        "project": _line_value(output, "Project"),
        "python": _line_value(output, "Python"),
        "model": _line_value(output, "Model"),
        "provider": _line_value(output, "Provider"),
        "env_file": _line_value(output, ".env file"),
        # Hermes 1.0 prints a short summary whose row is just «Gateway».
        "gateway_service": _line_value(output, "Gateway Service") or _line_value(output, "Gateway"),
        "scheduled_jobs": _line_value(output, "Scheduled Jobs"),
        "sessions": _line_value(output, "Sessions"),
    }


def _summarize_skills(output: str) -> dict[str, Any]:
    text = output or ""
    enabled = re.search(r"(\d+)\s+enabled", text, flags=re.IGNORECASE)
    disabled = re.search(r"(\d+)\s+disabled", text, flags=re.IGNORECASE)
    builtin = re.search(r"(\d+)\s+builtin", text, flags=re.IGNORECASE)
    hub = re.search(r"(\d+)\s+hub[-\s]?installed", text, flags=re.IGNORECASE)
    local = re.search(r"(\d+)\s+local", text, flags=re.IGNORECASE)
    return {
        "enabled": int(enabled.group(1)) if enabled else None,
        "disabled": int(disabled.group(1)) if disabled else None,
        "builtin": int(builtin.group(1)) if builtin else None,
        "hub_installed": int(hub.group(1)) if hub else None,
        "local": int(local.group(1)) if local else None,
    }


def _summarize_mcp(output: str) -> dict[str, Any]:
    rows = []
    for line in (output or "").splitlines():
        clean = line.strip()
        if not clean or clean.lower().startswith(("name ", "install ", "catalog", "available")):
            continue
        if re.match(r"^[A-Za-z0-9_.-]+\s+\w+", clean):
            rows.append(clean)
    return {"catalog_rows": len(rows), "rows_preview": rows[:8]}


def _summarize_cron(output: str) -> dict[str, Any]:
    text = output or ""
    gateway_down = bool(re.search(r"gateway\s+is\s+not\s+running|will\s+not\s+fire", text, re.I))
    gateway_up = bool(re.search(r"gateway\s+is\s+running|scheduler\s+running", text, re.I))
    no_jobs = bool(re.search(r"no\s+scheduled\s+jobs", text, re.I))
    return {
        "gateway_running": False if gateway_down else (True if gateway_up else None),
        "no_jobs": no_jobs,
        "warning": "El servicio de IA está detenido: las tareas programadas no se ejecutan solas." if gateway_down else "",
    }


def _kanban_probe() -> dict[str, Any]:
    try:
        from core.hermes_kanban import read_board

        result = read_board()
    except Exception as exc:
        return {
            "success": False,
            "error": told(logger, exc, "No pude leer el Tablero de tareas. Vuelve a comprobarlo en un momento."),
            "counts": {},
            "task_count": None,
        }

    tasks = result.get("tasks") if isinstance(result, dict) else []
    return {
        "success": bool(result.get("success")) if isinstance(result, dict) else False,
        "error": str(result.get("error") or "")[:700] if isinstance(result, dict) else "",
        "board": result.get("board") if isinstance(result, dict) else "",
        "boards": result.get("boards") if isinstance(result, dict) else [],
        "counts": result.get("counts") if isinstance(result, dict) else {},
        "task_count": len(tasks) if isinstance(tasks, list) else None,
    }


_SKILL_RETRY = "Detén IRIS (Configuración, botón «Stop») y vuelve a abrirla: IRIS OS la actualiza al arrancar."


def _iris_skill_check(home: Path) -> dict[str, Any]:
    """The iris-os skill IRIS OS keeps in the motor de IA's profile (core.iris_skill_lifecycle)."""
    from core.iris_skill_lifecycle import inspect_iris_skill, last_start_sync

    found = inspect_iris_skill(hermes_home=home)
    start = last_start_sync() or {}
    state = found.get("state")
    installed = found.get("installed_version") or "?"
    bundled = found.get("bundled_version") or "?"
    failed = ("" if start.get("ok", True) else str(start.get("detail") or "")) or str(found.get("detail") or "")
    meta = {**found, "start_sync": start}

    def check(status: str, summary: str, recommendation: str = "") -> dict[str, Any]:
        return _check("iris_skill", "Skill de IRIS OS", status, summary, detail=failed,
                      recommendation=recommendation, meta=meta)

    if start.get("status") == "remote":
        return check("info", "El motor de IA es remoto; IRIS OS no instala su skill en este equipo.")
    if state == "current":
        return check("ok", f"La skill de IRIS OS está al día en el motor de IA (versión {bundled}).")
    if state == "no_profile":
        return check("info", "El motor de IA todavía no tiene perfil; la skill se instala al terminar la configuración.")
    if state == "unavailable":
        return check("error", "Esta instalación de IRIS OS no incluye su skill completa.",
                     "Vuelve a instalar IRIS OS con su instalador.")
    if state == "conflict":
        return check("warning", "Hay otra skill llamada iris-os que IRIS OS no instaló; se dejó sin cambios.",
                     "Si no la necesitas, cambia el nombre de su carpeta; luego detén IRIS (Configuración, "
                     "botón «Stop») y vuelve a abrirla para que IRIS OS instale la suya.")
    if state == "stale":
        return check("warning", f"La skill de IRIS OS del motor de IA no es la de esta versión "
                                f"(tiene {installed}; IRIS OS trae {bundled}).", _SKILL_RETRY)
    if state == "missing":
        return check("warning", "El motor de IA no tiene la skill de IRIS OS.", _SKILL_RETRY)
    return check("warning", "No se pudo revisar la skill de IRIS OS del motor de IA.", _SKILL_RETRY)


def _service_answers() -> bool | None:
    """Whether the engine's service answers right now, whatever its slower commands say."""
    try:
        from core.config import IRISConfig
        from wizard.health_check import HERMES_DEFAULT_URL, check_gateway_health

        health = asyncio.run(check_gateway_health(IRISConfig.load().hermes_url or HERMES_DEFAULT_URL))
        return bool(health.get("ok"))
    except Exception as exc:
        log_failure(logger, "AI engine health", exc, level=logging.WARNING)
        return None


def _run_commands(commands: dict[str, list[str]]) -> tuple[dict[str, dict[str, Any]], bool | None]:
    """The engine's commands at once, and its health; nothing here waits past COMMANDS_WAIT_S."""
    executor = ThreadPoolExecutor(max_workers=len(commands) + 1)
    health = executor.submit(_service_answers)
    futures = {name: executor.submit(run_hermes_cli, args, timeout=COMMANDS_WAIT_S)
               for name, args in commands.items()}
    wait([health, *futures.values()], timeout=COMMANDS_WAIT_S)
    executor.shutdown(wait=False)  # A late command ends by its own limit; nobody waits for it.
    return ({name: future.result() if future.done() else dict(_LATE) for name, future in futures.items()},
            health.result() if health.done() else None)


def _overall_status(checks: list[dict[str, Any]]) -> str:
    statuses = {str(c.get("status")) for c in checks}
    if "error" in statuses:
        return "error"
    if "warning" in statuses:
        return "warning"
    return "ready"


def hermes_doctor() -> dict[str, Any]:
    """Run a Hermes setup/health inspection for IRIS.

    The report intentionally avoids raw .env contents, tokens, API keys, and
    unrestricted command output. It is suitable for frontend display.
    """
    home = get_hermes_home()
    repo = get_hermes_repo()
    config = get_hermes_config_path()
    env_file = get_hermes_env_path()
    cli = resolve_hermes_cli()

    checks: list[dict[str, Any]] = []

    checks.append(_check(
        "hermes_home",
        "Carpeta del motor de IA",
        "ok" if home.exists() else "warning",
        "La carpeta de datos del motor de IA existe." if home.exists() else "El motor de IA todavía no tiene su carpeta de datos.",
        recommendation="" if home.exists() else "Elige tu IA en Configuración: IRIS crea la carpeta al guardarla.",
        meta=_path_state(home),
    ))
    checks.append(_check(
        "hermes_repo",
        "Motor de IA instalado",
        "ok" if repo.exists() else "error",
        "El motor de IA está instalado." if repo.exists() else "No se encontró el motor de IA.",
        recommendation="" if repo.exists() else _REINSTALL,
        meta=_path_state(repo),
    ))
    checks.append(_check(
        "hermes_cli",
        "Programa del motor de IA",
        "ok" if cli else "error",
        "El programa del motor de IA está listo." if cli else "IRIS no encuentra el programa del motor de IA.",
        recommendation="" if cli else _REINSTALL,
        meta={"cli_path": cli or ""},
    ))
    checks.append(_check(
        "config_file",
        "Ajustes del motor de IA",
        "ok" if config.exists() else "warning",
        "Los ajustes del motor de IA están guardados (config.yaml)." if config.exists() else "El motor de IA todavía no tiene ajustes guardados.",
        recommendation="" if config.exists() else "Elige tu IA en Configuración para crearlos.",
        meta=_path_state(config),
    ))
    checks.append(_check(
        "env_file",
        "Claves del motor de IA",
        "ok" if env_file.exists() else "info",
        "El archivo de claves existe; aquí no se muestra lo que guarda." if env_file.exists() else "No hay archivo de claves. Es normal si entraste con tu cuenta en vez de una clave.",
        recommendation="",
        meta=_path_state(env_file),
    ))

    # Hermes 1.0 removed `hermes mcp catalog` and optional-mcps/ (MCP servers are entries of its
    # plugin catalog now); there the row reads the configured servers with `hermes mcp list`.
    mcp_catalog_cli = (repo / "optional-mcps").is_dir()
    results, service_ok = _run_commands({
        "version": ["--version"],
        "status": ["status"],
        "cron": ["cron", "status"],
        "skills": ["skills", "list", "--source", "all"],
        "mcp": ["mcp", "catalog"] if mcp_catalog_cli else ["mcp", "list"],
    })
    late = {name for name, result in results.items() if result.get("timed_out")}
    # A late answer is no failure while the service itself answers.
    late_status = "info" if service_ok else "warning"

    def state(name: str, failed: str = "warning") -> str:
        return "ok" if results[name].get("success") else (late_status if name in late else failed)

    def said(name: str, good: str, bad: str) -> str:
        return good if results[name].get("success") else (_LATE["error"] if name in late else bad)

    def advice(name: str, bad: str) -> str:
        if results[name].get("success"):
            return ""
        return ("" if service_ok else _TRY_AGAIN) if name in late else bad

    version = results["version"]
    status = results["status"]
    cron = results["cron"]
    skills = results["skills"]
    mcp = results["mcp"]
    kanban = _kanban_probe()

    # Reuse the version probe already executed in the parallel Doctor batch.
    # This avoids invoking the engine's launcher twice on every refresh while
    # keeping the IRIS policy visible next to Hermes' own health checks.
    compatibility = hermes_compatibility(version_result=version)
    checks.extend(compatibility.get("checks", []))

    parsed_status = _parse_status(status.get("output", ""))
    cron_summary = _summarize_cron(cron.get("output", ""))
    skills_summary = _summarize_skills(skills.get("output", ""))
    skills_browse_summary = {"deferred": True}
    mcp_summary = _summarize_mcp(mcp.get("output", ""))

    checks.append(_check(
        "version",
        "Versión del motor de IA",
        state("version"),
        said("version", (version.get("output") or "Versión no disponible.")[:160], "El motor de IA no dijo su versión."),
        detail=_output_excerpt(version) if not version.get("success") else "",
        recommendation=advice("version", _REINSTALL),
        meta=_command_summary(version),
    ))
    checks.append(_check(
        "status",
        "Estado del motor de IA",
        state("status", "error"),
        said("status", "El motor de IA responde.", "El motor de IA no pudo dar su estado."),
        detail=_output_excerpt(status) if not status.get("success") else "",
        recommendation=advice("status", "Pulsa «Actualizar». Si sigue igual, usa «Reiniciar IRIS» aquí, en Servicio de IA."),
        meta={"parsed": parsed_status, "command": _command_summary(status)},
    ))

    gateway_text = (parsed_status.get("gateway_service") or "").lower()
    # Its health is the truth of this moment; the commands' text only answers when nobody else does.
    gateway_stopped = (not service_ok) if service_ok is not None else (
        "stopped" in gateway_text or cron_summary.get("gateway_running") is False)
    if service_ok:
        cron_summary["warning"] = ""
    checks.append(_check(
        "gateway",
        "Servicio de IA",
        "warning" if gateway_stopped else ("ok" if service_ok or parsed_status.get("gateway_service") else "info"),
        "El servicio de IA está detenido; las tareas programadas no se ejecutan solas." if gateway_stopped else "El servicio de IA está en marcha.",
        recommendation="Pulsa «Iniciar IRIS» en Servicio de IA para que las tareas programadas se ejecuten." if gateway_stopped else "",
        actions=[{
            "id": "start_gateway",
            "label": "Iniciar el servicio de IA",
            "method": "POST",
            "endpoint": "/api/start-gateway",
            "risk": "safe",
        }] if gateway_stopped else [],
        meta={"gateway_service": parsed_status.get("gateway_service"), "cron": cron_summary},
    ))
    checks.append(_check(
        "cron",
        "Tareas programadas",
        "warning" if cron_summary.get("warning") else state("cron"),
        cron_summary.get("warning") or said("cron", "Las tareas programadas responden.", "Las tareas programadas no respondieron bien."),
        detail=_output_excerpt(cron) if not cron.get("success") else "",
        recommendation="Pulsa «Iniciar IRIS» en Servicio de IA para que las tareas programadas se ejecuten." if cron_summary.get("warning") else advice("cron", _TRY_AGAIN),
        meta={"summary": cron_summary, "command": _command_summary(cron)},
    ))
    checks.append(_check(
        "skills_installed",
        "Skills instaladas",
        state("skills"),
        said("skills", "El motor de IA lee sus skills instaladas.", "No se pudo leer la lista de skills."),
        detail=_output_excerpt(skills) if not skills.get("success") else "",
        recommendation=advice("skills", "Abre la app Skills y pulsa «Actualizar»."),
        meta={"summary": skills_summary, "command": _command_summary(skills)},
    ))
    checks.append(_iris_skill_check(home))
    checks.append(_check(
        "skills_marketplace",
        "Habilidades de IA",
        "info",
        "Se revisa aparte para que el diagnóstico abra rápido.",
        detail="Abre «Habilidades de IA» para ver el catálogo.",
        recommendation="",
        meta={"summary": skills_browse_summary, "deferred_to": "/api/skills/marketplace"},
    ))
    checks.append(_check(
        "mcp_catalog",
        "Herramientas MCP",
        state("mcp"),
        said("mcp", "El motor de IA lee sus herramientas MCP.", "No se pudo leer la lista de herramientas MCP."),
        detail=_output_excerpt(mcp) if not mcp.get("success") else "",
        recommendation=advice("mcp", "Abre Herramientas MCP y pulsa «Actualizar»."),
        meta={"summary": mcp_summary, "command": _command_summary(mcp)},
    ))
    checks.append(_check(
        "kanban",
        "Tablero de tareas",
        "ok" if kanban.get("success") else "warning",
        "El Tablero de tareas responde." if kanban.get("success") else "El Tablero de tareas no respondió.",
        detail=str(kanban.get("error") or "")[:700],
        recommendation="" if kanban.get("success") else "Abre el Tablero de tareas y pulsa «Actualizar».",
        meta=kanban,
    ))

    issues = [c for c in checks if c.get("status") in {"warning", "error"}]
    recommendations: list[str] = []
    for recommendation in compatibility.get("recommendations", []):
        text = str(recommendation or "").strip()
        if text and text not in recommendations:
            recommendations.append(text)
    for item in issues:
        rec = str(item.get("recommendation") or "").strip()
        if rec and rec not in recommendations:
            recommendations.append(rec)

    overall = _overall_status(checks)
    compatibility_state = str(compatibility.get("overall_status") or "")
    summary_label = (
        "Motor de IA listo"
        if overall == "ready"
        else str(compatibility.get("summary", {}).get("label") or "Revisa el motor de IA")
        if compatibility_state in {"warning", "error"}
        else ("El motor de IA tiene errores" if overall == "error" else "Revisa el motor de IA")
    )
    return {
        "success": overall != "error",
        "generated_at": _utc_now(),
        "overall_status": overall,
        "incomplete": bool(late),  # Core shows this report and does not keep it.
        "summary": {
            "label": summary_label,
            "headline": compatibility.get("summary", {}).get("headline", ""),
            "issue_count": len(issues),
            "critical_count": sum(1 for c in checks if c.get("status") == "error"),
            "warning_count": sum(1 for c in checks if c.get("status") == "warning"),
        },
        "paths": {
            "home": _path_state(home),
            "repo": _path_state(repo),
            "config": _path_state(config),
            "env": _path_state(env_file),
            "cli": cli or "",
        },
        "runtime": {
            "version": (version.get("output") or "").strip(),
            "status": parsed_status,
            "skills": skills_summary,
            "skills_marketplace": skills_browse_summary,
            "mcp": mcp_summary,
            "cron": cron_summary,
            "kanban": kanban,
        },
        "compatibility": compatibility,
        "checks": checks,
        "issues": issues,
        "recommendations": recommendations,
        "commands": {
            "status": _command_summary(status),
            "version": _command_summary(version),
            "cron_status": _command_summary(cron),
            "skills_list": _command_summary(skills),
            "skills_browse": {"success": True, "deferred": True, "error": "", "cli_path": cli or ""},
            "mcp_catalog": _command_summary(mcp),
        },
        "quick_actions": [
            {
                "id": "refresh_doctor",
                "label": "Actualizar",
                "method": "GET",
                "endpoint": "/api/hermes/doctor",
                "risk": "safe",
            },
            {
                "id": "start_gateway",
                "label": "Iniciar el servicio de IA",
                "method": "POST",
                "endpoint": "/api/start-gateway",
                "risk": "safe",
                "enabled": gateway_stopped,
            },
        ],
    }


__all__ = ["hermes_doctor"]
