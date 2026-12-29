"""Plugins of the engine's reviewed catalog in Iris Store, and their switches in Permisos.

Owner decisions of 2026-12-09 (D2, D3):

- Only official and verified catalog entries (``core.hermes_plugin_catalog``), never community.
- Full access, like Store apps: installing needs «Instalar» in a Windows box from Core
  (``core.install_confirmation``); the download is the catalog's exact 40-character pin; the
  plugin is installed disabled. Enabling also asks in a Windows box (its code starts to run then,
  and a button drawn in Iris' page can be pressed by any app), disabling does not.
- Nothing downloads without that yes, and ``HERMES_DISABLE_LAZY_INSTALLS=1`` stays: plugins that
  need Python packages IRIS does not carry are refused (``core.engine_plugins_worker``).
- No Git needed (2026-12-14): after the yes, Core downloads GitHub's archive of the pinned commit,
  checks it and extracts only the plugin's folder (``core.engine_plugin_source``); the engine's
  installer receives that folder. Only where Git exists, and only when the archive could not be used
  for a reason Git handles itself (network, a repository over the size limit, a pin that is not a
  plain commit, a source outside GitHub), the engine clones with Git as before.

The engine's own plugin code does the work, in the engine's Python (``engine_plugins_worker``).
Core keeps a record per profile (``<engine home>/iris-engine-plugins.json``): what Iris Store
installed, at which pin, and whether Permisos allows it. While a plugin is not allowed, its
toolsets and MCP servers go to ``agent.disabled_toolsets`` (``ENGINE_PLUGINS_ALL`` in the blocks
``core.hermes_api_tools`` applies). Hooks and middleware cannot be blocked that way: only
``plugins.disabled`` stops them, and every warning says so.

Values of a plugin's environment variables go to the engine's ``.env`` (``wizard.hermes_config``)
and are never logged, returned or kept here.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# At module level: with ``from __future__ import annotations`` FastAPI resolves ``request: Request``
# from the module's globals, so a local import would turn it into a query parameter.
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from core.engine_plugin_source import PluginSources, SourceError, codeload_url, discard
from core.engine_plugin_summaries import SUMMARIES
from core.hermes_plugin_catalog import (
    CatalogEntry,
    read_index,
    read_reviewed_catalog,
    requires_hermes_ok,
)

logger = logging.getLogger("IRIS.engine_plugins")

RECORD_NAME = "iris-engine-plugins.json"
RECORD_SCHEMA = "iris.engine-plugins/v1"
ENGINE_PLUGINS_ALL = "plugin:*"  # core.hermes_api_tools_worker.ENGINE_PLUGINS_ALL
REVIEWED_TIERS = ("official", "verified")
WORKER = "engine_plugins_worker.py"
INSTALL_TIMEOUT_S = 600.0
OTHER_TIMEOUT_S = 180.0
MAX_ENV_VALUE = 4096
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_SHA = re.compile(r"[0-9a-f]{40}")
_TOOLSET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")
_ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_JOB = re.compile(r"[A-Za-z0-9_-]{8,64}")

TIER_LABELS = {"official": "Oficial", "verified": "Verificado"}
CATEGORY_LABELS = {
    "tools": "Herramientas", "web": "Web", "voice": "Voz", "general": "General", "models": "Modelos",
    "platform": "Mensajería", "desktop": "Escritorio", "memory": "Memoria", "media": "Multimedia",
    "productivity": "Productividad", "developer": "Programación", "security": "Seguridad",
}

# Why a reviewed entry is shown but not offered.
UNAVAILABLE = {
    "incompatible": "Necesita otra versión del motor de IA ({spec}). IRIS trae la {version}.",
    "terminal_auth": "Se configura iniciando sesión desde la terminal del motor de IA: no disponible desde IRIS todavía.",
    "platform": "Es un canal de mensajería que se configura en la terminal del motor de IA: no disponible desde IRIS todavía.",
    "models": "Es un proveedor de modelos: los proveedores se eligen en el asistente de IRIS. No disponible desde IRIS todavía.",
    "desktop": "Es para la app de escritorio del motor de IA, no para IRIS.",
    "bundled": "Ya viene incluido en IRIS.",
    "source": "Su código no está en GitHub: IRIS todavía no puede descargarlo.",
}

# A literal command of the engine's terminal that signs in or sets up (catalog descriptions).
_TERMINAL_AUTH = re.compile(r"\bhermes\s+(?:auth\s+add|gateway\s+setup|[\w-]+\s+login)\b", re.IGNORECASE)
_TERMINAL_SETUP = re.compile(r"\bhermes\s+[\w-]+\s+setup\b", re.IGNORECASE)
_OAUTH = re.compile(r"\b(?:OAuth|PKCE)\b", re.IGNORECASE)
# The engine's name in catalog descriptions, replaced before a card shows them (brand rule D8).
_ENGINE_NAME = re.compile(r"\b(?:(The|the|An|an|A|a) )?Hermes( Agent| Desktop)?('s|'(?=\s))?")
# After one of these, or in «Hermes-managed», the name needs no article: «one of your AI engine profiles».
_DETERMINER = re.compile(r"\b(?:your|our|my|his|her|its|their|this|that|these|those|each|every|any|some|no|another|"
                         r"which|other|same)\s+$", re.IGNORECASE)
# Lower-case forms: issue links, terminal commands in code spans, ``hermes-`` prefixes, a bare word.
_ENGINE_ISSUE = re.compile(r"[\w.-]+/hermes-agent#(\d+)", re.IGNORECASE)
_ENGINE_COMMAND = re.compile(r"`hermes\b[^`]*`", re.IGNORECASE)
_ENGINE_PREFIX = re.compile(r"\bhermes-(?=[a-z0-9])")
_ENGINE_WORD = re.compile(r"\bhermes\b", re.IGNORECASE)
_ENGINE_TITLE = re.compile(r"^(?:Hermes(?: Agent)?\s+|hermes-)")

# Spanish texts for the worker's phases and failure codes.
PHASES = {
    "queued": "Preparando…",
    "fetching": "Descargando el código desde GitHub…",
    "cached": "Usando el código que ya se descargó en esta sesión…",
    "verifying": "Comprobando que es la versión revisada y sacando solo la carpeta del plugin…",
    "catalog": "Comprobando la lista oficial de plugins retirados…",
    "downloading": "Descargando el código desde GitHub y comprobando la lista oficial de plugins retirados…",
    "checking": "Revisando el código y los paquetes de Python que pide…",
    "finishing": "Guardándolo desactivado…",
    "enabling": "Activándolo en el motor de IA…",
    "loading": "Cargando sus herramientas…",
    "disabling": "Desactivándolo…",
    "removing": "Quitándolo…",
}
ERRORS = {
    "git_missing": "No se pudo descargar el código del plugin. Vuelve a intentarlo más tarde. No se instaló nada.",
    "clone_failed": "No se pudo descargar el código del plugin. Revisa la conexión a internet y vuelve a intentarlo.",
    "download_failed": "No se pudo descargar el código del plugin desde GitHub. Revisa la conexión a internet y vuelve a intentarlo. No se instaló nada.",
    "too_big": "El repositorio de este plugin es demasiado grande para descargarlo entero. No se instaló nada.",
    "not_pinned_commit": "GitHub no entregó la versión exacta que revisó el catálogo. No se instaló nada.",
    "archive_invalid": "El archivo descargado no es el que se esperaba. No se instaló nada.",
    "unsafe_archive": "El archivo descargado trae enlaces o rutas no permitidas. IRIS no lo instaló.",
    "plugin_too_big": "El plugin tiene demasiados archivos o pesa demasiado. IRIS no lo instaló.",
    "missing_subdir": "La carpeta del plugin no está en el archivo descargado. No se instaló nada.",
    "source_unsupported": "El código de este plugin no está en GitHub: IRIS todavía no puede descargarlo.",
    "source_mismatch": "El código preparado no coincide con el catálogo. No se instaló nada.",
    "invalid_source": "El origen del plugin no es válido. No se instaló nada.",
    "source_moved": "El código descargado no coincide con la versión revisada del catálogo. No se instaló nada.",
    "removed_from_catalog": "Este plugin fue retirado del catálogo oficial. No se instaló.",
    "incompatible": "Este plugin no es compatible con esta versión del motor de IA.",
    "already_installed": "Ya hay un plugin con ese nombre en el motor de IA.",
    "manifest_invalid": "El plugin trae una descripción inválida. No se instaló.",
    "deps_failed": "El plugin pedía cambiar el entorno de Python del motor de IA. IRIS no lo hace: no se instaló nada.",
    "environment": "El plugin pedía cambiar el entorno de Python del motor de IA. IRIS no lo hace: no se instaló nada.",
    "needs_packages": "Este plugin necesita {count} paquete(s) de Python que IRIS no trae. IRIS todavía no los instala, así que no se instaló nada.",
    "scan_blocked": "La revisión de seguridad del motor de IA encontró algo no aprobado. No se instaló nada.",
    "pin_changed": "El catálogo cambió desde que abriste la Store. Vuelve a abrirla.",
    "not_in_catalog": "Ese plugin no está en el catálogo oficial y verificado.",
    "not_reviewed": "Ese plugin no está en el catálogo oficial y verificado.",
    "enabled_elsewhere": "Ese plugin ya está activado en la configuración del motor de IA. Desactívalo ahí antes de instalarlo desde IRIS.",
    "not_installed": "Ese plugin no está instalado.",
    "managed": "Un administrador controla la lista de plugins de este equipo.",
    "remove_failed": "No se pudo quitar el plugin. Cierra el motor de IA y vuelve a intentarlo.",
    "permission": "Windows no dejó escribir los archivos del plugin.",
    "filesystem_error": "Windows no dejó escribir los archivos del plugin.",
    "timeout": "La operación tardó demasiado y se canceló.",
    "unavailable": "El motor de IA no está disponible.",
    "invalid_request": "La petición no es válida.",
    "unknown": "No se pudo completar. Los detalles están en Diagnóstico.",
}
NOT_CONFIRMED = {
    "no": "No se hizo nada: elegiste «No» en la ventana de Windows.",
    "timeout": "No se hizo nada: nadie respondió a la ventana de Windows en 2 minutos.",
    "busy": "Ya hay otra ventana de Windows esperando tu respuesta.",
    "unavailable": "Este equipo no puede mostrar la ventana de Windows que lo confirma, así que no se hizo nada.",
}


def _sentence_start(text: str, at: int) -> bool:
    return at == 0 or text[:at].rstrip().endswith((".", ":", "!", "?", "|"))


def without_engine_name(text: str) -> str:
    """Catalog text with «the AI engine» where the engine's name was (English, like the catalog).

    Terminal commands of the engine (code spans such as ``hermes tools``) become «a terminal
    command»: IRIS offers no terminal for them, and the command would name the engine.
    """
    text = _ENGINE_ISSUE.sub(lambda match: f"#{match.group(1)}", text or "")
    text = _ENGINE_COMMAND.sub(
        lambda match: "A terminal command" if _sentence_start(match.string, match.start()) else "a terminal command",
        text)
    text = _ENGINE_PREFIX.sub("", text)

    def swap(match: re.Match[str]) -> str:
        article, kind, possessive = match.group(1), match.group(2), match.group(3)
        start = _sentence_start(text, match.start())
        if article and article.lower() in ("a", "an"):
            word = "An" if article[0].isupper() else "an"
        else:
            word = "The" if (article and article[0].isupper()) or (not article and start) else "the"
        bare = not article and (text.startswith("-", match.end()) or _DETERMINER.search(text, 0, match.start()))
        phrase = "AI engine" if bare else f"{word} AI engine"
        if kind == " Desktop":
            phrase = f"{phrase}'s desktop app"
        elif possessive:
            phrase = f"{phrase}'s"
        return phrase

    text = _ENGINE_NAME.sub(swap, text)
    return _ENGINE_WORD.sub(
        lambda match: "The AI engine" if _sentence_start(match.string, match.start()) else
        "AI engine" if _DETERMINER.search(match.string, 0, match.start()) else "the AI engine", text)


def title_without_engine(title: str, name: str) -> str:
    """A card's title without the engine's name: «Hermes Mobile» is «Mobile»."""
    text = without_engine_name(_ENGINE_TITLE.sub("", (title or "").strip())).strip()
    return text or _ENGINE_PREFIX.sub("", name) or name


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _plain(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    text = "".join(char for char in text if char.isprintable())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _names(value: Any, pattern: re.Pattern[str] = _TOOLSET, limit: int = 64) -> list[str]:
    if not isinstance(value, list):
        return []
    return sorted({item for item in value if isinstance(item, str) and pattern.fullmatch(item)})[:limit]


# ── Record (what Iris Store installed and what Permisos allows) ──


def record_path(home: Path) -> Path:
    return Path(home) / RECORD_NAME


def read_record(home: Path) -> dict[str, dict[str, Any]]:
    """``{catalog name: entry}``; anything unreadable or malformed counts as absent."""
    try:
        data = json.loads(record_path(home).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    plugins = data.get("plugins") if isinstance(data, dict) and data.get("schema") == RECORD_SCHEMA else None
    if not isinstance(plugins, dict):
        return {}
    rows: dict[str, dict[str, Any]] = {}
    for name, row in plugins.items():
        if not (isinstance(name, str) and _NAME.fullmatch(name) and isinstance(row, dict)):
            continue
        rows[name] = {
            "sha": row.get("sha") if isinstance(row.get("sha"), str) and _SHA.fullmatch(row["sha"]) else "",
            "version": _plain(row.get("version"), 64),
            "title": _plain(row.get("title"), 80),
            "key": _plain(row.get("key"), 128),
            "folder": _plain(row.get("folder"), 128),
            "allowed": row.get("allowed") is True,
            "toolsets": _names(row.get("toolsets")),
            "mcp_servers": _names(row.get("mcp_servers")),
            "hooks": _names(row.get("hooks"), _TOOLSET),
            "middleware": _names(row.get("middleware"), _TOOLSET),
            "installed_at": _plain(row.get("installed_at"), 40),
        }
    return rows


def _write_record(home: Path, rows: dict[str, dict[str, Any]]) -> None:
    path = record_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"schema": RECORD_SCHEMA, "plugins": rows}, ensure_ascii=False, sort_keys=True, indent=1)
    handle, temporary = tempfile.mkstemp(prefix=".iris-engine-plugins-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as output:
            output.write(payload + "\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def update_record(home: Path, change: Callable[[dict[str, dict[str, Any]]], None]) -> dict[str, dict[str, Any]]:
    """Read, change and write the record under the profile's ``.iris-config.lock``."""
    from core.file_lock import interprocess_file_lock

    with interprocess_file_lock(Path(home) / ".iris-config.lock"):
        rows = read_record(home)
        change(rows)
        _write_record(home, rows)
        return rows


def blocked_plugins(home: Path) -> list[str]:
    """Plugins Iris Store installed that Permisos does not allow (their toolsets get blocked)."""
    return sorted(name for name, row in read_record(home).items() if not row["allowed"])


# ── Store cards ──


def _engine_config(home: Path) -> dict[str, Any]:
    try:
        import yaml

        data = yaml.safe_load((Path(home) / "config.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    except Exception:  # an unreadable YAML must not break the Store listing
        return {}
    return data if isinstance(data, dict) else {}


def _enabled_in_config(config: dict[str, Any]) -> tuple[set[str], set[str]]:
    plugins = config.get("plugins") if isinstance(config.get("plugins"), dict) else {}

    def names(value: Any) -> set[str]:
        return {item for item in value if isinstance(item, str)} if isinstance(value, list) else set()

    return names(plugins.get("enabled")), names(plugins.get("disabled"))


def _env_names_present(home: Path) -> set[str]:
    """Names (never values) set in the engine's ``.env`` or in Core's environment."""
    present = {name for name, value in os.environ.items() if value}
    try:
        for line in (Path(home) / ".env").read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name = name.strip().removeprefix("export ").strip()
            if value.strip().strip("'\""):
                present.add(name)
    except OSError:
        pass
    return present


def git_available() -> bool:
    """Where the engine looks for git (``plugins_cmd._resolve_git_executable``), without running it.

    Only for the fallback: Iris Store installs without Git (``core.engine_plugin_source``).
    """
    if shutil.which("git"):
        return True
    if os.name != "nt":
        return False
    roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
             os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
    if os.environ.get("LOCALAPPDATA"):
        roots.append(os.path.join(os.environ["LOCALAPPDATA"], "Programs"))
    return any(Path(root, "Git", sub, "git.exe").is_file() for root in roots for sub in ("cmd", "bin"))


def unavailable_reason(entry: CatalogEntry, *, repo: Path, engine_version: str | None) -> tuple[str, str]:
    """``(code, Spanish text)`` when the entry is shown but not offered, else ``("", "")``."""
    if (Path(repo) / "plugins" / "model-providers" / entry.name).is_dir():
        return "bundled", UNAVAILABLE["bundled"]
    if requires_hermes_ok(entry.requires_hermes, engine_version) is False:
        return "incompatible", UNAVAILABLE["incompatible"].format(spec=entry.requires_hermes,
                                                                  version=engine_version or "?")
    if entry.category in ("models", "platform", "desktop"):
        return entry.category, UNAVAILABLE[entry.category]
    text = " ".join([entry.description, *entry.known_issues])
    if _TERMINAL_AUTH.search(text) or (not entry.requires_env and (
            _OAUTH.search(text) or _TERMINAL_SETUP.search(text))):
        return "terminal_auth", UNAVAILABLE["terminal_auth"]
    return "", ""


def plugin_card(entry: CatalogEntry, *, repo: Path, engine_version: str | None, record: dict[str, Any] | None,
                present: bool, enabled_in_config: bool, env_present: set[str], git: bool) -> dict[str, Any]:
    code, reason = unavailable_reason(entry, repo=repo, engine_version=engine_version)
    if not code and not git and codeload_url(entry.repo, entry.sha) is None:
        code, reason = "source", UNAVAILABLE["source"]  # only Git could fetch it, and there is none
    installed = bool(record) and present
    allowed = installed and bool(record and record["allowed"])
    return {
        "name": entry.name,
        "title": _plain(title_without_engine(entry.title, entry.name), 80),
        "summary": SUMMARIES.get(entry.name, ""),  # ours, in Spanish; "description" is the catalog's
        "description": _plain(without_engine_name(entry.description), 600),
        "tier": entry.tier, "tier_label": TIER_LABELS.get(entry.tier, entry.tier),
        "category": entry.category, "category_label": CATEGORY_LABELS.get(entry.category, entry.category.capitalize()),
        "version": entry.version, "sha": entry.sha, "short_sha": entry.sha[:8], "repo": entry.repo,
        "docs_url": entry.docs_url,
        "requires_engine": entry.requires_hermes,
        "compatible": requires_hermes_ok(entry.requires_hermes, engine_version) is not False,
        "provides": {
            "tools": list(entry.provides_tools), "hooks": list(entry.provides_hooks),
            "middleware": list(entry.provides_middleware), "env": list(entry.requires_env),
            "mcp": entry.mentions_mcp,
        },
        "known_issues": [_plain(without_engine_name(issue), 280) for issue in entry.known_issues[:4]],
        "available": not code, "reason_code": code, "reason": reason,
        "installed": installed, "allowed": allowed,
        "installed_version": record["version"] if installed and record else "",
        "update_pin": bool(installed and record and record["sha"] and record["sha"] != entry.sha),
        "outside": installed and not allowed and enabled_in_config,
        "env_missing": [name for name in entry.requires_env if name not in env_present],
    }


def catalog_cards(repo: Path, home: Path, engine_version: str | None) -> dict[str, Any]:
    read = read_reviewed_catalog(repo)
    source = "index" if read_index(repo) is read else ("files" if read.entries else "none")
    record = read_record(home)
    config = _engine_config(home)
    enabled, disabled = _enabled_in_config(config)
    env_present = _env_names_present(home)
    git = git_available()
    cards = []
    for entry in read.entries:
        if entry.tier not in REVIEWED_TIERS or not entry.windows_ok:
            continue
        row = record.get(entry.name)
        folder = row["folder"] if row else ""
        present = bool(folder) and (Path(home) / "plugins" / folder).is_dir()
        keys = {entry.name, folder, row["key"] if row else ""} - {""}
        cards.append(plugin_card(entry, repo=repo, engine_version=engine_version, record=row, present=present,
                                 enabled_in_config=bool(keys & enabled) and not keys & disabled,
                                 env_present=env_present, git=git))
    cards.sort(key=lambda card: (not card["installed"], not card["available"], card["title"].lower()))
    return {"engine_version": engine_version or "", "source": source, "git": git, "plugins": cards}


def with_installer(rows: list[dict[str, Any]], cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The plugins «Habilidades de IA» shows, each with what its button needs (``installer``): the pin
    Iris Store would install, or why this PC cannot. Rows that are no plugin of the catalog stay as they are."""
    by_name = {card["name"]: card for card in cards}
    return [{**row, "installed": card["installed"] or row["installed"], "installer": {
        "sha": card["sha"], "available": card["available"], "reason": card["reason"], "allowed": card["allowed"],
        "managed": card["installed"]}}
        if row.get("kind") == "plugin" and (card := by_name.get(row["name"])) else row for row in rows]


# ── Jobs ──


Runner = Callable[..., dict]  # (op, name, sha, on_phase, *, source=None) -> the worker's answer


def run_worker(op: str, name: str, sha: str, on_phase: Callable[[str], None], *, source: Path | None = None) -> dict:
    """Run ``engine_plugins_worker.py`` in the engine's Python; its JSON answer, or a failure code.

    *source*: the staging folder ``core.engine_plugin_source`` prepared (install without Git).
    """
    from core.hermes_runtime import (
        NO_WINDOW,
        get_hermes_repo,
        hermes_python_prefix,
        hermes_subprocess_env,
        hermes_timeout,
    )

    prefix = hermes_python_prefix()
    if not prefix:
        return {"ok": False, "code": "unavailable"}
    repo = get_hermes_repo().resolve()
    args = [*prefix, "-B", str(Path(__file__).with_name(WORKER)), "--hermes-root", str(repo), op, "--name", name]
    if sha:
        args += ["--sha", sha]
    if source is not None:
        args += ["--source", str(Path(source).resolve())]
    process = subprocess.Popen(args, cwd=str(repo), env=hermes_subprocess_env(), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                               errors="replace", creationflags=NO_WINDOW)
    expired = threading.Event()
    timer = threading.Timer(hermes_timeout(INSTALL_TIMEOUT_S if op == "install" else OTHER_TIMEOUT_S),
                            lambda: (expired.set(), process.kill()))
    timer.start()
    answer: dict = {}
    try:
        assert process.stdout is not None
        for line in process.stdout:  # other lines (the engine's console, git) are dropped, never logged
            line = line.strip()
            if line.startswith("IRIS_PLUGIN_PHASE="):
                on_phase(line.removeprefix("IRIS_PLUGIN_PHASE="))
            elif line.startswith("IRIS_PLUGIN_RESULT="):
                try:
                    parsed = json.loads(line.removeprefix("IRIS_PLUGIN_RESULT="))
                except ValueError:
                    parsed = {}
                answer = parsed if isinstance(parsed, dict) else {}
        process.wait()
    finally:
        timer.cancel()
    if expired.is_set():
        return {"ok": False, "code": "timeout"}
    return answer or {"ok": False, "code": "unknown"}


def error_text(answer: dict) -> str:
    code = answer.get("code") if isinstance(answer.get("code"), str) else "unknown"
    count = answer.get("count") if isinstance(answer.get("count"), int) else 0
    return ERRORS.get(code, ERRORS["unknown"]).format(count=max(count, 1))


def size_text(size: int) -> str:
    """«850 KB», «12,2 MB» (Spanish decimal comma)."""
    if size < 1024 * 1024:
        return f"{max(size, 0) // 1024} KB"
    return f"{size / (1024 * 1024):.1f} MB".replace(".", ",")


class EnginePlugins:
    """One operation at a time; the Store and Permisos poll its job."""

    def __init__(self, home: Callable[[], Path], repo: Callable[[], Path], engine_version: Callable[[], str | None],
                 *, runner: Runner = run_worker, confirmation=None, on_change: Callable[[], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, sources: PluginSources | None = None,
                 git: Callable[[], bool] | None = None) -> None:
        if confirmation is None:
            from core.install_confirmation import InstallConfirmation

            confirmation = InstallConfirmation()
        self.home, self.repo, self.engine_version = home, repo, engine_version
        self.runner, self.confirmation, self.on_change, self.clock = runner, confirmation, on_change, clock
        self.sources = sources if sources is not None else PluginSources()  # archives kept while Core runs
        self.git = git or (lambda: git_available())
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._running: str | None = None

    # listing

    def listing(self) -> dict[str, Any]:
        data = catalog_cards(self.repo(), self.home(), self.engine_version())
        data["job"] = self.current_job()
        return data

    def card(self, name: str) -> dict[str, Any] | None:
        if not _NAME.fullmatch(name or ""):
            return None
        return next((card for card in catalog_cards(self.repo(), self.home(), self.engine_version())["plugins"]
                     if card["name"] == name), None)

    def entry(self, name: str) -> CatalogEntry | None:
        return next((entry for entry in read_reviewed_catalog(self.repo()).entries
                     if entry.name == name and entry.tier in REVIEWED_TIERS), None)

    # jobs

    def current_job(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._jobs[self._running]) if self._running else None

    def job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def busy(self) -> bool:
        with self._lock:
            return self._running is not None

    def start(self, op: str, name: str, sha: str = "", *, title: str = "") -> dict[str, Any] | None:
        """A new job, or None while another one runs."""
        with self._lock:
            if self._running is not None:
                return None
            job_id = secrets.token_urlsafe(12)
            self._jobs = {key: value for key, value in self._jobs.items() if value["state"] == "running"
                          or self.clock() - value["finished"] < 600}
            self._jobs[job_id] = {"id": job_id, "op": op, "name": name, "title": title or name, "state": "running",
                                  "phase": "queued", "phase_text": PHASES["queued"], "phase_title": PHASES["queued"],
                                  "detail": "", "progress": None, "message": "", "finished": 0.0}
            self._running = job_id
        threading.Thread(target=self._run, args=(job_id, op, name, sha), name="iris-engine-plugin-job",
                         daemon=True).start()
        return self.job(job_id)

    def _phase(self, job_id: str, code: str) -> None:
        if code in PHASES:
            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id].update(phase=code, phase_text=PHASES[code], phase_title=PHASES[code],
                                              detail="", progress=None)

    def _progress(self, job_id: str, done: int, total: int) -> None:
        """Bytes of the download so far (``total`` is 0 when GitHub does not say the size).

        ``phase_text`` keeps the sizes for one-line status texts; the Store's bar shows
        ``phase_title`` with ``detail`` under it, as «Actualizaciones del sistema» does.
        """
        sizes = f"{size_text(done)} de {size_text(total)}" if total > 0 else f"{size_text(done)} descargados"
        text = f"{PHASES['fetching']} {size_text(done)}" + (f" de {size_text(total)}" if total > 0 else "")
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(phase="fetching", phase_text=text, phase_title=PHASES["fetching"],
                                          detail=sizes if done > 0 else "",
                                          progress={"done": max(done, 0), "total": max(total, 0)})

    def _install(self, job_id: str, name: str, sha: str) -> dict:
        """Without Git: GitHub's archive of the pin, checked, then only the plugin's folder to the engine.

        The engine's Git clone runs only where Git exists and the archive failed for a reason Git
        handles itself (``SourceError.fallback``); a refused archive content never falls back.
        """
        entry = self.entry(name)
        if entry is None:
            return {"ok": False, "code": "not_in_catalog"}
        if entry.sha != sha:
            return {"ok": False, "code": "pin_changed"}

        def on_phase(code: str) -> None:
            self._phase(job_id, code)

        self._progress(job_id, 0, 0)
        try:
            staging = self.sources.prepare(entry.repo, entry.sha, entry.subdir,
                                           progress=lambda done, total: self._progress(job_id, done, total),
                                           on_cached=lambda: on_phase("cached"),
                                           on_verify=lambda: on_phase("verifying"))
        except SourceError as exc:
            if exc.fallback and self.git():
                logger.info("Engine plugin %s: archive not used (%s); the engine clones the pin with Git",
                            name, exc.code)
                return self.runner("install", name, sha, on_phase)
            return {"ok": False, "code": exc.code}
        try:
            return self.runner("install", name, sha, on_phase, source=staging)
        finally:
            discard(staging)

    def _finish(self, job_id: str, ok: bool, message: str) -> None:
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(state="done" if ok else "failed", message=message, finished=self.clock())
            if self._running == job_id:
                self._running = None
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                logger.warning("Engine plugin change hook failed", exc_info=True)

    def _run(self, job_id: str, op: str, name: str, sha: str) -> None:
        home = self.home()
        try:
            if op == "disable":  # blocked first: if the config write fails, its tools stay blocked
                update_record(home, lambda rows: rows[name].update(allowed=False) if name in rows else None)
            if op == "install":
                answer = self._install(job_id, name, sha)
            else:
                answer = self.runner(op, name, sha, lambda code: self._phase(job_id, code))
            ok = answer.get("ok") is True
            if ok:
                self._remember(home, op, name, answer)
            elif op == "remove" and answer.get("code") == "not_installed":
                update_record(home, lambda rows: rows.pop(name, None))
            self._finish(job_id, ok, self._done_text(op, name) if ok else error_text(answer))
        except Exception:
            logger.warning("Engine plugin operation failed: %s %s", op, name, exc_info=True)
            self._finish(job_id, False, ERRORS["unknown"])

    def _remember(self, home: Path, op: str, name: str, answer: dict) -> None:
        entry = self.entry(name)

        def change(rows: dict[str, dict[str, Any]]) -> None:
            if op == "remove":
                rows.pop(name, None)
                return
            row = rows.get(name) or {"installed_at": _now(), "allowed": False}
            row.update({
                "key": _plain(answer.get("key"), 128) or row.get("key") or name,
                "folder": _plain(answer.get("folder"), 128) or row.get("folder") or name,
                "version": _plain(answer.get("version"), 64) or row.get("version", ""),
                "toolsets": sorted(set(row.get("toolsets") or ()) | set(_names(answer.get("toolsets")))),
                "mcp_servers": sorted(set(row.get("mcp_servers") or ()) | set(_names(answer.get("mcp_servers")))),
            })
            if entry is not None:
                row.update(title=_plain(title_without_engine(entry.title, name), 80),
                           hooks=list(entry.provides_hooks), middleware=list(entry.provides_middleware))
            if op == "install":
                row.update(sha=entry.sha if entry is not None else "", allowed=False, installed_at=_now())
            elif op == "enable":
                row["allowed"] = True
            elif op == "disable":
                row["allowed"] = False
            rows[name] = row

        update_record(home, change)

    @staticmethod
    def _done_text(op: str, name: str) -> str:
        return {
            "install": "Instalado y desactivado. Actívalo en Permisos › Plugins del motor de IA cuando quieras usarlo.",
            "enable": "Activado. Sus herramientas están disponibles en la próxima conversación.",
            "disable": "Desactivado. Sus herramientas quedan bloqueadas.",
            "remove": "Quitado del motor de IA.",
        }[op]


# ── Windows boxes ──


def install_request(entry: CatalogEntry):
    from core.install_confirmation import PluginRequest

    return PluginRequest(title=title_without_engine(entry.title, entry.name), version=entry.version,
                         action="install", tier=entry.tier, origin=entry.repo, tools=len(entry.provides_tools),
                         hooks=len(entry.provides_hooks), middleware=len(entry.provides_middleware))


def enable_request(entry: CatalogEntry | None, record: dict[str, Any]):
    from core.install_confirmation import PluginRequest

    return PluginRequest(title=record.get("title") or (entry.title if entry else "") or "plugin",
                         version=record.get("version") or (entry.version if entry else ""), action="enable",
                         tier=entry.tier if entry else "", origin=entry.repo if entry else "", tools=len(record.get("toolsets") or ()),
                         hooks=len(record.get("hooks") or ()), middleware=len(record.get("middleware") or ()))


# ── Routes ──


def create_engine_plugins_router(service: EnginePlugins):
    from core.calendar_api import _PrivateRoute
    from core.request_security import is_loopback_host, is_trusted_local_origin

    def local(request: Request):
        if not request.client or not is_loopback_host(request.client.host):
            raise HTTPException(403, "Los plugins solo se gestionan desde este equipo.")
        origin = request.headers.get("origin")
        if request.method != "GET" and (not origin or not is_trusted_local_origin(
                origin, request.url.hostname, request_scheme=request.url.scheme, request_port=request.url.port)):
            raise HTTPException(403, "Abre IRIS en la ventana local de este equipo.")

    router = APIRouter(prefix="/api/engine-plugins", dependencies=[Depends(local)], route_class=_PrivateRoute)

    def refuse(code: str, message: str, status: int = 422):
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    async def body_of(request: Request) -> dict:
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            return {}
        return body if isinstance(body, dict) else {}

    def busy():
        return refuse("busy", "Ya hay una operación de plugins en marcha. Espera a que termine.", 409)

    @router.get("")
    async def listing():
        try:
            return service.listing()
        except Exception:
            logger.warning("Engine plugin listing failed", exc_info=True)
            return refuse("unavailable", "No se pudo leer el catálogo de plugins del motor de IA.", 503)

    @router.get("/jobs/{job_id}")
    async def job(job_id: str):
        found = service.job(job_id) if _JOB.fullmatch(job_id or "") else None
        return {"job": found} if found else refuse("not_found", "Esa operación ya no existe.", 404)

    @router.post("/install")
    async def install(request: Request):
        body = await body_of(request)
        name, sha = body.get("name"), body.get("sha")
        if not (isinstance(name, str) and _NAME.fullmatch(name) and isinstance(sha, str) and _SHA.fullmatch(sha)):
            return refuse("invalid_request", ERRORS["invalid_request"])
        card = service.card(name)
        entry = service.entry(name)
        if card is None or entry is None:
            return refuse("not_in_catalog", ERRORS["not_in_catalog"], 404)
        if entry.sha != sha:
            return refuse("pin_changed", ERRORS["pin_changed"], 409)
        if not card["available"]:
            return refuse(card["reason_code"], card["reason"], 409)
        if card["installed"]:
            return refuse("already_installed", ERRORS["already_installed"], 409)
        if service.busy():
            return busy()
        answer = await service.confirmation.ask(install_request(entry))
        if answer != "yes":
            return refuse("not_confirmed", NOT_CONFIRMED.get(answer, NOT_CONFIRMED["unavailable"]), 409)
        started = service.start("install", name, entry.sha, title=card["title"])
        return {"job": started} if started else busy()

    @router.post("/{name}/enable")
    async def enable(name: str):
        if not _NAME.fullmatch(name or ""):
            return refuse("invalid_request", ERRORS["invalid_request"])
        record = read_record(service.home()).get(name)
        card = service.card(name)
        if record is None or card is None or not card["installed"]:
            return refuse("not_installed", ERRORS["not_installed"], 404)
        if not card["available"]:
            return refuse(card["reason_code"], card["reason"], 409)
        if card["allowed"]:
            return {"job": None, "message": "Ya está activado."}
        if service.busy():
            return busy()
        answer = await service.confirmation.ask(enable_request(service.entry(name), record))
        if answer != "yes":
            return refuse("not_confirmed", NOT_CONFIRMED.get(answer, NOT_CONFIRMED["unavailable"]), 409)
        started = service.start("enable", name, title=card["title"])
        return {"job": started} if started else busy()

    @router.post("/{name}/disable")
    async def disable(name: str):
        if not _NAME.fullmatch(name or "") or name not in read_record(service.home()):
            return refuse("not_installed", ERRORS["not_installed"], 404)
        started = service.start("disable", name)
        return {"job": started} if started else busy()

    @router.delete("/{name}")
    async def remove(name: str):
        if not _NAME.fullmatch(name or "") or name not in read_record(service.home()):
            return refuse("not_installed", ERRORS["not_installed"], 404)
        started = service.start("remove", name)
        return {"job": started} if started else busy()

    @router.post("/{name}/env")
    async def environment(name: str, request: Request):
        card = service.card(name) if _NAME.fullmatch(name or "") else None
        if card is None or not card["installed"]:
            return refuse("not_installed", ERRORS["not_installed"], 404)
        values = (await body_of(request)).get("values")
        if not isinstance(values, dict) or not values:
            return refuse("invalid_request", ERRORS["invalid_request"])
        allowed = set(card["provides"]["env"])
        if any(not isinstance(key, str) or key not in allowed for key in values):
            return refuse("invalid_request", "Ese plugin no usa esa variable.")
        from wizard.hermes_config import PluginEnvError, write_plugin_env_values

        try:
            saved = write_plugin_env_values({key: value for key, value in values.items()}, allowed)
        except PluginEnvError as exc:
            return refuse("invalid_value", str(exc))
        except OSError:
            return refuse("unavailable", "No se pudo guardar en la configuración del motor de IA.", 503)
        if service.on_change is not None:
            try:
                service.on_change()
            except Exception:
                logger.warning("Engine plugin change hook failed", exc_info=True)
        fresh = service.card(name) or card
        return {"saved": saved, "env_missing": fresh["env_missing"]}

    return router
