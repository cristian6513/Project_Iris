"""Read-only view of the engine's plugin catalog (``plugin-catalog/*.yaml``) for IRIS screens.

Hermes 1.0.0 removed ``optional-mcps/``: MCP servers that used to come from that folder are now
plugins of the reviewed catalog (Agent Plugins v1 packages with an ``mcp.json``, or native
plugins). The catalog ships inside the engine checkout as one YAML file per entry; Hermes 0.23.3
already carries it.

This module only reads those files. It never runs ``hermes plugins``, never clones, never fetches
the live catalog and never installs: a plugin is code from a third party, and IRIS downloads
nothing without the person agreeing (and the Windows box for the Store). Texts come from the
catalog as data and are bounded here; the screen escapes them.

What a catalog entry does NOT say: whether the package really carries an MCP server. There is no
``mcp`` field. ``mentions_mcp`` is a text heuristic (the word «MCP» in name, title or description);
knowing for sure needs the repository at its pinned commit, which is a download.

Reading ~3000 YAML files costs seconds on a cold disk. The build writes a JSON index of the
reviewed entries (official and verified, the only ones IRIS shows) next to the catalog
(``write_index``, run by ``scripts/prepare_private_runtime.py``); ``read_reviewed_catalog`` uses
it when it belongs to the engine checkout in use and falls back to the YAML files otherwise.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from core.engine_plugin_summaries import SUMMARIES

CATALOG_DIR = "plugin-catalog"
REMOVED_FILE = "removed.yaml"
TIERS = ("official", "verified", "community")
CATEGORIES = ("desktop", "memory", "platform", "web", "tools", "voice", "automation", "models", "general")
MAX_FILE_BYTES = 64 * 1024
MAX_ENTRIES = 10_000
# The build-time index (``write_index``): only the tiers IRIS shows (owner decision D2, 2026-12-09).
INDEX_NAME = "iris-plugin-catalog.json"
INDEX_SCHEMA = "iris.engine-plugin-index/v1"
INDEX_TIERS = ("official", "verified")
MAX_INDEX_BYTES = 4 * 1024 * 1024

_NAME = re.compile(r"[a-z0-9_-]{1,64}")
_SHA = re.compile(r"[0-9a-f]{40}")
_ENV = re.compile(r"[A-Z][A-Z0-9_]{0,127}")
_TOOL = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_MCP_WORD = re.compile(r"\bmcp\b", re.IGNORECASE)
_SPEC = re.compile(r"\s*(>=|<=|==|!=|>|<)\s*(\d+(?:\.\d+){0,2})\s*")
_VERSION = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028-\u2029\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")


def _text(value: Any, limit: int) -> str:
    return " ".join(_CONTROL.sub(" ", str(value or "")).split())[:limit]


def _strings(value: Any, pattern: re.Pattern[str], limit: int = 64) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(v) for v in value[:limit] if isinstance(v, str) and pattern.fullmatch(v))


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    title: str
    description: str
    tier: str
    category: str
    maintainer: str
    repo: str
    sha: str
    subdir: str = ""
    version: str = ""
    requires_hermes: str = ""
    platforms: tuple[str, ...] = ()
    docs_url: str = ""
    known_issues: tuple[str, ...] = ()
    provides_tools: tuple[str, ...] = ()
    provides_hooks: tuple[str, ...] = ()
    provides_middleware: tuple[str, ...] = ()
    requires_env: tuple[str, ...] = ()
    mentions_mcp: bool = False

    @property
    def windows_ok(self) -> bool:
        return not self.platforms or "windows" in self.platforms


@dataclass
class CatalogRead:
    source_dir: str
    entries: list[CatalogEntry] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    removed: frozenset[str] = frozenset()


def _yaml_load(text: str) -> Any:
    import yaml  # type: ignore  # PyYAML ships with Core and with the engine

    # The C loader, when PyYAML has it, reads the ~3000 files several times faster; both are safe loaders.
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))  # noqa: S506


# The engine checkout is pinned and replaced as a whole on update, so the folder's stamp is enough.
# Permisos and the MCP screen both read the catalog; without this each read costs seconds.
_CACHE: dict[str, tuple[tuple[int, int, int], "CatalogRead"]] = {}
_CACHE_LOCK = threading.Lock()


def _stamp(folder: Path) -> tuple[int, int, int]:
    removed = folder / REMOVED_FILE
    removed_ns = removed.stat().st_mtime_ns if removed.is_file() else 0
    return folder.stat().st_mtime_ns, removed_ns, sum(1 for _ in folder.glob("*.yaml"))


def parse_entry(raw: Any, stem: str) -> tuple[CatalogEntry | None, str]:
    """One catalog file as an entry, or ``(None, reason)``. Same hard rules as the engine's loader."""
    if not isinstance(raw, dict):
        return None, "no es un mapa YAML"
    name = raw.get("name")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        return None, "nombre no válido"
    if name != stem:
        return None, "el nombre no coincide con el archivo"
    repo = raw.get("repo")
    if not isinstance(repo, str) or not repo.startswith("https://") or len(repo) > 300:
        return None, "repo debe ser https://"
    sha = raw.get("sha")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha.lower()):
        return None, "sha debe ser un commit completo de 40 caracteres"
    tier = str(raw.get("tier") or "community").strip().lower()
    if tier not in TIERS:
        tier = "community"
    category = str(raw.get("category") or "desktop").strip().lower()
    if category not in CATEGORIES:
        category = "general"
    caps = raw.get("capabilities") if isinstance(raw.get("capabilities"), dict) else {}
    title = _text(raw.get("title"), 80) or name
    description = _text(raw.get("description"), 600)
    platforms = tuple(p.lower() for p in _strings(raw.get("platforms"), re.compile(r"[A-Za-z]{2,16}"), 8))
    entry = CatalogEntry(
        name=name,
        title=title,
        description=description,
        tier=tier,
        category=category,
        maintainer=_text(raw.get("maintainer"), 80),
        repo=repo,
        sha=sha.lower(),
        subdir=_text(raw.get("subdir"), 200),
        version=_text(raw.get("version"), 32),
        requires_hermes=_text(raw.get("requires_hermes"), 64),
        platforms=platforms,
        docs_url=_text(raw.get("docs_url"), 300) if str(raw.get("docs_url") or "").startswith("https://") else "",
        known_issues=tuple(_text(v, 240) for v in (raw.get("known_issues") or [])[:8] if isinstance(v, str)),
        provides_tools=_strings(caps.get("provides_tools"), _TOOL, 128),
        provides_hooks=_strings(caps.get("provides_hooks"), _TOOL, 64),
        provides_middleware=_strings(caps.get("provides_middleware"), _TOOL, 64),
        requires_env=_strings(caps.get("requires_env"), _ENV, 32),
        mentions_mcp=bool(_MCP_WORD.search(f"{name} {title} {description}")),
    )
    return entry, ""


def _removed_names(path: Path) -> frozenset[str]:
    try:
        raw = _yaml_load(path.read_text(encoding="utf-8-sig"))
    except Exception:  # an unreadable blocklist hides nothing: entries are still bounded and listed
        return frozenset()
    rows = raw.get("removed") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return frozenset()
    return frozenset(str(r["name"]) for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str))


def read_catalog(repo: Path) -> CatalogRead:
    """Every valid entry of ``<engine checkout>/plugin-catalog``, sorted by name. Never raises for bad files.

    The result is cached per folder until the folder changes; callers must not modify it.
    """
    folder = Path(repo) / CATALOG_DIR
    if not folder.is_dir():
        return CatalogRead(source_dir=str(folder))
    try:
        stamp = _stamp(folder)
    except OSError:
        return CatalogRead(source_dir=str(folder))
    key = str(folder.resolve())
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        result = _read_folder(folder)
        _CACHE[key] = (stamp, result)
        return result


def _read_folder(folder: Path) -> CatalogRead:
    result = CatalogRead(source_dir=str(folder))
    result.removed = _removed_names(folder / REMOVED_FILE)
    files = sorted(p for p in folder.glob("*.yaml") if p.name != REMOVED_FILE)
    for path in files[:MAX_ENTRIES]:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("archivo demasiado grande")
            raw = _yaml_load(path.read_text(encoding="utf-8-sig"))
        except Exception as exc:  # a broken file must not hide the rest of the catalog
            result.skipped.append({"file": path.name, "reason": _text(type(exc).__name__, 60)})
            continue
        entry, reason = parse_entry(raw, path.stem)
        if entry is None:
            result.skipped.append({"file": path.name, "reason": reason})
        elif entry.name in result.removed:
            result.skipped.append({"file": path.name, "reason": "retirado del catálogo"})
        else:
            result.entries.append(entry)
    return result


def entry_document(entry: CatalogEntry) -> dict[str, Any]:
    """``entry`` in the catalog's own YAML shape: ``parse_entry`` reads it back to the same entry."""
    document: dict[str, Any] = {
        "name": entry.name, "title": entry.title, "description": entry.description, "tier": entry.tier,
        "category": entry.category, "maintainer": entry.maintainer, "repo": entry.repo, "sha": entry.sha,
        "capabilities": {
            "provides_tools": list(entry.provides_tools), "provides_hooks": list(entry.provides_hooks),
            "provides_middleware": list(entry.provides_middleware), "requires_env": list(entry.requires_env),
        },
    }
    optional = {"subdir": entry.subdir, "version": entry.version, "requires_hermes": entry.requires_hermes,
                "docs_url": entry.docs_url, "platforms": list(entry.platforms),
                "known_issues": list(entry.known_issues)}
    document.update({key: value for key, value in optional.items() if value})
    return document


def _pin_revision(repo: Path) -> str:
    """The engine commit IRIS extracted (``runtime-pin.json``), or "" in a source checkout."""
    try:
        pin = json.loads((Path(repo) / "runtime-pin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    revision = pin.get("revision") if isinstance(pin, dict) else None
    return revision if isinstance(revision, str) and _SHA.fullmatch(revision) else ""


def build_index(repo: Path) -> dict[str, Any]:
    """The reviewed entries of ``<repo>/plugin-catalog`` as one JSON document (read fresh, never cached)."""
    folder = Path(repo) / CATALOG_DIR
    if not folder.is_dir():
        raise FileNotFoundError(f"No plugin catalog in {folder}")
    read = _read_folder(folder)
    return {
        "schema": INDEX_SCHEMA,
        "revision": _pin_revision(repo),
        "tiers": list(INDEX_TIERS),
        "catalog_files": sum(1 for path in folder.glob("*.yaml") if path.name != REMOVED_FILE),
        "skipped": len(read.skipped),
        "removed": sorted(read.removed),
        "entries": [entry_document(entry) for entry in read.entries if entry.tier in INDEX_TIERS],
    }


def write_index(repo: Path) -> Path:
    """Write ``<repo>/iris-plugin-catalog.json`` atomically (build time); returns its path."""
    target = Path(repo) / INDEX_NAME
    payload = json.dumps(build_index(repo), ensure_ascii=True, sort_keys=True, indent=1) + "\n"
    if len(payload) > MAX_INDEX_BYTES:
        raise ValueError("The plugin catalog index is too large")
    handle, temporary = tempfile.mkstemp(prefix=".iris-plugin-catalog-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as output:
            output.write(payload)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return target


_INDEX_CACHE: dict[str, tuple[tuple[int, int, str], CatalogRead]] = {}


def read_index(repo: Path) -> CatalogRead | None:
    """The build-time index as a ``CatalogRead``, or None when it is missing, unreadable or stale.

    Stale means written for another engine commit than ``runtime-pin.json`` names. Each entry goes
    through ``parse_entry`` again, so the index never widens what the YAML files would allow.
    """
    path = Path(repo) / INDEX_NAME
    try:
        info = path.stat()
        if not path.is_file() or info.st_size > MAX_INDEX_BYTES:
            return None
        revision = _pin_revision(repo)
        stamp = (info.st_mtime_ns, info.st_size, revision)
        key = str(path.resolve())
        with _CACHE_LOCK:
            cached = _INDEX_CACHE.get(key)
            if cached and cached[0] == stamp:
                return cached[1]
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict) or document.get("schema") != INDEX_SCHEMA:
        return None
    if document.get("revision") != revision or list(document.get("tiers") or []) != list(INDEX_TIERS):
        return None
    rows = document.get("entries")
    if not isinstance(rows, list):
        return None
    removed = frozenset(str(name) for name in document.get("removed") or [] if isinstance(name, str))
    result = CatalogRead(source_dir=str(path), removed=removed)
    for row in rows[:MAX_ENTRIES]:
        stem = row.get("name") if isinstance(row, dict) else None
        entry, reason = parse_entry(row, stem if isinstance(stem, str) else "")
        if entry is None or entry.tier not in INDEX_TIERS or entry.name in removed:
            result.skipped.append({"file": str(stem or "?")[:64], "reason": reason or "no válido en el índice"})
            continue
        result.entries.append(entry)
    with _CACHE_LOCK:
        _INDEX_CACHE[key] = (stamp, result)
    return result


def read_reviewed_catalog(repo: Path) -> CatalogRead:
    """Official and verified entries: the build-time index when it fits the engine, else the YAML files."""
    indexed = read_index(repo)
    if indexed is not None:
        return indexed
    full = read_catalog(repo)
    return CatalogRead(source_dir=full.source_dir, skipped=full.skipped, removed=full.removed,
                       entries=[entry for entry in full.entries if entry.tier in INDEX_TIERS])


def _version_tuple(text: str) -> tuple[int, int, int] | None:
    match = _VERSION.search(str(text or ""))
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())  # type: ignore[return-value]


def requires_hermes_ok(spec: str, engine_version: str | None) -> bool | None:
    """Whether ``engine_version`` meets ``spec`` (``">=0.22.3,<0.24"``). None when unknown or unreadable."""
    if not spec:
        return True
    version = _version_tuple(engine_version or "")
    if version is None:
        return None
    for part in spec.split(","):
        match = _SPEC.fullmatch(part)
        if not match:
            return None
        op, bound_text = match.groups()
        bound = _version_tuple(bound_text)
        assert bound is not None
        ok = {
            ">=": version >= bound, ">": version > bound, "<=": version <= bound,
            "<": version < bound, "==": version == bound, "!=": version != bound,
        }[op]
        if not ok:
            return False
    return True


def installed_plugins(hermes_home: Path, config: Mapping[str, Any]) -> dict[str, bool]:
    """``{catalog name or plugin folder: enabled}`` for plugins already in the profile. Reads two files only."""
    plugins_dir = Path(hermes_home) / "plugins"
    rows: dict[str, Any] = {}
    try:
        raw = json.loads((plugins_dir / ".install-metadata.json").read_text(encoding="utf-8-sig"))
        rows = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        rows = {}
    plugins_cfg = config.get("plugins") if isinstance(config.get("plugins"), dict) else {}
    enabled_cfg = set(str(n) for n in (plugins_cfg.get("enabled") or []) if isinstance(n, str))
    disabled_cfg = set(str(n) for n in (plugins_cfg.get("disabled") or []) if isinstance(n, str))
    found: dict[str, bool] = {}
    folders: Iterable[Path] = plugins_dir.iterdir() if plugins_dir.is_dir() else ()
    for folder in folders:
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        enabled = folder.name in enabled_cfg and folder.name not in disabled_cfg
        found[folder.name] = enabled
        row = rows.get(folder.name)
        block = row.get("catalog") if isinstance(row, dict) else None
        catalog_name = block.get("name") if isinstance(block, dict) else (row or {}).get("catalog_name") if isinstance(row, dict) else None
        if isinstance(catalog_name, str) and _NAME.fullmatch(catalog_name):
            found[catalog_name] = enabled
    return found


def mcp_screen_entries(
    read: CatalogRead,
    *,
    engine_version: str | None,
    installed: Mapping[str, bool] | None = None,
    tiers: Iterable[str] = ("official", "verified"),
) -> list[dict[str, Any]]:
    """Catalog plugins that mention MCP, in the shape the MCP screen already draws.

    Only the given tiers (reviewed by Nous as official or verified by default), only plugins that
    run on Windows. ``install_supported`` is always False: installing is a later, consented step.
    """
    wanted = {t for t in tiers if t in TIERS}
    installed = installed or {}
    rows: list[dict[str, Any]] = []
    for entry in read.entries:
        if not entry.mentions_mcp or entry.tier not in wanted or not entry.windows_ok:
            continue
        compatible = requires_hermes_ok(entry.requires_hermes, engine_version)
        is_installed = entry.name in installed
        rows.append({
            "name": entry.name,
            "title": entry.title,
            "summary": SUMMARIES.get(entry.name, ""),  # ours, in Spanish; "description" is the catalog's
            "description": entry.description,
            "source": "Catálogo de plugins",
            "kind": "plugin",
            "tier": entry.tier,
            "category": entry.category,
            "version": entry.version,
            "pin": entry.sha[:12],
            "transport": "plugin",
            "auth": "variables" if entry.requires_env else "none",
            "requires_env": list(entry.requires_env),
            "installed": is_installed,
            "enabled": bool(installed.get(entry.name)) if is_installed else False,
            "default_tools": list(entry.provides_tools[:16]),
            "enabled_tools": [],
            "post_install": "",
            "compatible": compatible,
            "requires_hermes": entry.requires_hermes,
            "install_supported": False,
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    """``python -m core.hermes_plugin_catalog --write-index <engine root>`` (the build runs it)."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "--write-index":
        print("usage: python -m core.hermes_plugin_catalog --write-index <engine root>", file=sys.stderr)
        return 2
    path = write_index(Path(args[1]))
    count = len(json.loads(path.read_text(encoding="utf-8"))["entries"])
    print(f"{path}: {count} reviewed entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
