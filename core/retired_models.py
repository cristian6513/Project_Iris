"""Gemini models Google retired: IRIS' side of the switch to Gemini 3.8 Flash, and its one notice.

Google retired the Gemini 2.5 chat models on 2026-12-01 (2.0 and 1.5 earlier): a place that still
names one gets no answer. The owner approved (2026-12-09) moving such places to Gemini 3.8 Flash
and telling the person once.

* The engine's ``config.yaml`` (main model, fallbacks, delegation, auxiliary tasks such as the
  vision assistant, cron, MoA presets) is switched by ``keep_supported_gemini`` in
  ``core/hermes_api_tools_worker.py``, in the engine's Python, before the gateway, Wake and every
  verified turn. Its answer (``retired_models``) is handled here: ``apply_engine_report``.
* The replacements the engine's own catalog verified are kept in ``retired_models.json`` (IRIS
  profile). A conversation with its own model (``core.model_selection``) is switched with them when
  its next turn is planned, and the selector's visible list (``model_selector_visible.json``) here.
  A router whose catalog does not list the new id is left alone (and logged).
* Every switch has a key; ``core.system_notices`` tells each key once, in one Bandeja notice.

Same id rule as the worker: ``gemini-1.5``/``2.0``/``2.5`` ``pro``/``flash`` and their variants
(``-lite``, ``-8b``, dated or preview suffixes), with an optional ``models/``, ``gemini/`` or
``google/`` prefix; speech, image and Live API ids are never switched. A place IRIS switched once
is never switched again: what the person chooses there later stays.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from core.file_lock import interprocess_file_lock

logger = logging.getLogger(__name__)

REPLACEMENT = "gemini-3.8-flash"
REPLACEMENT_NAME = "Gemini 3.8 Flash"
NOTICE_KIND = "retired-model"
RECORD_NAME = "retired_models.json"
RECORD_SCHEMA = "iris.retired-models/v1"
LOCK_NAME = ".retired_models.lock"
_RETIRED = re.compile(r"gemini-(1\.5|2\.0|2\.5)-(pro|flash)((?:-[a-z0-9]+)*)")  # as the worker's
_NOT_CHAT = ("tts", "audio", "image", "live", "embedding")
_PREFIXES = ("models/", "gemini/", "google/")
_SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/+-]{0,199}")
_cache: dict[str, Any] = {"key": None, "replacements": {}}
_cache_lock = threading.Lock()


def retired_gemini(model: object) -> tuple[str, str] | None:
    """``(prefix, bare id)`` of a retired Gemini chat model id, or None (the worker's rule)."""
    if not isinstance(model, str):
        return None
    text, prefix = model.strip(), ""
    for _ in range(2):
        head = next((item for item in _PREFIXES if text.lower().startswith(item)), "")
        if not head:
            break
        prefix, text = prefix + head, text[len(head):]
    bare = text.lower()
    if not _RETIRED.fullmatch(bare) or any(word in bare for word in _NOT_CHAT):
        return None
    return prefix, bare


def display_name(model: object) -> str:
    """«Gemini 2.5 Flash», «Gemini 2.0 Flash-Lite», «Gemini 1.5 Flash-8B»: the family, without dates."""
    found = retired_gemini(model)
    if found is None:
        return str(model or "").strip()[:80]
    match = _RETIRED.fullmatch(found[1])
    version, variant, rest = match.group(1), match.group(2).capitalize(), match.group(3)
    if rest.startswith("-lite"):
        variant += "-Lite"
    elif rest.startswith("-8b"):
        variant += "-8B"
    return f"Gemini {version} {variant}"


def notice_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    """The notice's title and text, naming every old model it tells (owner's wording, 2026-12-09)."""
    names: list[str] = []
    for fact in facts:
        name = display_name(fact.get("from"))
        if name and name not in names:
            names.append(name)
    if len(names) <= 1:
        old = names[0] if names else "el modelo anterior"
        return ("Modelo de IA actualizado",
                f"Cambié tu modelo a {REPLACEMENT_NAME} porque Google retiró el anterior ({old}).")
    listed = ", ".join(names[:-1]) + " y " + names[-1]
    return ("Modelos de IA actualizados",
            f"Cambié tus modelos a {REPLACEMENT_NAME} porque Google retiró los anteriores ({listed}).")


# ── The record: replacements the engine verified, and what IRIS switched on its side ──


def _record_path() -> Path:
    from core.config import get_iris_home

    return Path(get_iris_home()) / RECORD_NAME


def _read_record(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) and data.get("schema") == RECORD_SCHEMA else {}
    replacements = data.get("replacements") if isinstance(data.get("replacements"), dict) else {}
    visible = data.get("visible") if isinstance(data.get("visible"), dict) else {}
    return {"schema": RECORD_SCHEMA, "replacements": _clean_replacements(replacements),
            "visible": {key: value for key, value in visible.items() if isinstance(key, str) and isinstance(value, str)}}


def _write_record(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _clean_replacements(raw: Any) -> dict[str, dict[str, str]]:
    """``{provider: {id prefix: replacement}}`` as the worker reports it, with only safe strings."""
    clean: dict[str, dict[str, str]] = {}
    for provider, forms in (raw.items() if isinstance(raw, dict) else ()):
        if not isinstance(provider, str) or not _SAFE.fullmatch(provider) or not isinstance(forms, dict):
            continue
        kept = {prefix: target for prefix, target in forms.items()
                if prefix in ("", *_PREFIXES) and isinstance(target, str) and _SAFE.fullmatch(target)
                and target.lower().endswith(REPLACEMENT)}
        if kept:
            clean[provider.lower()] = kept
    return clean


def known_replacements() -> dict[str, dict[str, str]]:
    """The replacements the engine last verified (read again only when the record changes)."""
    path = _record_path()
    try:
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return {}
    with _cache_lock:
        if _cache["key"] != key:
            _cache["key"], _cache["replacements"] = key, _read_record(path)["replacements"]
        return _cache["replacements"]


def replacement_for(provider: object, model: object,
                    replacements: dict[str, dict[str, str]] | None = None) -> str | None:
    """Gemini 3.8 Flash in the form the engine verified for ``provider``, for a retired ``model``."""
    found = retired_gemini(model)
    name = str(provider or "").strip().lower()
    if found is None or not name:
        return None
    forms = (known_replacements() if replacements is None else replacements).get(name) or {}
    return forms.get(found[0].lower())


# ── What IRIS switches on its side ──


def switch_visible_models(replacements: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    """Switch the retired models of the selector's visible list; the switches made now."""
    from core.model_selection import SelectorVisibilityStore

    path = _record_path()
    with interprocess_file_lock(path.with_name(LOCK_NAME)):
        store = SelectorVisibilityStore()
        models = store.load()
        if not models:
            return []
        record = _read_record(path)
        done, kept, switches = record["visible"], [], []
        for row in models:
            key = f"{row['provider'].lower()}|{row['model']}"
            target = replacement_for(row["provider"], row["model"], replacements)
            if target and key not in done:
                switches.append({"key": f"visible:{key}", "from": row["model"], "to": target,
                                 "provider": row["provider"], "place": "selector"})
                done[key] = target
                row = {"provider": row["provider"], "model": target}
            if row not in kept:
                kept.append(row)
        if switches:
            store.save(kept)
            _write_record(path, record)
        return switches


def _store_replacements(replacements: dict[str, dict[str, str]]) -> None:
    path = _record_path()
    with interprocess_file_lock(path.with_name(LOCK_NAME)):
        record = _read_record(path)
        if record["replacements"] != replacements:
            record["replacements"] = replacements
            _write_record(path, record)


def tell(switches: list[dict[str, str]]) -> dict[str, Any] | None:
    """One Bandeja notice for the switches never told (``key`` and ``from`` each).

    The notice names the old model; a switch of a model already named (another place, the same
    «Gemini 2.5 Flash») is remembered without a second notice.
    """
    facts = [{"key": row["key"], "topic": display_name(row.get("from")), "from": str(row.get("from") or ""),
              "to": str(row.get("to") or REPLACEMENT)} for row in switches if row.get("key")]
    if not facts:
        return None
    from core.system_notices import SystemNoticeStore

    return SystemNoticeStore().post(kind=NOTICE_KIND, facts=facts, render=notice_text)


def apply_engine_report(report: object, profile: str | None = None) -> None:
    """Handle the worker's ``retired_models``: keep its replacements, switch the visible list, tell
    the person once and log what stays. Never raises: a turn or a start never waits on it."""
    if not isinstance(report, dict):
        return
    try:
        name = str(profile or "default").strip().lower() or "default"
        replacements = _clean_replacements(report.get("replacements"))
        if replacements:
            _store_replacements(replacements)
        switches = []
        for row in report.get("switched") or []:
            if isinstance(row, dict) and all(isinstance(row.get(key), str) for key in ("place", "from", "to")):
                switches.append({**row, "key": f"config:{name}:{row['place']}:{row['from']}"})
        switches += switch_visible_models(replacements) if replacements else []
        for row in (report.get("left") or [])[:32]:
            if isinstance(row, dict):
                logger.info("Retired Gemini model kept at %s (%s, provider %s): no verified replacement, a managed "
                            "key, or the person's own choice", str(row.get("place"))[:80],
                            str(row.get("model"))[:120], str(row.get("provider"))[:60])
        if tell(switches):
            logger.info("Retired Gemini models moved to %s: %s", REPLACEMENT,
                        ", ".join(f"{row['place']}={row['from']}" for row in switches)[:600])
    except Exception:
        logger.warning("Retired Gemini models: the switch notice was not recorded", exc_info=True)


def conversation_switch(selection: dict[str, str], entry: dict[str, Any]) -> str | None:
    """The model a conversation locked to a retired Gemini model moves to, or None.

    None too when IRIS already switched this conversation once (``retired_switch`` in its entry):
    the person chose its model again since.
    """
    if isinstance(entry.get("retired_switch"), dict):
        return None
    return replacement_for(selection.get("provider"), selection.get("model"))
