"""Executed as a file by Hermes' Python; deliberately imports no Iris modules.

Repairs Iris' API tool selection, applies the toolsets Permisos blocks (``apply_blocks``, MCP
servers of enabled plugin packages included, and the toolsets of the engine plugins Iris Store
installed while Permisos does not allow them: ``plugin:*``), keeps Nous' hosted connectors off while Permisos
blocks them (``apply_connectors_policy``) and, best effort, keeps Nous' free-tier guest off while
the profile never chose (``keep_nous_guest_off``, Hermes 0.23+), the subagent cap of 250 steps
and a skill index wide enough for Iris' own skills while the profile set neither
(``keep_delegation_iteration_cap``, ``keep_skill_index_width``, Hermes 1.0+), keeps the engine's
install commands out of the AI's terminal (``keep_install_commands_off``), and moves the places
that still name a Gemini model Google retired to Gemini 3.8 Flash (``keep_supported_gemini``).
``--connectors-only`` runs just the connectors step, the cap, the index width, the install commands
and the Gemini step:
Iris calls it before the gateway and Wake's ``hermes serve`` start. Every answer carries
``retired_models`` (``retired_models_report``) for Core's notice, and a refusal says ``why`` in one
word (or an exception's class name) for Core's log: never text from the profile.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path


def _bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _hashes(paths: list[Path]) -> dict[str, str | None]:
    return {
        str(path): hashlib.sha256(data).hexdigest() if (data := _bytes(path)) is not None else None
        for path in paths
    }


def keep_nous_guest_off(config_path: Path, dependencies: list[Path]) -> None:
    """Write ``nous.guest: false`` while the key is unset (Hermes 0.23+).

    Hermes 0.23 dropped the launch gate of Nous' free tier: with ``nous.guest`` unset, the
    first hosted-connector action mints an anonymous Nous identity (a portal request). Up to
    0.21 that needed the desktop app's opt-in, so Iris keeps it off for profiles that never
    chose; the wizard writes the same default. An explicit value, a managed key or a config
    edited meanwhile is left alone. Best effort: the tool policy below never depends on it.
    """
    from hermes_cli import managed_scope
    from hermes_cli.config import atomic_config_write, is_managed, require_readable_config_before_write

    if is_managed() or managed_scope.is_key_managed("nous.guest"):
        return
    before = _hashes(dependencies)
    if before[str(config_path)] is None:
        return  # No profile config yet: the wizard's first write carries the default.
    raw = require_readable_config_before_write(config_path)
    nous = raw.get("nous")
    if nous is not None and not isinstance(nous, dict):
        return
    if isinstance(nous, dict) and "guest" in nous:
        return
    replacement = copy.deepcopy(raw)
    replacement["nous"] = {**(nous or {}), "guest": False}
    if _hashes(dependencies) != before:
        return  # Keep an edit made meanwhile; the next turn tries again.
    atomic_config_write(config_path, replacement)


DELEGATION_MAX_ITERATIONS = 250  # Hermes' own default up to 0.23.3
# Wide enough for the whole description of Iris' own skills (iris-os: 440 characters). Hermes holds
# its bundled skills to 60, so their rows do not grow; a skill the person installed may.
SKILL_INDEX_DESC_LIMIT = 480


def _write_unset_key(config_path: Path, dependencies: list[Path], section: str, key: str, value: object) -> None:
    """Write ``<section>.<key>: value`` only while the profile's config.yaml has no such key.

    A value the person set (any value, null included), a managed key, an unexpected ``section``
    and a config edited meanwhile are left alone; without a config.yaml nothing is written (the
    next run after the wizard's first write adds it).
    """
    from hermes_cli import managed_scope
    from hermes_cli.config import atomic_config_write, is_managed, require_readable_config_before_write

    if is_managed() or any(managed_scope.is_key_managed(name) for name in (section, f"{section}.{key}")):
        return
    before = _hashes(dependencies)
    if before[str(config_path)] is None:
        return
    raw = require_readable_config_before_write(config_path)
    block = raw.get(section)
    if block is not None and not isinstance(block, dict):
        return
    if isinstance(block, dict) and key in block:
        return
    replacement = copy.deepcopy(raw)
    replacement[section] = {**(block or {}), key: value}
    if _hashes(dependencies) != before:
        return  # Keep an edit made meanwhile; the next run tries again.
    atomic_config_write(config_path, replacement)


def keep_delegation_iteration_cap(config_path: Path, dependencies: list[Path]) -> None:
    """Write ``delegation.max_iterations: 250`` while the profile has no value of its own (Hermes 1.0+).

    Hermes 1.0.0 dropped that default (config migration 57 even deletes a 250 left on disk), so a
    subagent runs with no iteration cap and a long delegated task can spend far more tokens than it
    did with 0.23.3. Iris keeps the old cap for profiles that never chose. Written only when the
    running engine's own default is no number: on 0.23.3 and older the profile stays untouched.
    A value the person set (a number, ``unlimited`` or null) and a managed key are kept. If
    ``hermes config migrate`` later deletes the 250 (a profile stamped before 57), the next run
    writes it again. Best effort: the tool policy never depends on it.
    """
    from hermes_cli.config import DEFAULT_CONFIG

    default = (DEFAULT_CONFIG.get("delegation") or {}).get("max_iterations")
    if isinstance(default, int) and not isinstance(default, bool):
        return  # Hermes 0.23 and older: the engine still caps at 250 on its own.
    _write_unset_key(config_path, dependencies, "delegation", "max_iterations", DELEGATION_MAX_ITERATIONS)


def keep_skill_index_width(config_path: Path, dependencies: list[Path]) -> None:
    """Write ``skills.index_desc_limit: 480`` while the profile has no value of its own (Hermes 1.0+).

    The skill index in the system prompt cuts every description at 60 characters (0.23.3 too, with
    no setting), so the model saw «Iris OS: apps, Google, música, visión, escritorio y tareas» and
    never IRIS Player, the camera or the media keys. Hermes 1.0 lets a profile widen it (60..1024).
    Skipped on engines without the setting; a value the person set and a managed key are kept.
    """
    from hermes_cli.config import DEFAULT_CONFIG

    if "index_desc_limit" not in (DEFAULT_CONFIG.get("skills") or {}):
        return  # Hermes 0.23 and older: a fixed width of 60.
    _write_unset_key(config_path, dependencies, "skills", "index_desc_limit", SKILL_INDEX_DESC_LIMIT)


# The engine's own commands that install a skill, an MCP server or a plugin. IRIS installs them after
# the person answers a Windows box (core.skill_installs, core.engine_plugins), so the AI may not run
# these: ``approvals.deny`` stops them in its terminal in every approval mode. Neither the mode
# (``approvals.mode``) nor the person's own terminal changes.
INSTALL_COMMANDS_OFF = (
    "*hermes* skills install *", "*hermes* skills snapshot import *", "*hermes* mcp add *",
    "*hermes* plugins install *", "*hermes* plugins enable *", "*hermes* plugins pack install *",
    "*npx* skills* add *",
)


def keep_install_commands_off(config_path: Path, dependencies: list[Path]) -> None:
    """Keep ``INSTALL_COMMANDS_OFF`` in ``approvals.deny``, after the person's own rules (all kept).

    Skipped for a managed key, an unexpected shape, an engine without that list, no config.yaml yet
    and a config edited meanwhile (the next run tries again).
    """
    from hermes_cli import managed_scope
    from hermes_cli.config import DEFAULT_CONFIG, atomic_config_write, is_managed, require_readable_config_before_write

    if "deny" not in (DEFAULT_CONFIG.get("approvals") or {}):
        return
    if is_managed() or any(managed_scope.is_key_managed(name) for name in ("approvals", "approvals.deny")):
        return
    before = _hashes(dependencies)
    if before[str(config_path)] is None:
        return
    raw = require_readable_config_before_write(config_path)
    approvals = raw.get("approvals") or {}
    rules = (approvals.get("deny") or []) if isinstance(approvals, dict) else None
    if not isinstance(rules, list):
        return
    missing = [rule for rule in INSTALL_COMMANDS_OFF if rule not in rules]
    if not missing:
        return
    replacement = copy.deepcopy(raw)
    replacement["approvals"] = {**approvals, "deny": [*rules, *missing]}
    if _hashes(dependencies) != before:
        return
    atomic_config_write(config_path, replacement)


# ── Gemini models Google retired (owner decision 2026-12-09) ──
#
# Google retired the Gemini 2.5 chat models on 2026-12-01 (2.0 and 1.5 earlier): a profile still on
# one gets no answer. The owner approved moving such a place to Gemini 3.8 Flash; Core tells the
# person once (core/retired_models.py, which keeps the same id rule).

GEMINI_REPLACEMENT = "gemini-3.8-flash"
RETIRED_LEDGER_KEY = "retired_models"
_RETIRED_GEMINI = re.compile(r"gemini-(?:1\.5|2\.0|2\.5)-(?:pro|flash)(?:-[a-z0-9]+)*")
_NOT_CHAT = ("tts", "audio", "image", "live", "embedding")  # speech, image and Live API models stay
_GEMINI_PREFIXES = ("models/", "gemini/", "google/")
_INHERITS = ("", "auto")  # an empty or auto provider uses the main model's provider
# Providers whose replacement Core may need for a conversation's own model (core.model_selection).
_CANDIDATE_PROVIDERS = ("gemini", "google", "google-gemini", "google-ai-studio", "openrouter", "nous",
                        "vertex", "ai-gateway", "kilocode", "opencode-zen", "opencode-go")
RETIRED_CATALOG_KEY = "retired_catalog"  # ledger: the provider entries below, by engine fingerprint
_catalogs: dict[str, frozenset[str]] = {}
_provider_entries: dict[str, dict[str, str]] = {}
_engine_root: Path | None = None  # main() sets it: the fingerprint of the cached entries needs it


def retired_gemini(model: object) -> tuple[str, str] | None:
    """``(prefix, bare id)`` of a retired Gemini chat model id (``models/``, ``gemini/`` or
    ``google/`` prefix allowed), or None."""
    if not isinstance(model, str):
        return None
    text, prefix = model.strip(), ""
    for _ in range(2):
        head = next((item for item in _GEMINI_PREFIXES if text.lower().startswith(item)), "")
        if not head:
            break
        prefix, text = prefix + head, text[len(head):]
    bare = text.lower()
    if not _RETIRED_GEMINI.fullmatch(bare) or any(word in bare for word in _NOT_CHAT):
        return None
    return prefix, bare


def _canonical_provider(name: str) -> str:
    try:
        from hermes_cli.models import normalize_provider

        return normalize_provider(name)
    except Exception:
        return name.strip().lower()


def _engine_catalog(provider: str) -> frozenset[str]:
    """The model ids the running engine lists for ``provider`` without the network."""
    if provider not in _catalogs:
        ids: set[str] = set()
        try:
            from hermes_cli.models import static_catalog

            ids.update(static_catalog(provider))
        except Exception:
            pass
        if provider == "openrouter":
            try:
                from hermes_cli.models_catalog_static import OPENROUTER_MODELS

                ids.update(row[0] for row in OPENROUTER_MODELS)
            except Exception:
                pass
        try:
            from providers import get_provider_profile

            profile = get_provider_profile(provider)
            for name in ("static_models", "fallback_models"):
                ids.update(getattr(profile, name, None) or ())
        except Exception:
            pass
        _catalogs[provider] = frozenset(item for item in ids if isinstance(item, str))
    return _catalogs[provider]


def gemini_replacement(provider: object, model: object) -> str | None:
    """Gemini 3.8 Flash as this engine lists it for ``provider``, when ``model`` is a retired id.

    The Gemini API itself takes the bare id (a ``gemini/`` prefix answers 404). A router keeps the
    id's own form (``google/...``) and is switched only when its catalog lists that id; an
    unknown, empty or ``auto`` provider never is.
    """
    found = retired_gemini(model)
    name = str(provider or "").strip()
    if found is None or name.lower() in _INHERITS:
        return None
    entry = _provider_entry(name)
    if entry["canonical"] == "gemini":
        return entry[""] or None  # any prefix: the Gemini API takes the bare id
    return entry.get(found[0].lower()) or None  # a router: "" or "google/", as its catalog lists it


def _provider_entry(name: str) -> dict[str, str]:
    """``{"canonical", "", "google/"}``: the provider's canonical name and the Gemini 3.8 Flash id its
    catalog lists, bare and with ``google/`` ("" when not listed). Kept per run and in the ledger
    (``_load_provider_entries``): the engine's catalog takes about 1.6 s to import."""
    key = name.strip().lower()
    if key not in _provider_entries:
        canonical = _canonical_provider(name)
        catalog = _engine_catalog(canonical)
        routed = "google/" + GEMINI_REPLACEMENT
        _provider_entries[key] = {
            "canonical": canonical,
            "": GEMINI_REPLACEMENT if GEMINI_REPLACEMENT in catalog else "",
            "google/": routed if canonical != "gemini" and routed in catalog else "",
        }
    return _provider_entries[key]


def _engine_fingerprint(home: Path) -> str | None:
    """Changes when the engine's model catalog can: its root, its catalog files and the provider
    plugin folders (bundled and the profile's). None when the engine root is unknown (no cache)."""
    if _engine_root is None:
        return None
    parts = [str(_engine_root)]
    for path in (_engine_root / "hermes_cli" / "models.py", _engine_root / "hermes_cli" / "models_catalog_static.py",
                 _engine_root / "providers" / "__init__.py", _engine_root / "plugins" / "model-providers",
                 home / "plugins"):
        try:
            stat = path.stat()
            parts.append(f"{path.name}:{stat.st_mtime_ns}:{stat.st_size}")
        except OSError:
            parts.append(f"{path.name}:-")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def _load_provider_entries(home: Path) -> str | None:
    """Take the ledger's entries when they were made by this same engine; returns the fingerprint."""
    fingerprint = _engine_fingerprint(home)
    cached = _read_ledger(home / LEDGER_NAME).get(RETIRED_CATALOG_KEY)
    if fingerprint is None or not isinstance(cached, dict) or cached.get("engine") != fingerprint:
        return fingerprint
    entries = cached.get("providers")
    for key, entry in (entries.items() if isinstance(entries, dict) else ()):
        if (isinstance(key, str) and isinstance(entry, dict) and set(entry) == {"canonical", "", "google/"}
                and all(isinstance(value, str) for value in entry.values())):
            _provider_entries.setdefault(key, dict(entry))
    return fingerprint


def prepare_provider_entries(home: Path) -> None:
    """The entries this run needs (Core's candidates and each provider the config still names with a
    retired model), from the ledger when this engine made them, else from its catalog, then kept.

    Runs before the steps: the ledger is one of the files the run's verification hashes, so it is
    never written after them. The ledger is written only when the entries changed.
    """
    fingerprint = _load_provider_entries(home)
    names = list(_CANDIDATE_PROVIDERS)
    config_path = home / "config.yaml"
    if config_path.exists():
        from hermes_cli.config import require_readable_config_before_write

        raw = require_readable_config_before_write(config_path)
        for _place, node, model_key, provider_key, inherits in _model_places(raw):
            provider = _place_provider(raw, node, provider_key, inherits)
            if retired_gemini(node.get(model_key)) and provider.strip().lower() not in _INHERITS:
                names.append(provider)
    for name in names:
        _provider_entry(name)
    if fingerprint is None:
        return
    record = {"engine": fingerprint, "providers": dict(list(_provider_entries.items())[:64])}
    ledger = home / LEDGER_NAME
    if _read_ledger(ledger).get(RETIRED_CATALOG_KEY) != record:
        _update_ledger(ledger, **{RETIRED_CATALOG_KEY: record})


def _model_places(config: dict) -> list[tuple[str, dict, str, str, bool]]:
    """``(place, mapping, model key, provider key, inherits)`` of every chat model the config names
    (Hermes 1.0.0: the main model, fallbacks, delegation, auxiliary tasks, cron and MoA presets)."""
    places: list[tuple[str, dict, str, str, bool]] = []

    def entries(label: str, value: object, inherits: bool = False) -> None:
        if isinstance(value, dict):
            places.append((label, value, "model", "provider", inherits))
        elif isinstance(value, list):
            places.extend((f"{label}[{index}]", entry, "model", "provider", inherits)
                          for index, entry in enumerate(value[:64]) if isinstance(entry, dict))

    model = config.get("model")
    if isinstance(model, dict):
        key = "model" if "default" not in model and "model" in model else "default"
        places.append((f"model.{key}", model, key, "provider", False))
    entries("fallback_providers", config.get("fallback_providers"))
    entries("fallback_model", config.get("fallback_model"))
    delegation = config.get("delegation")
    if isinstance(delegation, dict):
        places.append(("delegation", delegation, "model", "provider", True))
        entries("delegation.fallback_providers", delegation.get("fallback_providers"))
    auxiliary = config.get("auxiliary")
    for task, block in (auxiliary.items() if isinstance(auxiliary, dict) else ()):
        if isinstance(block, dict) and "model" in block:
            places.append((f"auxiliary.{task}", block, "model", "provider", True))
    cron = config.get("cron")
    if isinstance(cron, dict):
        places.append(("cron", cron, "model", "model_provider", True))
    moa = config.get("moa")
    presets = moa.get("presets") if isinstance(moa, dict) else None
    for name, preset in (presets.items() if isinstance(presets, dict) else ()):
        if isinstance(preset, dict):
            entries(f"moa.presets.{name}.reference_models", preset.get("reference_models"))
            entries(f"moa.presets.{name}.aggregator", preset.get("aggregator"))
    return places


def _place_provider(config: dict, node: dict, provider_key: str, inherits: bool) -> str:
    provider = str(node.get(provider_key) or "").strip()
    if inherits and provider.lower() in _INHERITS:
        main = config.get("model")
        provider = str(main.get("provider") or "").strip() if isinstance(main, dict) else ""
    return provider


def _recorded_switches(ledger: Path) -> dict[str, dict]:
    record = _read_ledger(ledger).get(RETIRED_LEDGER_KEY)
    return {key: value for key, value in record.items() if isinstance(key, str) and isinstance(value, dict)} \
        if isinstance(record, dict) else {}


def keep_supported_gemini(config_path: Path, dependencies: list[Path]) -> None:
    """Move each place of the profile's config.yaml that names a retired Gemini chat model to Gemini
    3.8 Flash, when the running engine lists that id for the place's provider (``gemini_replacement``).

    The ledger records each switch (place, old and new id). A place Iris switched once is never
    switched again: what the person writes there later is theirs. A managed config or key and a
    config edited meanwhile are left alone; the provider's key in ``.env`` is never touched.
    """
    from hermes_cli import managed_scope
    from hermes_cli.config import atomic_config_write, is_managed, require_readable_config_before_write

    if is_managed():
        return
    before = _hashes(dependencies)
    if before[str(config_path)] is None:
        return
    raw = require_readable_config_before_write(config_path)
    ledger = config_path.parent / LEDGER_NAME
    recorded = _recorded_switches(ledger)
    replacement = copy.deepcopy(raw)
    changes: dict[str, dict] = {}
    for place, node, model_key, provider_key, inherits in _model_places(replacement):
        current = node.get(model_key)
        provider = _place_provider(replacement, node, provider_key, inherits)
        target = gemini_replacement(provider, current)
        if target is None or place in recorded:
            continue
        parts = re.sub(r"\[\d+\]", "", place).split(".")
        keys = {".".join(parts[:end]) for end in range(1, len(parts) + 1)} | {".".join([*parts, model_key])}
        if any(managed_scope.is_key_managed(key) for key in keys):
            continue
        node[model_key] = target
        changes[place] = {"from": current, "to": target, "provider": _provider_entry(provider)["canonical"]}
    if not changes or _hashes(dependencies) != before:
        return  # nothing to move, or an edit landed meanwhile (the next run tries again)
    atomic_config_write(config_path, replacement)
    _update_ledger(ledger, **{RETIRED_LEDGER_KEY: {**recorded, **changes}})


def retired_models_report(home: Path) -> dict:
    """For Core: the switches Iris made in this profile, the places that still name a retired
    Gemini model, and the replacement each candidate provider takes in this engine, by id form."""
    switched = [{"place": place, **{key: str(row.get(key) or "") for key in ("from", "to", "provider")}}
                for place, row in _recorded_switches(home / LEDGER_NAME).items()]
    left: list[dict[str, str]] = []
    config_path = home / "config.yaml"
    if config_path.exists():
        from hermes_cli.config import require_readable_config_before_write

        raw = require_readable_config_before_write(config_path)
        for place, node, model_key, provider_key, inherits in _model_places(raw):
            if retired_gemini(node.get(model_key)):  # no verified id, a managed key, or kept by the person
                left.append({"place": place, "provider": _place_provider(raw, node, provider_key, inherits),
                             "model": str(node.get(model_key))})
    replacements = {}
    for name in _CANDIDATE_PROVIDERS:
        forms = {prefix: target for prefix in ("", *_GEMINI_PREFIXES)
                 if (target := gemini_replacement(name, prefix + "gemini-2.5-flash"))}
        if forms:
            replacements[name] = forms
    return {"switched": switched[:32], "left": left[:32], "replacements": replacements}


def keep_engine_defaults(config_path: Path, dependencies: list[Path]) -> None:
    """Iris' defaults for keys the profile never set; each step on its own, never raising."""
    for step in (keep_nous_guest_off, keep_delegation_iteration_cap, keep_skill_index_width,
                 keep_install_commands_off, keep_supported_gemini):
        try:
            step(config_path, dependencies)
        except Exception:
            pass  # Never blocks a turn or a start; the next run tries again.


LEDGER_NAME = "iris-permission-blocks.json"
LEDGER_SCHEMA = "iris.engine-blocks/v1"
LOCK_NAME = ".iris-config.lock"  # wizard.hermes_config takes it for every write of its own
MCP_ALL_SERVERS = "mcp:*"  # core.capability_permissions.MCP_ALL_SERVERS
ENGINE_PLUGINS_ALL = "plugin:*"  # core.engine_plugins.ENGINE_PLUGINS_ALL
PLUGIN_RECORD_NAME = "iris-engine-plugins.json"  # core.engine_plugins.RECORD_NAME
PLUGIN_RECORD_SCHEMA = "iris.engine-plugins/v1"
CONNECTORS_TOOLSET = "connections"  # core.capability_permissions.CLOUD_CONNECTORS_TOOLSET
# Iris' chat (api_server) lists the engine's computer use, which its default composite leaves out:
# IRIS ships the driver (core.computer_use) and Permisos › «Control del equipo» blocks it with
# ``agent.disabled_toolsets`` like every other capability.
COMPUTER_USE_TOOLSET = "computer_use"
_FALSE_STRINGS = frozenset({"false", "0", "no", "off", ""})  # tools/connectors/gateway/config.py
# Folders Hermes' plugin scan never reads (hermes_cli/plugins_discovery.py, 0.23.3 and 1.0.0).
_FOREIGN_PLUGIN_DIRS = frozenset({".claude-plugin", ".codex-plugin", ".cursor-plugin", ".devin-plugin", ".kimi-plugin"})


def _disabled_list(config: dict) -> list[str] | None:
    """``agent.disabled_toolsets`` as names, or None when ``agent`` is not a mapping."""
    from agent.skill_utils import parse_config_string_list

    agent = config.get("agent")
    if agent is None:
        return []
    if not isinstance(agent, dict):
        return None
    names: list[str] = []
    for name in parse_config_string_list(agent.get("disabled_toolsets")):
        name = str(name).strip()
        if name and name not in names:
            names.append(name)
    return names


@contextmanager
def _iris_config_lock(home: Path):
    """The lock of ``core.file_lock.interprocess_file_lock`` on ``<home>/.iris-config.lock``.

    The ledger has two writers: this worker and the wizard's config write, which records there
    the ``tools.connectors.enabled`` it turns off on a new profile. Same file, same byte.
    """
    path = home / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_ledger(path: Path) -> dict:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_owned(path: Path) -> set[str]:
    """Entries of ``agent.disabled_toolsets`` that Iris added (the user's own are never in it)."""
    owned = _read_ledger(path).get("owned")
    return {name for name in owned if isinstance(name, str) and name} if isinstance(owned, list) else set()


def _update_ledger(path: Path, **changes) -> None:
    """Merge ``changes`` into the ledger (``None`` removes a key); every other key is kept.

    ``owned``: the ``agent.disabled_toolsets`` entries Iris added. ``connectors``: what
    ``tools.connectors.enabled`` held before Iris turned it off (``apply_connectors_policy``).
    """
    with _iris_config_lock(path.parent):
        data = _read_ledger(path)
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        data["schema"] = LEDGER_SCHEMA
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(data, sort_keys=True), "utf-8")
        os.replace(temp, path)


def _write_owned(path: Path, owned: set[str]) -> None:
    _update_ledger(path, owned=sorted(owned))


# ── Nous' hosted connectors (Permisos: «Conectores en la nube») ──


def _connectors_state(raw: dict) -> tuple[str, object]:
    """``tools.connectors.enabled`` in the profile's own config.yaml.

    ``("absent", None)``: unset, so Hermes' default (on) applies. ``("value", v)``: what is
    written, ``tools.connectors: <bool>`` included (Hermes reads that form too).
    ``("unexpected", None)``: a shape Iris never rewrites.
    """
    tools = raw.get("tools")
    if tools is None:
        return "absent", None
    if not isinstance(tools, dict):
        return "unexpected", None
    node = tools.get("connectors")
    if node is None:
        return "absent", None
    if isinstance(node, bool):
        return "value", node
    if not isinstance(node, dict):
        return "unexpected", None
    value = node.get("enabled")
    if value is None:
        return "absent", None
    if isinstance(value, (bool, int, float, str)):
        return "value", value
    return "unexpected", None


def _connectors_on(state: tuple[str, object]) -> bool:
    """As Hermes reads it (``ConnectorConfig.from_raw``, the same in 0.23.3 and 1.0.0)."""
    kind, value = state
    if kind != "value" or value is None:
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() not in _FALSE_STRINGS
    return True


def _with_connectors(raw: dict, value: object) -> dict:
    """``raw`` with ``tools.connectors.enabled: value``; nothing else changes (no key is dropped)."""
    replacement = copy.deepcopy(raw)
    tools = replacement.get("tools") if isinstance(replacement.get("tools"), dict) else {}
    node = tools.get("connectors")
    node = dict(node) if isinstance(node, dict) else {}
    node["enabled"] = value
    tools["connectors"] = node
    replacement["tools"] = tools
    return replacement


def apply_connectors_policy(config_path: Path, ledger: Path, dependencies: list[Path], off: bool) -> str:
    """Keep Nous' hosted connectors off while Permisos blocks «Conectores en la nube».

    Every connector path in Hermes (0.23.3 and 1.0.0) asks ``connectors_available()`` first: the
    ``manage_connections`` schema, Tool Search's connector results, connector calls and
    ``hermes connectors``. ``tools.connectors.enabled: false`` makes it false; ``nous.guest: false``
    does not cover a signed-in Nous account whose token carries ``managed_tools``. The
    ``connections`` toolset in ``agent.disabled_toolsets`` (``apply_blocks``) is the second lock.

    Blocked: an enabled value becomes false and the ledger records what it replaced. Allowed:
    Iris puts back exactly that (true when it was unset, Hermes' own default) and drops the
    record; a false the person wrote stays, and so does a value changed since Iris wrote false.
    A managed key, a Nix-managed install and an unexpected shape are left alone.

    Returns ``off``, ``restored``, ``unchanged``, ``managed``, ``absent`` (no config.yaml yet),
    ``skipped`` (unexpected shape) or ``busy`` (an edit landed meanwhile; the next run retries).
    """
    from hermes_cli import managed_scope
    from hermes_cli.config import atomic_config_write, is_managed, require_readable_config_before_write

    before = _hashes(dependencies)
    if before[str(config_path)] is None:
        return "absent"  # the wizard's first write carries the default
    if is_managed() or any(managed_scope.is_key_managed(key)
                           for key in ("tools.connectors.enabled", "tools.connectors")):
        return "managed"  # an administrator owns it
    raw = require_readable_config_before_write(config_path)
    state = _connectors_state(raw)
    if state[0] == "unexpected":
        return "skipped"
    entry = _read_ledger(ledger).get("connectors")
    if off:
        if not _connectors_on(state):
            return "unchanged"  # already off: the person's choice, or Iris' earlier write
        if _hashes(dependencies) != before:
            return "busy"
        # Recorded first: an interrupted run can leave connectors off, never lose what they were.
        _update_ledger(ledger, connectors={"wrote": False, "before": state[1]})
        atomic_config_write(config_path, _with_connectors(raw, False))
        return "off"
    if not isinstance(entry, dict):
        return "unchanged"  # Iris never turned them off here
    if state[0] == "value" and state[1] is False:  # still what Iris wrote
        previous = entry.get("before")
        restored = previous if isinstance(previous, (bool, int, float, str)) else True
        if _hashes(dependencies) != before:
            return "busy"
        atomic_config_write(config_path, _with_connectors(raw, restored))
        _update_ledger(ledger, connectors=None)
        return "restored"
    _update_ledger(ledger, connectors=None)  # changed since Iris wrote it: the person's value now
    return "unchanged"


# ── MCP servers of enabled plugin packages (Agent Plugins v1) ──


def _plugin_names(value: object) -> set[str]:
    return {item for item in value if isinstance(item, str) and item} if isinstance(value, list) else set()


def _plugin_folders(folder: Path) -> list[Path]:
    try:
        return sorted(child for child in folder.iterdir() if child.is_dir() and not (
            (child.name.startswith("__") and child.name.endswith("__")) or child.name in _FOREIGN_PLUGIN_DIRS))
    except OSError:
        return []


def _portable_kind(folder: Path) -> str | None:
    """``portable`` (``plugin.json``), ``native`` (``plugin.yaml`` wins, as in Hermes) or None."""
    try:
        if (folder / "plugin.yaml").exists() or (folder / "plugin.yml").exists():
            return "native"
        return "portable" if (folder / "plugin.json").exists() else None
    except OSError:
        return "native"  # unreadable: never walked into


def _json_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _server_slug(name: str) -> str:
    """``hermes_cli.plugins_manifest.portable_mcp_server_name``: the server's toolset name."""
    slug = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "_-") else "-" for ch in name.lower())
    return slug.strip("-_") or "plugin"


def plugin_mcp_servers(home: Path, config: dict) -> tuple[set[str], list[Path]]:
    """MCP servers that enabled portable plugin packages bring in their own ``mcp.json``.

    Hermes 0.23.3 and 1.0.0 alike: a package is ``<home>/plugins/<dir>/`` (key: the ``name`` of its
    ``plugin.json``) or ``<home>/plugins/<category>/<dir>/`` (key ``category/dir``); it is enabled
    when ``plugins.enabled`` names its key or name and ``plugins.disabled`` names neither. Each
    ``mcpServers`` entry becomes the toolset ``portable_mcp_server_name(server)``, outside
    ``config.mcp_servers``. Read more loosely than Hermes (no schema or transport check): an extra
    name in ``agent.disabled_toolsets`` costs nothing, a missing one leaves a server on.

    Also returns the files to watch: those packages' ``plugin.json`` and ``mcp.json``, and where
    an enabled package that is not installed yet would put its ``mcp.json``.
    """
    plugins = config.get("plugins") if isinstance(config.get("plugins"), dict) else {}
    enabled = _plugin_names(plugins.get("enabled"))
    disabled = _plugin_names(plugins.get("disabled"))
    if not enabled:
        return set(), []
    root = home / "plugins"
    servers: set[str] = set()
    files: list[Path] = []
    found: set[str] = set()
    for child in _plugin_folders(root):
        kind = _portable_kind(child)
        packages = [(None, child)] if kind == "portable" else [] if kind == "native" else [
            (f"{child.name}/{grandchild.name}", grandchild)
            for grandchild in _plugin_folders(child) if _portable_kind(grandchild) == "portable"]
        for key, folder in packages:
            name = _json_object(folder / "plugin.json").get("name")
            names = {item for item in (key or name, name) if isinstance(item, str) and item}
            if not names & enabled or names & disabled:
                continue
            found |= names
            files += [folder / "plugin.json", folder / "mcp.json"]
            declared = _json_object(folder / "mcp.json").get("mcpServers")
            if isinstance(declared, dict):
                servers.update(_server_slug(server) for server in declared if isinstance(server, str) and server)
    for name in sorted(enabled - disabled - found):
        parts = name.split("/")
        if all(part and part not in {".", ".."} and "\\" not in part for part in parts) and len(parts) <= 2:
            files.append(root.joinpath(*parts) / "mcp.json")
    return servers, files


def _loaded_plugin_mcp_servers() -> set[str]:
    """The portable servers Hermes' own plugin manager loaded (bundled and project folders too)."""
    try:
        from hermes_cli import plugins

        manager = getattr(plugins, "get_plugin_manager", None)
        portable = manager().get_portable_mcp_servers() if manager else {}
        return {str(name) for name in portable} if isinstance(portable, dict) else set()
    except Exception:
        return set()


def _core_toolsets() -> set[str]:
    """The engine's own toolset names: a plugin's record never blocks one of them."""
    try:
        from tools.toolsets import TOOLSETS
    except ImportError:
        try:
            from toolsets import TOOLSETS
        except ImportError:
            return set()
    return {str(name) for name in TOOLSETS}


def blocked_plugin_toolsets(home: Path, core: set[str] | None = None) -> set[str]:
    """Toolsets and MCP servers of the plugins Iris Store installed that Permisos does not allow.

    Read from Core's record (``<home>/iris-engine-plugins.json``): what the install found in the
    plugin's code and what the engine registered once it was enabled. The engine's own toolsets
    are left out, so a plugin cannot get a built-in toolset blocked. Such a plugin is also in
    ``plugins.disabled``; this is the second lock (and covers an enable made outside Iris).
    """
    try:
        data = json.loads((home / PLUGIN_RECORD_NAME).read_text("utf-8"))
    except (OSError, ValueError):
        return set()
    plugins = data.get("plugins") if isinstance(data, dict) and data.get("schema") == PLUGIN_RECORD_SCHEMA else None
    if not isinstance(plugins, dict):
        return set()
    core = _core_toolsets() if core is None else core
    names: set[str] = set()
    for row in plugins.values():
        if not isinstance(row, dict) or row.get("allowed") is True:
            continue
        for key in ("toolsets", "mcp_servers"):
            values = row.get(key)
            if isinstance(values, list):
                names.update(value for value in values[:64] if isinstance(value, str) and value
                             and len(value) <= 128 and value not in (MCP_ALL_SERVERS, ENGINE_PLUGINS_ALL))
    return names - core


def wanted_blocks(wanted: list[str], config: dict, home: Path | None = None,
                  loaded_servers: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """The ``agent.disabled_toolsets`` entries Permisos asks for.

    ``mcp:*`` is every MCP server: those of ``config.mcp_servers`` and those enabled plugin
    packages declare (``plugin_mcp_servers`` under ``home``, and ``loaded_servers``).
    ``plugin:*`` is every toolset of an engine plugin Permisos does not allow
    (``blocked_plugin_toolsets`` under ``home``).
    """
    names = {name for name in wanted if name and name not in (MCP_ALL_SERVERS, ENGINE_PLUGINS_ALL)}
    if ENGINE_PLUGINS_ALL in wanted and home is not None:
        names.update(blocked_plugin_toolsets(home))
    if MCP_ALL_SERVERS in wanted:
        servers = config.get("mcp_servers")
        if isinstance(servers, dict):
            names.update(str(name) for name in servers)
        if home is not None:
            names.update(plugin_mcp_servers(home, config)[0])
        names.update(loaded_servers)
    return names


def apply_blocks(config_path: Path, ledger: Path, dependencies: list[Path], wanted: list[str],
                 loaded_servers: set[str] | frozenset[str] = frozenset()) -> set[str] | None:
    """Make ``agent.disabled_toolsets`` hold Permisos' blocks: the set applied, or None.

    Hermes subtracts that list last, on every surface (api_server, gateways, cron, CLI) and in
    delegate children. Iris adds only what Permisos blocks and removes only what it added
    (``ledger``); the user's own entries stay. Ownership is recorded before the config write,
    so an interrupted run can only leave a block in place, never lose track of one.
    """
    from hermes_cli import config as hermes_config
    from hermes_cli import managed_scope
    from hermes_cli.config import atomic_config_write, is_managed, require_readable_config_before_write
    from hermes_cli.config_effective import load_user_config_effective

    for _ in range(3):
        before = _hashes(dependencies)
        if before[str(config_path)] is None and not wanted:
            return set()  # nothing to block and no profile config to touch
        raw = require_readable_config_before_write(config_path) if before[str(config_path)] else {}
        desired = wanted_blocks(wanted, load_user_config_effective(config_path, fail_closed=True)
                                if before[str(config_path)] else raw, config_path.parent, loaded_servers)
        current = _disabled_list(raw)
        if current is None:
            return None
        owned = _read_owned(ledger)
        updated = [name for name in current if name not in owned - desired]
        updated += sorted(desired - set(current))
        final_owned = (owned & desired) | (desired - set(current))
        if updated == current:
            if final_owned != owned and _hashes(dependencies) == before:
                _write_owned(ledger, final_owned)
            return desired
        if is_managed() or managed_scope.is_key_managed("agent.disabled_toolsets"):
            return None  # an administrator owns that list: never overwritten
        if _hashes(dependencies) != before:
            continue  # keep an edit made meanwhile; resolve again
        _write_owned(ledger, owned | final_owned)
        replacement = copy.deepcopy(raw)
        agent = replacement.setdefault("agent", {})
        if updated:
            agent["disabled_toolsets"] = updated
            atomic_config_write(config_path, replacement)
        elif (replace := getattr(hermes_config, "atomic_config_replace", None)) is not None:
            # Hermes' atomic_config_write refuses any write that drops a key ("would lose settings
            # omitted by this write", 0.23.3 and 1.0.0), so removing Iris' last block used to fail
            # and stop every turn. atomic_config_replace deletes on purpose: this is the whole config
            # read above, minus that list and an ``agent`` section it would leave empty.
            agent.pop("disabled_toolsets", None)
            if not agent:
                replacement.pop("agent")
            replace(config_path, replacement)
        else:
            agent["disabled_toolsets"] = []  # an engine without the deleting writer: same effect
            atomic_config_write(config_path, replacement)
        _write_owned(ledger, final_owned)
        return desired
    return None


def _profile_files(home: Path) -> tuple[Path, Path, list[Path]]:
    """The profile's config.yaml, the ledger, and the files a verification depends on."""
    from hermes_cli import managed_scope

    config_path = home / "config.yaml"
    ledger = home / LEDGER_NAME
    # Track the candidate even when it does not yet exist, so adding a managed
    # policy invalidates Core's cache too. Resolve relative paths in this process.
    managed = Path(
        os.environ.get("HERMES_MANAGED_DIR") or managed_scope._DEFAULT_MANAGED_DIR
    ).resolve()
    return config_path, ledger, [config_path, home / ".env", managed / "config.yaml", managed / ".env", ledger,
                                 home / PLUGIN_RECORD_NAME]


def connectors_only(wanted: list[str]) -> dict:
    """``apply_connectors_policy``: Iris runs it before the gateway and Wake start.

    The subagent cap, the skill index width, the install commands the AI may not run and the retired
    Gemini switch ride along, best effort,
    so a task started from a channel or a scheduled job before the first Iris chat gets them too. (``nous.guest`` has its
    own start step: ``wizard.hermes_config.ensure_nous_guest_default``.)
    """
    config_path, ledger, dependencies = _profile_files(Path(os.environ["HERMES_HOME"]).resolve())
    for step in (keep_delegation_iteration_cap, keep_skill_index_width, keep_install_commands_off,
                 keep_supported_gemini):
        try:
            step(config_path, dependencies)
        except Exception:
            pass
    outcome = apply_connectors_policy(config_path, ledger, dependencies, CONNECTORS_TOOLSET in wanted)
    return {"ok": outcome not in {"skipped", "busy"}, "connectors": outcome}


def repair(blocked: list[str], wanted: list[str] | None = None) -> dict:
    from hermes_cli import managed_scope
    from hermes_cli.config import (
        atomic_config_write,
        is_managed,
        require_readable_config_before_write,
    )
    from hermes_cli.config_effective import load_user_config_effective
    from hermes_cli.plugins import discover_plugins
    try:  # Hermes 1.0+: the resolver lives in tools.toolsets; the old paths are shims, or gone
        # (_configurable_subset_of is no longer re-exported by hermes_cli.tools_config).
        from tools import toolsets as resolver
        from tools.toolsets import _configurable_subset_of, _get_platform_tools, resolve_toolset
    except ImportError:  # Hermes 0.21-0.23
        from hermes_cli import tools_config as resolver
        from hermes_cli.tools_config import _configurable_subset_of, _get_platform_tools
        from toolsets import resolve_toolset

    discover_plugins()
    home = Path(os.environ["HERMES_HOME"]).resolve()
    config_path, ledger, dependencies = _profile_files(home)
    forbidden = {tool for name in blocked for tool in resolve_toolset(name)}
    if not forbidden:
        return {"ok": False, "why": "toolsets"}
    wanted = list(wanted or ())
    if MCP_ALL_SERVERS in wanted and config_path.exists():
        # Core verifies again when an enabled package's mcp.json changes, not only config.yaml.
        try:
            plugin_files = plugin_mcp_servers(home, load_user_config_effective(config_path, fail_closed=True))[1]
        except Exception:
            plugin_files = []  # an unreadable config fails below, in apply_blocks
        dependencies += [path for path in plugin_files if path not in dependencies]
    keep_engine_defaults(config_path, dependencies)  # the verified hashes below include its writes
    try:
        # The ``connections`` block below holds on its own; this is the second lock.
        connectors = apply_connectors_policy(config_path, ledger, dependencies, CONNECTORS_TOOLSET in wanted)
    except Exception:
        connectors = "failed"
    loaded = _loaded_plugin_mcp_servers() if MCP_ALL_SERVERS in wanted else frozenset()
    applied = apply_blocks(config_path, ledger, dependencies, wanted, loaded)
    if applied is None:
        return {"ok": False, "why": "blocks"}

    # The api_server agent gets only ``enabled_toolsets``: Hermes drops a blocked name from it,
    # but a composite that merely contains blocked tools ("debugging" holds "file") keeps them.
    blocked_tools = {tool for name in applied for tool in resolve_toolset(name)}

    def effective(with_blocks: bool = True):
        config = load_user_config_effective(config_path, fail_closed=True)
        if not with_blocks:  # what the user selected, before Permisos' list removes names
            agent = config.get("agent") if isinstance(config.get("agent"), dict) else {}
            config = {**config, "agent": {k: v for k, v in agent.items() if k != "disabled_toolsets"}}
        selected = _get_platform_tools(config, "api_server", include_default_mcp_servers=False)
        return selected, {tool for name in selected for tool in resolve_toolset(name)}

    # Only an engine that offers computer use as a toolset of its own gets it listed.
    computer_use = COMPUTER_USE_TOOLSET if any(
        isinstance(entry, (list, tuple)) and entry and entry[0] == COMPUTER_USE_TOOLSET
        for entry in getattr(resolver, "CONFIGURABLE_TOOLSETS", None) or ()) else None
    managed = is_managed() or managed_scope.is_key_managed("platform_toolsets.api_server")

    def lacks_computer_use() -> bool:
        """The chat's list leaves computer use out (blocked or not: Permisos' block is separate)."""
        return bool(computer_use) and not managed and computer_use not in effective(with_blocks=False)[0]

    def blocks_hold() -> bool:
        """Every block is in the effective list, and no blocked tool or MCP server reaches Iris."""
        config = load_user_config_effective(config_path, fail_closed=True)
        if not applied <= set(_disabled_list(config) or ()):
            return False
        selected = _get_platform_tools(config, "api_server", include_default_mcp_servers=True)
        tools = {tool for name in selected for tool in resolve_toolset(name)}
        return not (selected & applied or tools & blocked_tools)

    for _ in range(3):
        before = _hashes(dependencies)
        raw = require_readable_config_before_write(config_path)
        selected, tools = effective()
        if not tools.intersection(forbidden | blocked_tools) and not lacks_computer_use():
            held = blocks_hold()
            after = _hashes(dependencies)
            if before == after:
                return ({"ok": held, "files": after, "blocked": sorted(applied), "connectors": connectors}
                        if held else {"ok": False, "why": "held"})
            continue
        if managed:
            return {"ok": False, "why": "managed"}
        # Preserve safe explicit entries (including MCP names). Expand only a
        # composite that actually contributes a forbidden tool. The official
        # reverse mapper retains the supported categories, not the aggregate.
        # A name Permisos blocks stays listed (Hermes drops it while blocked, and it
        # comes back when unblocked); a composite holding blocked tools is expanded whole.
        selected, _ = effective(with_blocks=False)

        def leaks(name: str) -> bool:
            tools_of = set(resolve_toolset(name))
            return bool(tools_of & forbidden) or (name not in applied and bool(tools_of & blocked_tools))

        safe = {name for name in selected if not leaks(name)}
        for name in selected - safe:
            safe.update(
                _configurable_subset_of(set(resolve_toolset(name)) - forbidden, "api_server")
            )
        if computer_use:
            safe.add(computer_use)
        safe.difference_update(blocked)
        if any(set(resolve_toolset(name)).intersection(forbidden) for name in safe):
            return {"ok": False, "why": "composite"}
        replacement = copy.deepcopy(raw)
        platforms = replacement.get("platform_toolsets")
        if platforms is None:
            platforms = replacement["platform_toolsets"] = {}
        if not isinstance(platforms, dict):
            return {"ok": False, "why": "config"}
        platforms["api_server"] = sorted(safe)
        if _hashes(dependencies) != before:
            continue  # Keep a model/channel edit made during the resolution.
        atomic_config_write(config_path, replacement)
        verified_before = _hashes(dependencies)
        _, remaining = effective()
        held = blocks_hold()
        verified_after = _hashes(dependencies)
        # Computer use is a convenience, not a block: it never makes the repair fail.
        if verified_before == verified_after and not remaining.intersection(forbidden) and held:
            return {"ok": True, "files": verified_after, "blocked": sorted(applied), "connectors": connectors}
    return {"ok": False, "why": "changed"}  # somebody kept writing the profile's config meanwhile


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hermes-root", required=True)
    parser.add_argument("--blocked", nargs="+", required=True)
    # Permisos' blocks for agent.disabled_toolsets (all surfaces); none: Iris removes its own.
    parser.add_argument("--permission-blocks", nargs="*", default=[])
    # Only Nous' hosted connectors (before the gateway and Wake start); --blocked is not used.
    parser.add_argument("--connectors-only", action="store_true")
    args = parser.parse_args()
    global _engine_root
    _engine_root = Path(args.hermes_root).resolve()
    sys.path.insert(0, str(_engine_root))
    try:  # before the run: the ledger is one of the files the run's verification hashes
        prepare_provider_entries(Path(os.environ["HERMES_HOME"]).resolve())
    except Exception:
        pass
    try:
        payload = (connectors_only(args.permission_blocks) if args.connectors_only
                   else repair(args.blocked, args.permission_blocks))
    except Exception as exc:
        # Parsing errors can quote secret-bearing YAML; never return their text.
        payload = {"ok": False, "why": type(exc).__name__}
    try:  # what Core tells the person about retired Gemini models (core/retired_models.py)
        payload["retired_models"] = retired_models_report(Path(os.environ["HERMES_HOME"]).resolve())
    except Exception:
        pass
    print("IRIS_API_TOOLS=" + json.dumps(payload))
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
