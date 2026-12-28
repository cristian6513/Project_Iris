"""``capability_permissions.json`` is never read as «everything back to the factory» by mistake.

A damaged file used to count as an empty one: what the person had blocked was allowed again, without
a word, and the next event written to it erased their choices for good (2026-12-23). So did a file an
antivirus held for a moment. Now those cases are told apart:

- It does not exist and there is no copy: a new profile, with the factory values.
- It cannot be read right now: IRIS tries again for a moment, then answers with the last good copy (or
  with caution) and writes nothing over the file.
- It is damaged, or it disappeared and there is a copy: the damaged bytes are kept beside it as
  ``capability_permissions-danado-<date>.json``, the last good copy takes its place, and the person is
  told once in the Bandeja. Without a good copy every permission goes to «Preguntar», or to «Bloquear»
  where nothing can ask, until the person looks at Permisos.

``capability_permissions-copia.json`` holds the choices only, never the activity log, and is written
before the file it protects: a power cut can catch one of them, not both.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("IRIS.permissions")
NOTICE_KIND = "damaged-permissions"
UNREADABLE = ("Otro programa está usando el archivo donde IRIS guarda tus permisos y ahora no se pueden cambiar. "
              "Espera unos segundos y vuelve a intentarlo.")
REVIEW = ("El archivo de tus permisos se dañó y no había una copia sana. Por prudencia, IRIS te pregunta antes "
          "donde se puede preguntar y bloquea lo demás. Elige lo que quieras, o «Equilibrado» para volver a los "
          "valores de fábrica.")
_WAITS = (0.05, 0.1, 0.15)  # an antivirus or a sync tool lets go in less than this
_REST = 5.0  # a permission is asked for very often: see rest()

_busy_until: dict[Path, float] = {}
_untold: dict[Path, list[dict[str, str]]] = {}
_untold_lock = threading.Lock()


class DamagedPermissions(ValueError):
    """The file is not IRIS' list of permissions."""


class PermissionsUnavailable(OSError):
    """The file cannot be read now, so nothing may be written over it; the text is for the person."""

    def __init__(self) -> None:
        super().__init__(UNREADABLE)


def copy_of(path: Path) -> Path:
    return path.with_name(f"{path.stem}-copia{path.suffix}")


def parse(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("policies"), dict):
        raise DamagedPermissions("not a list of permissions")
    return data


def rest(path: Path) -> None:
    """After waiting in vain, answer at once for a while instead of waiting at every question."""
    _busy_until[path] = time.monotonic() + _REST


def _bytes(path: Path) -> bytes:
    waits = iter(() if time.monotonic() < _busy_until.get(path, 0.0) else _WAITS)
    while True:
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise
        except OSError as exc:
            if path.is_dir():
                raise DamagedPermissions("a folder took its place") from exc
            wait = next(waits, None)
            if wait is None:
                rest(path)
                raise
            time.sleep(wait)


def read(path: Path) -> dict[str, Any]:
    """The saved document. Raises FileNotFoundError, OSError (busy) or DamagedPermissions."""
    try:
        return parse(_bytes(path))
    except DamagedPermissions:
        if time.monotonic() < _busy_until.get(path, 0.0) or path.is_dir():
            raise
    time.sleep(0.1)  # an editor may be half way through saving it
    return parse(_bytes(path))


def read_copy(path: Path) -> dict[str, Any] | None:
    """The last good copy; None when there is none that can be used."""
    try:
        return parse(copy_of(path).read_bytes())
    except (OSError, DamagedPermissions):
        return None


def write(path: Path, document: dict[str, Any]) -> None:
    """Replace ``path`` in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(json.dumps(document, ensure_ascii=False, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        for wait in (*_WAITS, None):
            try:
                os.replace(temp_path, path)
                break
            except PermissionError as exc:  # another program holds the old one for a moment
                if wait is None:
                    raise PermissionsUnavailable() from exc
                time.sleep(wait)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink(missing_ok=True)


def protect(path: Path, document: dict[str, Any]) -> None:
    """Bring the copy up to date with the choices of ``document``; written only when they changed."""
    choices = {**document, "audit": []}
    if read_copy(path) == choices:
        return
    try:
        write(copy_of(path), choices)
    except OSError as exc:
        logger.warning("The copy of the permissions was not updated (%s)", type(exc).__name__)


def set_aside(path: Path) -> str:
    """Keep the damaged file beside the good one and give its new name; raises OSError when it cannot.

    The file itself stays until its replacement is written, so that there is never a moment without
    one, which would read as a new profile. Only a folder with its name has to move.
    """
    raw = b"" if path.is_dir() else path.read_bytes()
    for kept in path.parent.glob(f"{path.stem}-danado-*{path.suffix}"):  # kept by an attempt that could not finish
        if kept.is_file() and not path.is_dir() and kept.stat().st_size == len(raw) and kept.read_bytes() == raw:
            return kept.name
    name = datetime.now().strftime(f"{path.stem}-danado-%Y-%m-%d_%H-%M-%S")
    target, extra = path.with_name(f"{name}{path.suffix}"), 1
    while target.exists():
        extra += 1
        target = path.with_name(f"{name}-{extra}{path.suffix}")
    if path.is_dir():
        os.replace(path, target)
    else:
        with target.open("xb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    logger.warning("The permissions file was damaged; IRIS kept it as %s", target.name)
    return target.name


def recovered(path: Path, *, kept: str, cautious: bool) -> None:
    """Note a recovery to be told by ``tell``."""
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    fact = {"key": f"permissions:{kept}:{stamp}", "topic": f"{'cautious' if cautious else 'copy'}|{kept}|{stamp}"}
    with _untold_lock:
        _untold.setdefault(path.parent, []).append(fact)


def notice_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    how, _, rest = str(facts[-1]["topic"]).partition("|")
    kept = rest.partition("|")[0]
    where = (f" El archivo dañado quedó como «{kept}», en la carpeta de datos de IRIS." if kept else "")
    if how == "cautious":
        return ("Revisa tus permisos", (
            "IRIS no pudo leer el archivo donde guarda tus permisos y no tenía una copia sana. Para no permitir algo "
            "que hubieras bloqueado, eligió lo prudente: te pregunta antes donde se puede preguntar y bloquea lo que "
            "solo tiene Permitir o Bloquear, como leer y modificar archivos, la terminal, la búsqueda web o la "
            "memoria. Abre Permisos y elige lo que quieras; «Equilibrado» vuelve a los valores de fábrica." + where))
    return ("Recuperamos tus permisos", (
        "IRIS no pudo leer el archivo donde guarda tus permisos y usó la última copia sana. Lo que habías bloqueado "
        "sigue bloqueado y no tienes que hacer nada. Si quieres comprobarlo, abre Permisos." + where))


def tell(home: Path) -> None:
    """One Bandeja notice for each recovery; call it without holding the permissions' lock."""
    if home not in _untold:
        return
    with _untold_lock:
        news = _untold.pop(home, [])
    if not news:
        return
    try:
        from core.system_notices import FILE_NAME, SystemNoticeStore

        SystemNoticeStore(home / FILE_NAME).post(kind=NOTICE_KIND, facts=news, render=notice_text)
    except Exception as exc:
        with _untold_lock:  # the next look at the permissions tries again
            _untold.setdefault(home, [])[:0] = news
        logger.warning("The damaged permissions notice was not recorded (%s)", type(exc).__name__)
