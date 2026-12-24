"""Skills IRIS and its AI engine refuse: two registries they do not use, and the revoked repositories.

One file for both sides, so the screen and the engine cannot disagree: IRIS imports it as
``core.skill_policy``, and the build copies it with ``revoked_skills.json`` into the engine's
``tools`` folder (``source_additions`` in scripts/runtime_sources.json). After editing either file,
write its new SHA-256 there; tests/test_hermes_source.py says which one is stale.

Standard library only. Nothing here uses the network, writes or deletes.

Matching follows Hermes 1.1.0 (tools/skill_revocation.py, MIT): by the repository a skill came from,
never by its name, because names are reused.
"""
from __future__ import annotations

import json
import logging
import os
import posixpath
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit

logger = logging.getLogger(__name__)

LIST_FILE = Path(__file__).with_name("revoked_skills.json")
# Neither reviews what it lists. Leaving out ClawHub is a catalogue rule, not an accusation.
REGISTRIES = {"skills-sh": "skills.sh", "clawhub": "ClawHub"}
_REGISTRY_NAMES = {
    **dict.fromkeys(("skills-sh", "skills.sh", "skils-sh", "skils.sh"), "skills-sh"),
    **dict.fromkeys(("clawhub", "clawhub.ai"), "clawhub"),
}
_SKILLS_SH_PREFIXES = tuple(f"{name}/" for name, registry in _REGISTRY_NAMES.items() if registry == "skills-sh")
# In these identifiers the second part is a category, a slug or a site, not a repository.
_NOT_A_REPOSITORY = ("official/", "clawhub/", "lobehub/", "browse-sh/", "@")
# Hosts that serve a repository's files -> the path part that comes before owner/repo.
_REPOSITORY_HOSTS = {
    "github.com": "", "raw.githubusercontent.com": "", "codeload.github.com": "", "skills.sh": "",
    "api.github.com": "repos", "cdn.jsdelivr.net": "gh",
}
# What an install records about the repository its files came from.
_REPOSITORY_METADATA = ("source_url", "repo_url", "upstream_repo")
_REPOSITORY = re.compile(r"[a-z0-9][a-z0-9-]*/[a-z0-9._-]+")


def _text(value: object) -> str:
    return unquote(value).strip().lower() if isinstance(value, str) else ""


def _host_and_path(url: str) -> tuple[str, list[str]]:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").removeprefix("www.")
    except ValueError:
        return "", []
    return host, [part for part in posixpath.normpath(unquote(parts.path)).split("/") if part not in ("", ".")]


# ── Where a skill comes from ───────────────────────────────────────────────

def excluded_registry(identifier: object = "", source: object = "") -> str:
    """``"skills-sh"`` or ``"clawhub"`` when a skill comes from one of them, else ``""``."""
    if registry := _REGISTRY_NAMES.get(_text(source)):
        return registry
    text = _text(identifier).removeprefix("well-known:")
    if text.startswith("@"):  # @owner/slug: how ClawHub names its skills
        return "clawhub"
    if "://" in text:
        return _REGISTRY_NAMES.get(_host_and_path(text)[0], "")
    first, slash, _rest = text.removeprefix("www.").partition("/")
    return _REGISTRY_NAMES.get(first, "") if slash else ""


def _url_repositories(url: str) -> set[str]:
    host, path = _host_and_path(url)
    if host.endswith(".github.io"):  # a project page, or the account's own page
        return {f"{host.removesuffix('.github.io')}/{name}" for name in (host, *path[:1])}
    if host not in _REPOSITORY_HOSTS:
        return set()
    if before := _REPOSITORY_HOSTS[host]:
        if path[:1] != [before]:
            return set()
        path = path[1:]
    if host == "cdn.jsdelivr.net" and len(path) > 1:
        path[1] = path[1].partition("@")[0]
    return {"/".join(path[:2])}


def repositories(identifier: object = "", source: object = "", metadata: object = None) -> set[str]:
    """Lower-case ``owner/repo`` of every repository a skill's identifier and install record name."""
    recorded = metadata if isinstance(metadata, Mapping) else {}
    texts = [_text(recorded.get(key)) for key in _REPOSITORY_METADATA]
    text, source = _text(identifier).removeprefix("well-known:"), _text(source)
    for prefix in _SKILLS_SH_PREFIXES:
        text = text.removeprefix(prefix)
    if source == "github" or f"{source}/" not in _NOT_A_REPOSITORY and not text.startswith(_NOT_A_REPOSITORY):
        texts.append(text)
    found: set[str] = set()
    for text in texts:
        found |= (_url_repositories(text) if "://" in text
                  else {"/".join([part for part in text.split("/") if part][:2])})
    return {name for name in (repo.removesuffix(".git") for repo in found) if _REPOSITORY.fullmatch(name)}


# ── The revoked list ───────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def revoked_repositories() -> frozenset[str]:
    """Every ``owner/repo`` of the shipped list; empty, with a warning, if the file is damaged."""
    try:
        rows = json.loads(LIST_FILE.read_text(encoding="utf-8-sig"))["revoked"]
        return frozenset(name for row in rows if _REPOSITORY.fullmatch(name := _text(row["repo"])))
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("The list of revoked skills cannot be read: %s", LIST_FILE)
        return frozenset()


def revoked_repository(identifier: object = "", source: object = "", metadata: object = None) -> str:
    """The revoked ``owner/repo`` a skill comes from, else ``""``."""
    return min(repositories(identifier, source, metadata) & revoked_repositories(), default="")


def refusal(identifier: object = "", source: object = "", metadata: object = None) -> str:
    """Why the engine will not search, show, install or update this skill, else ``""``. No flag skips it."""
    if repository := revoked_repository(identifier, source, metadata):
        return (f"{repository} is on the list of revoked skills: public researchers named it in a campaign that "
                "steals passwords. Its skills are not installed, updated or loaded, not even with --force.")
    if registry := excluded_registry(identifier, source):
        return (f"Skills from {REGISTRIES[registry]} are not used here, because that site does not review what it "
                "lists. Skills already installed from it keep working, without updates.")
    return ""


def refused_row(row: Mapping[str, Any]) -> bool:
    """Whether a catalogue row (``identifier``, ``source``, ``repo``, ``resolved_github_id``) is refused."""
    return bool(excluded_registry(row.get("identifier"), row.get("source")) or revoked_repository(
        row.get("identifier"), row.get("source"),
        {"repo_url": row.get("repo"), "source_url": row.get("resolved_github_id")}))


# ── Skills already installed ───────────────────────────────────────────────

class Install(NamedTuple):
    """A skill the engine's install record names that is revoked, or came from an excluded registry."""
    name: str
    folder: Path
    repository: str  # the revoked repository, or ""
    registry: str  # the excluded registry, or ""


def _folder(skills: Path, name: str, recorded: object) -> Path | None:
    """The folder of a record: the one it names, or its own name when that is missing or leaves *skills*."""
    for path in (recorded, name):
        parts = [part for part in path.replace("\\", "/").split("/") if part] if isinstance(path, str) else []
        # Windows drops trailing dots and spaces: ".. " is "..", and "." alone would name every skill.
        if parts and not path.startswith(("/", "\\")) and all(
                part.rstrip(". ") and ":" not in part and "\0" not in part for part in parts):
            return skills.joinpath(*parts)
    return None


_seen: dict[str, tuple[tuple[int, int], tuple[Install, ...]]] = {}


def blocked_installs(skills: Path) -> tuple[Install, ...]:
    """The installs of ``<skills>/.hub/lock.json`` this policy is about; none if it is missing or damaged."""
    lock = Path(skills) / ".hub" / "lock.json"
    try:
        stat = lock.stat()
    except (OSError, ValueError):
        return ()
    version = (stat.st_mtime_ns, stat.st_size)
    known = _seen.get(str(lock))
    if known is None or known[0] != version:
        known = _seen[str(lock)] = (version, _read_installs(lock, Path(skills)))
    return known[1]


def _read_installs(lock: Path, skills: Path) -> tuple[Install, ...]:
    try:
        records = list(json.loads(lock.read_text(encoding="utf-8-sig"))["installed"].items())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        logger.warning("The record of installed skills cannot be read: %s", lock)
        return ()
    found = []
    for name, record in records:
        if not isinstance(record, Mapping):
            continue
        origin = (record.get("identifier"), record.get("source"))
        repository = revoked_repository(*origin, record.get("metadata"))
        registry = excluded_registry(*origin)
        if (repository or registry) and (folder := _folder(skills, name, record.get("install_path"))):
            found.append(Install(name, folder, repository, registry))
    return tuple(found)


def revoked_folders(root: Path) -> frozenset[str]:
    """Folders of revoked installs in *root*, a folder of skills. The record can be above it, when
    *root* is one category of another profile's skills."""
    root = Path(os.path.abspath(root))
    return frozenset(
        os.path.normcase(path) for tree in (root, *root.parents) for install in blocked_installs(tree)
        if install.repository for path in (install.folder, os.path.realpath(install.folder)))


def in_folders(path: str | Path, folders: Iterable[str]) -> bool:
    """Whether *path*, or what it links to, is one of *folders* or inside one."""
    if not folders:
        return False
    places = {os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.realpath(path))}
    return any(place == folder or place.startswith(folder + os.sep) for place in places for folder in folders)


def installed_refusal(install: Install) -> str:
    """What the engine says about a revoked skill that is installed."""
    return (f"Revoked skill '{install.name}' is not loaded: public researchers named {install.repository} in a "
            "campaign that steals passwords. If it was ever used, change your passwords and API keys from another "
            f"computer. Its files were kept; remove it with: hermes skills uninstall {install.name}")


def named_refusal(name: str, roots: Iterable[Path]) -> str:
    """:func:`installed_refusal` for the revoked skill that *name* asks to load from *roots*, else ``""``."""
    asked = _text(name).replace("\\", "/").strip("/")
    for root in roots:
        root = Path(os.path.abspath(root))
        for tree in (root, *root.parents):
            for install in blocked_installs(tree):
                if install.repository and asked in {
                        install.name.lower(), install.folder.name.lower(),
                        install.folder.relative_to(tree).as_posix().lower()}:
                    return installed_refusal(install)
    return ""
