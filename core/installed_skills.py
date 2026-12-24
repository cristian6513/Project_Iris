"""AI skills the person installed before IRIS stopped using skills.sh and ClawHub.

Two cases, told once in the Bandeja when Core starts and shown on the skills screens for as long as
the skill's folder exists: a revoked skill (named by researchers in a campaign that steals
passwords), and one that merely came from a site IRIS no longer searches.

Reads the engine's record of installed skills (``skills/.hub/lock.json``) of each engine profile.
Never uses the network and never deletes: a missing or damaged record means nothing to tell.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from core import skill_policy
from core.system_notices import FILE_NAME, TEXT_CHARS, TITLE_CHARS, SystemNoticeStore

logger = logging.getLogger("IRIS.installed_skills")
REVOKED, UNSEARCHED = "revoked-skill", "unsearched-skill"


def _facts() -> dict[str, list[dict[str, Any]]]:
    """What there is to tell of each kind; a skill of both is only told as revoked."""
    from core.workspace_sync import get_hermes_home

    home = Path(get_hermes_home())
    try:
        profiles = sorted(path for path in (home / "profiles").iterdir() if path.is_dir())
    except OSError:
        profiles = []
    found: dict[str, list[dict[str, Any]]] = {REVOKED: [], UNSEARCHED: []}
    for profile in (home, *profiles):
        for install in skill_policy.blocked_installs(profile / "skills"):
            if not install.folder.is_dir():  # removed by hand: the record still names it
                continue
            kind = REVOKED if install.repository else UNSEARCHED
            case = f"{kind}:{install.repository or install.registry}:{install.name}"
            found[kind].append({"key": case, "topic": case, "name": " ".join(install.name.split())[:60],
                                "repository": install.repository, "folder": str(install.folder),
                                "skills": str(profile / "skills")})
    return found


def _engine_refuses() -> bool:
    """Whether the engine in use has IRIS' patch, so a revoked skill no longer loads."""
    from core.hermes_runtime import get_hermes_repo

    return (Path(get_hermes_repo()) / "tools" / "skill_policy.py").is_file()


def _listed(rows: list[str], room: int, joiner: str) -> str:
    """As many rows as fit in *room* characters, at least one, and how many were left out."""
    shown = rows[:1]
    for row in rows[1:]:
        if len(joiner.join([*shown, row])) > room:
            break
        shown.append(row)
    if more := len(rows) - len(shown):
        return joiner.join(shown) + (f" y {more} más" if joiner == ", " else f"{joiner}y {more} más")
    return " y ".join([joiner.join(shown[:-1]), shown[-1]]) if joiner == ", " and len(shown) > 1 else joiner.join(shown)


def revoked_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    one = len(facts) == 1
    names = _listed([f"«{fact['name']}» ({fact['repository']})" for fact in facts], 220, ", ")
    if _engine_refuses():
        now = f"IRIS ya no {'la' if one else 'las'} carga, y no ha borrado nada."
    else:
        now = (f"IRIS no ha borrado nada, y tu versión del motor de IA todavía puede {'cargarla' if one else 'cargarlas'}: "
               f"{'quítala' if one else 'quítalas'} cuanto antes.")
    # What to do comes before the folders: the Bandeja's preview cuts the end of a long text.
    head = (f"{'Tienes instalada la habilidad' if one else 'Tienes instaladas las habilidades'} {names}. Investigadores "
            f"de seguridad señalaron {'su origen' if one else 'sus orígenes'} por robar contraseñas. {now}\n\n"
            f"Si llegaste a {'usarla' if one else 'usarlas'}, cambia tus contraseñas y claves desde otro equipo: este "
            f"podría no ser seguro.\n\nPara {'quitarla' if one else 'quitarlas'}, borra "
            f"{'esta carpeta' if one else 'estas carpetas'}:\n")
    folders = _listed([fact["folder"] for fact in facts], TEXT_CHARS - len(head) - 20, "\n")
    title = f"Habilidad peligrosa: {facts[0]['name']}" if one else f"Tienes {len(facts)} habilidades peligrosas"
    return title[:TITLE_CHARS], head + folders


def unsearched_text(facts: list[dict[str, Any]]) -> tuple[str, str]:
    one = len(facts) == 1
    names = _listed([f"«{fact['name']}»" for fact in facts], 400, ", ")
    return ("Una habilidad ya no se actualizará" if one else "Algunas habilidades ya no se actualizarán", (
        f"IRIS dejó de usar skills.sh y ClawHub porque no revisan lo que publican. {names} "
        f"{'viene' if one else 'vienen'} de ahí: {'sigue' if one else 'siguen'} funcionando, pero no "
        f"{'recibirá' if one else 'recibirán'} actualizaciones. Si {'la' if one else 'las'} conoces, no tienes que hacer "
        + (f"nada; si no, borra su carpeta:\n{facts[0]['folder']}" if one
           else f"nada; si alguna no te suena, borra su carpeta dentro de:\n{facts[0]['skills']}")))


_TEXTS = {REVOKED: revoked_text, UNSEARCHED: unsearched_text}


def notices() -> list[dict[str, Any]]:
    """The notices for the skills screens: what is installed now, told in the Bandeja already or not."""
    try:
        shown = []
        for kind, facts in _facts().items():
            if facts:
                title, text = _TEXTS[kind](facts)
                shown.append({"kind": kind, "title": title, "text": text,
                              "folder": facts[0]["folder"] if kind == REVOKED and len(facts) == 1 else ""})
        return shown
    except Exception as exc:
        logger.warning("The installed skills could not be checked (%s)", type(exc).__name__)
        return []


def tell(home: Path) -> None:
    """One Bandeja notice for each case never told; called by Core when it starts."""
    try:
        store, found = SystemNoticeStore(Path(home) / FILE_NAME), _facts()
        for kind in (UNSEARCHED, REVOKED):  # the Bandeja shows the last one first
            if found[kind]:
                store.post(kind=kind, facts=found[kind], render=_TEXTS[kind])
    except Exception as exc:
        logger.warning("The installed skills notice was not recorded (%s)", type(exc).__name__)
