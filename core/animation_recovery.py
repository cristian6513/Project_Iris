"""A damaged personal animation library never keeps IRIS from opening; the person is told once.

A power cut, a full disk, an antivirus or a cleaned folder can leave ``animations/manifest.json`` cut,
or a clip missing. The start refused such a library and IRIS never opened again (2026-12-22). Now the
healthy clips stay, the damaged list is kept beside it as ``manifest-danado-<date>.json``, a damaged
clip as ``<file>.danado``, and the Bandeja names what was lost. Nothing is deleted, and a library
written by a newer IRIS is left alone.

``migrations/animations-v1/journal.json`` can be damaged the same way, and it stopped IRIS too
(2026-12-23). It is kept as ``journal-danado-<date>.json``. When the library says the migration was
finished and the backups prove which one it was, the same journal is written again; otherwise the
migration runs again from the start, so one that was left half way is never taken for finished.
"""

from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from core import profile_migration
from core.animation_library import checked_bytes
from core.animation_store import (
    MANAGED_FILENAME,
    AnimationStoreError,
    _json_document,
    _replace,
    _store_lock,
    read_animation_manifest,
)
from core.profile_migration import (
    MIGRATION_VERSION,
    _atomic,
    _digest,
    _journal,
    _json_bytes,
    _raw_manifest,
    _read_journal,
    _verify_backups,
)

logger = logging.getLogger("IRIS.animations")
NOTICE_KIND = "damaged-animations"
JOURNAL_NOTICE_KIND = "damaged-animation-journal"
_JOURNAL_COPY = re.compile(r"journal-danado-(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-\d{2}(?:-\d+)?\.json")
_repairs: list[dict[str, str]] = []  # done in this start, told once Core has its Bandeja


def _healthy(user: Path, filename: Any) -> bool:
    if not isinstance(filename, str) or not MANAGED_FILENAME.fullmatch(filename):
        return False
    try:
        return _digest(checked_bytes(user, filename)) == filename.rsplit(".", 2)[1]
    except (FileNotFoundError, ValueError, AnimationStoreError):
        return False
    except OSError:
        return True  # held by an antivirus or another program right now: that is not damage


def _found(user: Path) -> dict[str, str]:
    """The newest healthy version of each clip in the folder: its name and digest are in the filename."""
    files = [path for path in user.iterdir() if path.is_file() and MANAGED_FILENAME.fullmatch(path.name)]
    files.sort(key=lambda path: path.stat().st_mtime_ns)
    return {path.name.split(".", 1)[0]: path.name for path in files if _healthy(user, path.name)}


def _beside(path: Path, stamp: str) -> Path:
    target, extra = path.with_name(f"{path.stem}-danado-{stamp}{path.suffix}"), 1
    while target.exists():
        extra += 1
        target = path.with_name(f"{path.stem}-danado-{stamp}-{extra}{path.suffix}")
    return target


def repair(user: Path) -> bool:
    """Leave a valid personal library with what is still healthy; False when it is not ours to touch."""
    user, stamp = Path(user).absolute(), datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    root, manifest = user.parent / "migrations" / "animations-v1", user / "manifest.json"
    user.mkdir(parents=True, exist_ok=True)
    with _store_lock(user, 5.0):
        state = _read_journal(root)
        if state is not None and state["phase"] not in {"complete", "restored"}:
            return False  # an unfinished migration has its own recovery
        try:
            data = _json_document(read_animation_manifest(manifest))
        except (FileNotFoundError, ValueError, RecursionError):
            data = {}
        schema = data.get("schema_version", 1)
        if type(schema) is int and schema > 1:
            return False
        listed = data.get("clips")
        if isinstance(listed, dict) and schema == 1:
            clips = {name: filename for name, filename in listed.items() if name and _healthy(user, filename)}
            document = {**data, "clips": clips}
            if type(document.get("revision", 0)) is not int or document.get("revision", 0) < 0:
                document["revision"] = 0
        else:
            listed, clips = {}, _found(user)
            document = {"clips": clips, "schema_version": 1, "revision": 1}
        document.pop("_migration", None)
        if state is not None:  # without a journal the migration that follows marks the library itself
            document["_migration"] = state["transaction"]
        lost = sorted(str(name) for name in listed if name not in clips)
        if manifest.exists():
            shutil.copyfile(manifest, _beside(manifest, stamp))
        for name in lost:  # out of the way, so that the same clip can be added again
            filename = listed[name]
            if isinstance(filename, str) and MANAGED_FILENAME.fullmatch(filename) and (user / filename).is_file():
                (user / filename).replace(user / f"{filename}.danado")
        _atomic(user, "manifest.json", _json_bytes(document))
    logger.warning("The personal animation library was damaged; kept %d clips, lost %d", len(clips), len(lost))
    # The moment is part of the topic: the Bandeja never tells the same topic twice.
    _repairs.append({"key": f"animations:{stamp}", "topic": f"{stamp}|{', '.join(lost)[:200]}"})
    return True


def _journal_damaged(path: Path) -> bool:
    """Empty, cut, zeros, another kind of file or fields that make no sense; never a newer IRIS' journal."""
    if path.is_symlink():
        return False
    if path.is_dir():
        return True
    try:
        state = _json_document(read_animation_manifest(path))
    except FileNotFoundError:
        return False
    except AnimationStoreError:
        return False  # a link or a file shared with another name: not something a power cut does
    except (ValueError, RecursionError):
        return True
    version = state.get("version")
    if type(version) is int and version > MIGRATION_VERSION:
        return False
    try:
        _read_journal(path.parent)
    except AnimationStoreError:
        return True
    return False


def _personal_document(user: Path) -> dict | None:
    """What the personal list says; None when it is missing, {} when it is damaged."""
    try:
        return _json_document(read_animation_manifest(user / "manifest.json"))
    except FileNotFoundError:
        return None
    except (ValueError, RecursionError):
        return {}


def _finished_state(root: Path, transaction: Any) -> dict | None:
    """The journal of the finished migration, from its backups; None when they do not prove it.

    The library keeps the id of the migration that published it, and that id is the digest of the
    whole plan: the backups give the same plan or they are not the ones of that migration.
    """
    if not isinstance(transaction, str):
        return None

    def files(folder: Path) -> dict[str, str]:
        names = sorted(path.name for path in folder.iterdir() if path.is_file() and not path.name.startswith(".")
                       and path.name not in {"manifest.json", "profile-format.json"})
        return {name: _digest(checked_bytes(folder, name)) for name in names}

    def digest(raw: bytes | None) -> str | None:
        return None if raw is None else _digest(raw)

    try:
        legacy, previous = root / "legacy", root / "previous"
        try:
            profile_format = read_animation_manifest(previous / "profile-format.json")
        except FileNotFoundError:
            profile_format = None
        plan = {
            "source_manifest_hash": digest(_raw_manifest(legacy)),
            "user_manifest_hash": digest(_raw_manifest(previous)),
            "profile_format_hash": digest(profile_format),
            "inventory": files(legacy),
            "user_inventory": files(previous),
        }
        if _digest(_json_bytes(plan)) != transaction:
            return None
        state = {"version": MIGRATION_VERSION, "phase": "complete", "transaction": transaction, **plan}
        _verify_backups(root, state)
        return state
    except (OSError, ValueError, AnimationStoreError):
        return None


def repair_journal(user: Path) -> bool:
    """Keep a damaged migration journal aside; False when it is healthy or not ours to touch."""
    user, stamp = Path(user).absolute(), datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    root = user.parent / "migrations" / "animations-v1"
    journal = root / "journal.json"
    if not _journal_damaged(journal):
        return False
    user.mkdir(parents=True, exist_ok=True)
    with _store_lock(user, 5.0):
        if not _journal_damaged(journal):
            return False
        document = _personal_document(user)
        schema = (document or {}).get("schema_version", 1)
        if type(schema) is int and schema > 1:
            return False
        state = _finished_state(root, (document or {}).get("_migration"))
        kept = _beside(journal, stamp)
        _replace(journal, kept)
        if state is not None:
            _journal(root, state)
        else:
            # The migration starts again and writes its own backups: these stay, under another name.
            for name in ("legacy", "previous"):
                if (root / name).is_dir():
                    _replace(root / name, _beside(root / name, stamp))
            clips = _found(user) if document is None else {}
            if clips:  # the list was lost too: with nothing to say so, the migration would start an empty one
                _atomic(user, "manifest.json", _json_bytes({"clips": clips, "schema_version": 1, "revision": 1}))
    logger.warning("The animation migration journal was damaged; IRIS kept it as %s and %s", kept.name,
                   "wrote it again" if state is not None else "starts that migration again")
    return True


def prepare(factory: Path, user: Path) -> dict:
    """The start's migration; a damaged journal or personal library is repaired once and checked again."""
    fixes = iter((repair_journal, repair))
    while True:
        try:
            return profile_migration.migrate_animation_profile(factory, user)
        except AnimationStoreError as exc:
            if exc.status_code != 409 or not any(fix(user) for fix in fixes):
                raise


def notice_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    lost = str(facts[-1].get("topic") or "").partition("|")[2]
    return ("Algunas de tus animaciones estaban dañadas", (
        "IRIS no pudo leer bien la lista de animaciones que añadiste y la rehízo para poder abrir. "
        + (f"Estas ya no se pueden usar: {lost}. Vuelve a añadirlas si las necesitas. " if lost else "")
        + "Las demás siguen ahí, y no se borró nada: lo dañado quedó en la misma carpeta."))


def journal_copies(home: Path) -> list[Path]:
    """The kept journals, oldest first."""
    try:
        return sorted(path for path in (home / "migrations" / "animations-v1").iterdir()
                      if _JOURNAL_COPY.fullmatch(path.name))
    except OSError:
        return []


def journal_notice_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    name = str(facts[-1]["topic"])
    match = _JOURNAL_COPY.fullmatch(name)
    when = f" (el {match[1][8:]}/{match[1][5:7]} a las {int(match[2])}:{match[3]})" if match else ""
    return ("Un archivo de tus animaciones estaba dañado", (
        f"IRIS no pudo leer el archivo que dice cómo están guardadas tus animaciones{when} y lo rehízo para poder "
        "abrir. Las animaciones que añadiste siguen ahí y no tienes que hacer nada. El archivo dañado quedó como "
        f"«{name}», en «migrations/animations-v1», dentro de la carpeta de datos de IRIS."))


def tell(home: Path) -> None:
    """One Bandeja notice for each repair; called by whoever opened the profile, Core or the wizard."""
    kept = journal_copies(home)
    if not _repairs and not kept:
        return
    try:
        from core.system_notices import FILE_NAME, SystemNoticeStore

        store = SystemNoticeStore(home / FILE_NAME)
        if kept:
            store.post(kind=JOURNAL_NOTICE_KIND, render=journal_notice_text,
                       facts=[{"key": f"animation-journal:{path.name}", "topic": path.name} for path in kept])
        if _repairs:
            store.post(kind=NOTICE_KIND, facts=list(_repairs), render=notice_text)
            _repairs.clear()
    except Exception as exc:
        logger.warning("The damaged animations notice was not recorded (%s)", type(exc).__name__)
