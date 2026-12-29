"""Install first-party IRIS OS skills into Hermes' active profile.

The repository copy is source material; Hermes discovers local skills only
under ``<HERMES_HOME>/skills``.  This module performs an atomic, bounded sync
without overwriting a foreign skill that happens to use the same directory. Every skill it keeps
is locked in the engine (``core.engine_skill_lock``), so the engine's own review never rewrites it.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import re
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.engine_skill_lock import set_skill_locks
from core.workspace_sync import get_hermes_home

_SKILL_NAME = "iris-os"
APP_BUILDER_SKILL = "iris-app-builder"
APP_TEMPLATE_FILES = ("app.json", "ui/main.js", "ui/style.css", "ui/widget.js")
# Every file a complete iris-os bundle has: the scripts the turn contexts tell the model to run
# from the installed copy (core.websocket_server._iris_skill_script) and the action contracts.
_IRIS_SKILL_REQUIRED = (
    "SKILL.md",
    "scripts/control_player.py",
    "scripts/app_action.py",
    "scripts/visual_request.py",
    "scripts/background_task.py",
    "scripts/desktop_action.py",
    "scripts/install_request.py",
    "references/action-contracts.md",
)
_MANAGED_MARKER = ".iris-managed.json"
_MAX_BUNDLE_BYTES = 1_048_576
_VERSION_LINE = re.compile(r"^version:\s*[\"']?([0-9A-Za-z.+-]{1,32})", re.MULTILINE)
# Result of the sync Core ran at its start (sync_iris_skill_at_start), for diagnostics.
_start_sync: dict[str, Any] | None = None


def _source_candidates(name: str = _SKILL_NAME) -> list[Path]:
    candidates = [
        Path(__file__).resolve().parents[1] / ".hermes" / "skills" / name,
        Path(sys.prefix) / "share" / "iris-os" / "hermes-skills" / name,
    ]
    try:
        distribution = importlib.metadata.distribution("iris-os")
        candidates.append(Path(distribution.locate_file(
            f"share/iris-os/hermes-skills/{name}"
        )))
    except importlib.metadata.PackageNotFoundError:
        pass
    return candidates


def bundled_iris_skill_source() -> Path | None:
    """Return a complete bundled skill, preferring the editable checkout."""
    for candidate in _source_candidates():
        if all((candidate / name).is_file() for name in _IRIS_SKILL_REQUIRED):
            return candidate
    return None


def bundled_app_builder_source() -> Path | None:
    for candidate in _source_candidates(APP_BUILDER_SKILL):
        if (candidate / "SKILL.md").is_file() and all(
            (candidate / "template" / name).is_file() for name in APP_TEMPLATE_FILES
        ):
            return candidate
    return None


def _bundle_files(root: Path) -> list[Path]:
    files: list[Path] = []
    total = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("La skill incluida no puede contener enlaces simbólicos.")
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        total += path.stat().st_size
        if total > _MAX_BUNDLE_BYTES:
            raise ValueError("La skill incluida supera el tamaño permitido.")
        files.append(path)
    return files


def _bundle_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in _bundle_files(root):
        relative = path.relative_to(root).as_posix()
        if relative == _MANAGED_MARKER:
            continue
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _is_first_party_destination(destination: Path, name: str) -> bool:
    if (destination / _MANAGED_MARKER).is_file():
        return True
    if name != _SKILL_NAME:
        return False
    try:
        skill_text = (destination / "SKILL.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    return "name: iris-os" in skill_text and "author: IRIS OS Contributors" in skill_text


def installed_iris_skill_dir(*, hermes_home: Path | None = None) -> Path:
    """Where Hermes runs IRIS' skill from; turn contexts name its scripts by this path."""
    home = Path(hermes_home) if hermes_home is not None else get_hermes_home()
    return home / "skills" / _SKILL_NAME


def sync_iris_skill_to_hermes(*, hermes_home: Path | None = None) -> dict[str, Any]:
    """Install or update IRIS' skill and return a UI-friendly result."""
    return _sync_skill(bundled_iris_skill_source(), installed_iris_skill_dir(hermes_home=hermes_home))


def sync_iris_skill_at_start(*, hermes_home: Path | None = None) -> dict[str, Any]:
    """Core's start: bring the iris-os skill in Hermes' profile up to this IRIS OS version.

    Only the wizard used to install it, so an update without a wizard pass kept the old copy and
    the turn contexts named scripts the profile did not have (QA32 ran with 0.6.1 of 2026-11-05).
    Same policy as the wizard's sync: atomic replace, marker, nothing written when current, and a
    foreign skill of that name is kept. A profile that does not exist yet is left alone (the
    wizard creates it). Never raises; the result stays available to diagnostics.
    """
    try:
        home = Path(hermes_home) if hermes_home is not None else get_hermes_home()
        if home.is_dir():
            result = sync_iris_skill_to_hermes(hermes_home=home)
        else:
            result = {"ok": False, "status": "skipped",
                      "detail": "El perfil del motor de IA todavía no existe."}
    except Exception as exc:  # a failed sync must never stop Core's start
        result = {"ok": False, "status": "error",
                  "detail": f"No se pudo actualizar la skill iris-os: {_safe_error(exc)}"}
    record_start_sync(result)
    return result


def record_start_sync(result: dict[str, Any]) -> None:
    """Keep what Core's start did with the iris-os skill (status and text only, no paths)."""
    global _start_sync
    _start_sync = {
        "ok": bool(result.get("ok")),
        "status": str(result.get("status") or ""),
        "detail": str(result.get("detail") or ""),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


def last_start_sync() -> dict[str, Any] | None:
    return dict(_start_sync) if _start_sync is not None else None


def inspect_iris_skill(*, hermes_home: Path | None = None) -> dict[str, Any]:
    """Read-only state of the iris-os skill in Hermes' profile, for diagnostics.

    ``state`` is current, stale (a copy IRIS OS manages with other content), missing, conflict (a
    folder IRIS OS did not install), unavailable (this installation has no complete bundle),
    no_profile or unreadable. Writes nothing and returns no paths.
    """
    source = bundled_iris_skill_source()
    found: dict[str, Any] = {
        "state": "unavailable",
        "installed_version": "",
        "bundled_version": _skill_version(source / "SKILL.md") if source is not None else "",
    }
    if source is None:
        return found
    try:
        destination = installed_iris_skill_dir(hermes_home=hermes_home)
        if not destination.parent.parent.is_dir():
            found["state"] = "no_profile"
        elif not destination.exists():
            found["state"] = "missing"
        else:
            found["installed_version"] = _skill_version(destination / "SKILL.md")
            if not _is_first_party_destination(destination, _SKILL_NAME):
                found["state"] = "conflict"
            elif destination.is_dir() and _bundle_digest(destination) == _bundle_digest(source):
                found["state"] = "current"
            else:
                found["state"] = "stale"
    except (OSError, ValueError) as exc:
        found.update(state="unreadable", detail=_safe_error(exc))
    return found


def request_prompt_refresh() -> dict[str, Any]:
    """Ask Hermes to rebuild the stored system prompt of its open conversations, once.

    Hermes replays a continuing session's stored prompt verbatim (provider prefix cache), so a
    skill installed or changed after the session started stays out of that session's skill index
    until a new session. ``hermes sessions refresh-prompts`` (Hermes 0.23) records a refresh epoch
    in the profile's state.db: it works with the gateway running, keeps history and session ids,
    and each session rebuilds its prompt on its next turn (one prompt-cache miss). Neither the
    gateway nor its agent cache needs a restart: warm agents adopt the epoch too, and skill files
    (skill_view, the scripts) are read from disk on every use.
    """
    from core.hermes_runtime import run_hermes_cli

    result = run_hermes_cli(["sessions", "refresh-prompts", "--json"], timeout=60)
    if result.get("success"):
        return {"ok": True, "status": "requested",
                "detail": "Las conversaciones abiertas verán la skill actualizada en su próximo turno."}
    return {"ok": False, "status": "failed",
            "detail": "El motor de IA no aceptó refrescar sus conversaciones; las nuevas ya verán la skill."}


def _skill_version(skill_md: Path) -> str:
    try:
        head = skill_md.read_bytes()[:4096].decode("utf-8", "replace")
    except OSError:
        return ""
    match = _VERSION_LINE.search(head)
    return match.group(1) if match else ""


def _safe_error(exc: BaseException) -> str:
    """Error text for logs and diagnostics, without the file paths an OSError carries."""
    if isinstance(exc, OSError):
        return exc.strerror or type(exc).__name__
    return str(exc) or type(exc).__name__


def sync_app_builder_to_hermes(*, hermes_home: Path | None = None) -> dict[str, Any]:
    home = Path(hermes_home) if hermes_home is not None else get_hermes_home()
    if not home.is_dir():
        return {"ok": False, "status": "unavailable", "detail": "El perfil del motor de IA no existe."}
    return _sync_skill(bundled_app_builder_source(), home / "skills" / APP_BUILDER_SKILL)


def sync_generated_skill(files: dict[str, str], destination: Path) -> dict[str, Any]:
    """Install a skill IRIS OS generates (``{relative path: text}``) like a bundled one.

    Same policy as the bundled skills: atomic replace, ``.iris-managed.json`` marker, nothing
    written when the content is current, and a foreign skill of that name is never overwritten.
    """
    import tempfile

    with tempfile.TemporaryDirectory(prefix="iris-generated-skill-") as scratch:
        source = Path(scratch) / destination.name
        for relative, text in files.items():
            parts = relative.split("/") if isinstance(relative, str) else [""]
            if (not isinstance(relative, str) or not isinstance(text, str) or "\\" in relative or ":" in relative
                    or any(part in ("", ".", "..") for part in parts) or parts[0] == _MANAGED_MARKER):
                raise ValueError("Ruta no válida en una skill generada.")
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8"))
        return _sync_skill(source, destination)


def _sync_skill(source: Path | None, destination: Path) -> dict[str, Any]:
    name = destination.name
    if source is None:
        return {
            "ok": False,
            "status": "unavailable",
            "detail": "La skill incluida no está disponible.",
        }

    skills_root = destination.parent
    source_digest = _bundle_digest(source)

    if destination.exists() and not _is_first_party_destination(destination, name):
        return {
            "ok": False,
            "status": "conflict",
            "detail": f"Ya existe una skill {name} no administrada.",
        }
    if destination.is_dir() and _bundle_digest(destination) == source_digest:
        set_skill_locks(skills_root, [name])
        return {"ok": True, "status": "current", "detail": f"La skill {name} ya está actualizada."}

    skills_root.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    staged = skills_root / f".{name}.staged-{token}"
    backup = skills_root / f".{name}.backup-{token}"
    try:
        staged.mkdir()
        for source_file in _bundle_files(source):
            relative = source_file.relative_to(source)
            target = staged / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, target)
        (staged / _MANAGED_MARKER).write_text(
            json.dumps({"name": name, "digest": source_digest}, indent=2) + "\n",
            encoding="utf-8",
        )
        if destination.exists():
            destination.replace(backup)
        staged.replace(destination)
        if backup.exists():
            shutil.rmtree(backup)
    except Exception:
        if not destination.exists() and backup.exists():
            backup.replace(destination)
        raise
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)
        if backup.exists() and destination.exists():
            shutil.rmtree(backup, ignore_errors=True)

    set_skill_locks(skills_root, [name])
    return {"ok": True, "status": "installed", "detail": f"Skill {name} instalada para Iris."}


__all__ = [
    "bundled_iris_skill_source", "installed_iris_skill_dir", "sync_iris_skill_to_hermes",
    "sync_iris_skill_at_start", "record_start_sync", "last_start_sync", "inspect_iris_skill",
    "request_prompt_refresh",
    "bundled_app_builder_source", "sync_app_builder_to_hermes", "sync_generated_skill",
]


if __name__ == "__main__":
    print(json.dumps(sync_iris_skill_to_hermes(), ensure_ascii=False))
