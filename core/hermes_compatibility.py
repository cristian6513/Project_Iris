"""IRIS/Hermes compatibility policy and local inspection.

The UI should never guess a Hermes feature from a version string alone. This
module keeps a small, explicit baseline for IRIS and combines it with checks of
the local launcher and supported install layout. Live feature availability is
negotiated separately through the Hermes capabilities endpoint. The report is
deliberately secret-free so it can be shown in IRIS OS Doctor and the wizard.
"""

from __future__ import annotations

import os
import platform
import re
from typing import Any

from core.hermes_runtime import (
    get_hermes_config_path,
    get_hermes_home,
    get_hermes_repo,
    resolve_hermes_cli,
    run_hermes_cli,
)


# Hermes 0.20 and 0.21 are the release families IRIS validates against,
# including the native wake-word, OAuth and local API contracts. Hermes 0.19
# remains the minimum supported chat/runtime baseline; optional features are
# still negotiated live instead of being promised from a version number.
IRIS_MIN_HERMES_VERSION = (0, 19, 0)
IRIS_MIN_HERMES_VERSION_TEXT = ".".join(str(part) for part in IRIS_MIN_HERMES_VERSION)
# 0.23 validated on 0.23.3 (QA27, 2026-11-20); 0.22 was never validated.
# 1.0 checked on 1.0.0's evaluation stage (2026-12-08, artifacts/hermes-1-0-0-20261208); the
# QA build that ships it confirms it.
IRIS_VALIDATED_HERMES_SERIES = ((0, 20), (0, 21), (0, 23), (1, 0))
IRIS_VALIDATED_HERMES_VERSION = "0.20.x, 0.21.x, 0.23.x y 1.0.x"

_SEMVER_RE = re.compile(r"(?<!\d)(?:v(?:ersion)?\s*)?(\d+)\.(\d+)\.(\d+)(?!\d)", re.I)


def parse_hermes_version(value: str) -> tuple[int, int, int] | None:
    """Extract the first semantic version from tolerant Hermes CLI output."""
    match = _SEMVER_RE.search(value or "")
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def format_version(value: tuple[int, int, int] | None) -> str:
    return ".".join(str(part) for part in value) if value else "No disponible"


def platform_support(
    system_name: str | None = None,
    machine: str | None = None,
    environ: dict[str, str] | None = None,
) -> dict[str, str | bool]:
    """Return Hermes' published platform tier without running a subprocess."""
    system = (system_name or platform.system()).strip().lower()
    arch = (machine or platform.machine()).strip().lower().replace("amd64", "x86_64")
    normalized_arch = "arm64" if arch in {"aarch64", "arm64"} else arch
    env = os.environ if environ is None else environ
    is_termux = bool(env.get("TERMUX_VERSION") or "com.termux" in env.get("PREFIX", "").lower())
    is_nix = any(env.get(key) for key in ("IN_NIX_SHELL", "NIX_STORE", "NIX_PROFILES"))

    if is_termux:
        if normalized_arch == "arm64":
            return {
                "status": "best_effort",
                "tier": "Tier 2",
                "label": "Android/Termux con soporte limitado",
                "detail": "El motor de IA solo admite Android/Termux de forma limitada; algunas funciones no están disponibles.",
                "system": "Android/Termux",
                "architecture": normalized_arch,
                "supported": False,
            }
        return {
            "status": "unsupported",
            "tier": "No compatible",
            "label": "Android/Termux no compatible",
            "detail": "El motor de IA solo admite Android/Termux sobre ARM64, y de forma limitada.",
            "system": "Android/Termux",
            "architecture": normalized_arch or "desconocida",
            "supported": False,
        }
    if is_nix and system in {"linux", "darwin"}:
        return {
            "status": "best_effort",
            "tier": "Tier 2",
            "label": "Nix con soporte limitado",
            "detail": "El motor de IA solo admite Nix y NixOS de forma limitada; una actualización puede romperlo.",
            "system": system_name or platform.system(),
            "architecture": normalized_arch or "desconocida",
            "supported": False,
        }

    if system == "windows" and normalized_arch in {"x86_64", "arm64"}:
        return {
            "status": "supported",
            "tier": "Tier 1",
            "label": "Windows compatible",
            "detail": "Tu Windows es compatible con IRIS y con su motor de IA.",
            "system": system_name or platform.system(),
            "architecture": normalized_arch,
            "supported": True,
        }
    if system == "linux" and normalized_arch in {"x86_64", "arm64"}:
        return {
            "status": "supported",
            "tier": "Tier 1",
            "label": "Linux/WSL compatible",
            "detail": "El motor de IA admite Linux y WSL2 en x64 y ARM64.",
            "system": system_name or platform.system(),
            "architecture": normalized_arch,
            "supported": True,
        }
    if system == "darwin" and normalized_arch == "arm64":
        return {
            "status": "supported",
            "tier": "Tier 1",
            "label": "macOS Apple Silicon compatible",
            "detail": "El motor de IA admite macOS sobre Apple Silicon.",
            "system": system_name or platform.system(),
            "architecture": normalized_arch,
            "supported": True,
        }
    if system == "linux":
        return {
            "status": "best_effort",
            "tier": "Best effort",
            "label": "Plataforma con soporte limitado",
            "detail": "El motor de IA no se prueba en este sistema; puede funcionar, pero IRIS no puede garantizar todas las funciones.",
            "system": system_name or platform.system(),
            "architecture": normalized_arch or "desconocida",
            "supported": False,
        }
    return {
        "status": "unsupported",
        "tier": "No compatible",
        "label": "Plataforma no compatible",
        "detail": "El motor de IA no admite esta combinación de sistema y procesador.",
        "system": system_name or platform.system(),
        "architecture": normalized_arch or "desconocida",
        "supported": False,
    }


def _check(
    check_id: str,
    label: str,
    status: str,
    summary: str,
    *,
    recommendation: str = "",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": check_id,
        "label": label,
        "status": status,
        "summary": summary,
        "recommendation": recommendation,
        "meta": meta or {},
    }


def hermes_compatibility(
    *,
    version_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect the local Hermes installation against IRIS' safe baseline."""
    platform_info = platform_support()
    cli = resolve_hermes_cli()
    home = get_hermes_home()
    repo = get_hermes_repo()
    config = get_hermes_config_path()
    checks: list[dict[str, Any]] = []
    recommendations: list[str] = []

    platform_status = "ok" if platform_info["supported"] else (
        "warning" if platform_info["status"] == "best_effort" else "error"
    )
    platform_recommendation = ""
    if platform_status == "warning":
        platform_recommendation = "No le confíes automatizaciones importantes en este sistema."
    elif platform_status == "error":
        platform_recommendation = "Usa IRIS en Windows 10 u 11."
    checks.append(_check(
        "iris_platform",
        "Plataforma",
        platform_status,
        str(platform_info["detail"]),
        recommendation=platform_recommendation,
        meta=platform_info,
    ))
    if platform_recommendation:
        recommendations.append(platform_recommendation)

    layout_ok = bool(cli and repo.exists())
    layout_recommendation = ""
    if not cli:
        layout_recommendation = "Vuelve a instalar IRIS OS con su instalador: tus datos se conservan."
    elif not repo.exists():
        layout_recommendation = "Falta parte del motor de IA. Vuelve a instalar IRIS OS con su instalador: tus datos se conservan."
    checks.append(_check(
        "iris_install_layout",
        "Instalación completa",
        "ok" if layout_ok else "error",
        "El motor de IA está completo en este equipo." if layout_ok else (
            "No se encontró el motor de IA." if not cli else "La instalación del motor de IA parece incompleta."
        ),
        recommendation=layout_recommendation,
        meta={
            "cli_path": cli or "",
            "home": str(home),
            "repo": str(repo),
            "repo_exists": repo.exists(),
            "config_exists": config.exists(),
        },
    ))
    if layout_recommendation:
        recommendations.append(layout_recommendation)

    version_probe = (
        version_result
        if version_result is not None
        else run_hermes_cli(["--version"], timeout=8) if cli else {}
    )
    version_text = str(version_probe.get("output") or "")
    version = parse_hermes_version(version_text)
    if not cli:
        version_status = "error"
        version_summary = "No hay versión que comprobar: falta el motor de IA."
        version_recommendation = "Vuelve a instalar IRIS OS con su instalador: tus datos se conservan."
    elif version_probe.get("timed_out"):
        version_status = "info"  # A busy PC says nothing about the installation.
        version_summary = "El motor de IA tardó en decir su versión."
        version_recommendation = ""
    elif not version_probe.get("success"):
        version_status = "error"
        version_summary = "El motor de IA está instalado, pero no pudo decir su versión."
        version_recommendation = "Vuelve a instalar IRIS OS con su instalador: tus datos se conservan."
    elif not version:
        version_status = "warning"
        version_summary = "El motor de IA respondió, pero IRIS no reconoce su versión."
        version_recommendation = "Actualiza IRIS OS y vuelve a comprobarlo."
    elif version < IRIS_MIN_HERMES_VERSION:
        version_status = "warning"
        version_summary = (
            f"El motor de IA {format_version(version)} funciona con límites; "
            f"IRIS lo admite por completo desde la {IRIS_MIN_HERMES_VERSION_TEXT}."
        )
        version_recommendation = "Actualiza IRIS OS para tener todas las funciones."
    elif version[:2] not in IRIS_VALIDATED_HERMES_SERIES:
        version_status = "warning"
        version_summary = (
            f"El motor de IA {format_version(version)} cumple el mínimo, pero IRIS no se probó con él "
            f"(probado con {IRIS_VALIDATED_HERMES_VERSION})."
        )
        version_recommendation = "Prueba tus automatizaciones antes de confiar en ellas."
    else:
        version_status = "ok"
        version_summary = (
            f"El motor de IA {format_version(version)} es compatible con IRIS "
            f"(mínimo {IRIS_MIN_HERMES_VERSION_TEXT}; probado con {IRIS_VALIDATED_HERMES_VERSION})."
        )
        version_recommendation = ""
    checks.append(_check(
        "iris_hermes_version",
        "Versión compatible",
        version_status,
        version_summary,
        recommendation=version_recommendation,
        meta={
            "installed": format_version(version),
            "minimum": IRIS_MIN_HERMES_VERSION_TEXT,
            "validated": IRIS_VALIDATED_HERMES_VERSION,
            "raw": version_text[:300],
        },
    ))
    if version_recommendation:
        recommendations.append(version_recommendation)

    config_status = "ok" if config.exists() else "warning"
    config_recommendation = "" if config.exists() else "Elige tu IA en Configuración."
    checks.append(_check(
        "iris_hermes_config",
        "Configuración de la IA",
        config_status,
        "Tu elección de IA está guardada." if config.exists() else "Todavía no elegiste tu IA; es normal antes de terminar la configuración.",
        recommendation=config_recommendation,
        meta={"path": str(config), "exists": config.exists()},
    ))
    if config_recommendation:
        recommendations.append(config_recommendation)

    statuses = {str(item["status"]) for item in checks}
    if "error" in statuses:
        overall = "error"
    elif "warning" in statuses:
        overall = "warning"
    else:
        overall = "ready"

    label = {
        "ready": "Compatible con IRIS",
        "warning": "Compatible con límites",
        "error": "El motor de IA necesita atención",
    }[overall]
    headline = {
        "ready": "El motor de IA de este equipo es compatible con IRIS.",
        "warning": "IRIS puede seguir, pero algunas funciones avanzadas pueden fallar o pedir una actualización.",
        "error": "IRIS no puede trabajar bien hasta que se repare su motor de IA.",
    }[overall]
    if overall == "ready" and version_probe.get("timed_out"):
        label = "Compatibilidad sin confirmar"
        headline = "El motor de IA tardó en decir su versión. Pulsa «Actualizar» en un momento."
    return {
        "success": overall != "error",
        "overall_status": overall,
        "summary": {
            "label": label,
            "headline": headline,
            "minimum_version": IRIS_MIN_HERMES_VERSION_TEXT,
            "validated_version": IRIS_VALIDATED_HERMES_VERSION,
        },
        "platform": platform_info,
        "version": {
            "installed": format_version(version),
            "minimum": IRIS_MIN_HERMES_VERSION_TEXT,
            "validated": IRIS_VALIDATED_HERMES_VERSION,
        },
        "feature_contract": {
            "strategy": "runtime_probe",
            "endpoint": "/api/hermes/capabilities",
            "version_is_guardrail": True,
        },
        "checks": checks,
        "recommendations": recommendations,
    }


__all__ = [
    "IRIS_MIN_HERMES_VERSION",
    "IRIS_MIN_HERMES_VERSION_TEXT",
    "IRIS_VALIDATED_HERMES_SERIES",
    "IRIS_VALIDATED_HERMES_VERSION",
    "format_version",
    "hermes_compatibility",
    "parse_hermes_version",
    "platform_support",
]
