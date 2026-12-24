"""Skills installed before IRIS stopped using skills.sh and ClawHub: told once, shown while they are there.

Invented repositories and skills, no network, a throwaway engine home.
"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from core import installed_skills, skill_policy, skills_bridge, system_notices
from core.hermes_commands import _skill_commands
from core.system_notices import TEXT_CHARS, TITLE_CHARS, SystemNoticeStore

BAD = "invented-owner/bad-kit"


@pytest.fixture
def homes(tmp_path, monkeypatch):
    """(IRIS' home, the engine's home), with a patched engine."""
    iris, hermes, engine = tmp_path / "iris", tmp_path / "hermes", tmp_path / "engine"
    (engine / "tools").mkdir(parents=True)
    (engine / "tools/skill_policy.py").write_text("", "utf-8")
    iris.mkdir()
    hermes.mkdir()
    monkeypatch.setenv("IRIS_HOME", str(iris))
    monkeypatch.setattr("core.workspace_sync.get_hermes_home", lambda: hermes)
    monkeypatch.setattr(skills_bridge, "get_hermes_home", lambda: hermes)
    monkeypatch.setattr("core.hermes_runtime.get_hermes_repo", lambda: engine)
    monkeypatch.setattr(skill_policy, "revoked_repositories", lambda: frozenset({BAD}))
    monkeypatch.setattr(skills_bridge, "_CACHE", {"ts": 0.0, "by_name": {}})
    return iris, hermes


def install(home, *rows):
    """Write skills and their install record: (name, identifier, source[, install_path])."""
    skills = home / "skills"
    installed = {}
    for name, identifier, source, *path in rows:
        folder = path[0] if path else name
        (skills / folder).mkdir(parents=True, exist_ok=True)
        (skills / folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Invented {name}.\n---\n", "utf-8")
        installed[name] = {"identifier": identifier, "source": source, "install_path": folder, "metadata": {}}
    (skills / ".hub").mkdir(parents=True, exist_ok=True)
    (skills / ".hub/lock.json").write_text(json.dumps({"version": 1, "installed": installed}), "utf-8")
    return skills


WOLF = ("wolf", f"skills-sh/{BAD}/wolf", "skills.sh", "group/wolf")
LAMB = ("lamb", "skills-sh/someone/kit/lamb", "skills.sh")
SLUG = ("slug", "@someone/slug", "clawhub")
GOOD = ("good", "someone/kit/good", "github")


def told(iris):
    return SystemNoticeStore(iris / system_notices.FILE_NAME).inbox_rows()


def test_a_revoked_skill_is_told_once_with_what_to_do(homes):
    iris, hermes = homes
    skills = install(hermes, WOLF, GOOD)
    installed_skills.tell(iris)
    (notice,) = told(iris)
    assert notice["title"] == "Habilidad peligrosa: wolf"
    for part in ("«wolf»", BAD, "ya no la carga", "no ha borrado nada", str(skills / "group" / "wolf"),
                 "cambia tus contraseñas y claves desde otro equipo"):
        assert part in notice["text"], part
    assert (skills / "group/wolf/SKILL.md").is_file()
    store = SystemNoticeStore(iris / system_notices.FILE_NAME)
    store.act(notice["id"], "dismiss", expected_revision=notice["revision"])
    installed_skills.tell(iris)
    assert [row["inbox_status"] for row in told(iris)] == ["dismissed"]


def test_skills_that_only_come_from_the_two_sites_share_one_calm_notice(homes):
    iris, hermes = homes
    skills = install(hermes, LAMB, SLUG, GOOD)
    installed_skills.tell(iris)
    installed_skills.tell(iris)
    (notice,) = told(iris)
    assert notice["title"] == "Algunas habilidades ya no se actualizarán"
    for part in ("«lamb» y «slug»", "siguen funcionando", "no recibirán actualizaciones", "no tienes que hacer nada", str(skills)):
        assert part in notice["text"], part
    assert not any(word in notice["text"].lower() for word in ("virus", "contraseña", "good"))


def test_a_skill_of_both_kinds_is_only_told_as_revoked(homes):
    iris, hermes = homes
    install(hermes, WOLF, LAMB)
    installed_skills.tell(iris)
    rows = sorted(told(iris), key=lambda row: row["created_at"])
    assert [row["kind"] for row in rows] == ["unsearched-skill", "revoked-skill"]  # the newest shows first
    assert "wolf" not in next(row["text"] for row in told(iris) if row["kind"] == "unsearched-skill")
    assert [notice["kind"] for notice in installed_skills.notices()] == ["revoked-skill", "unsearched-skill"]


def test_every_engine_profile_is_looked_at(homes):
    iris, hermes = homes
    install(hermes / "profiles" / "work", WOLF)
    installed_skills.tell(iris)
    assert str(hermes / "profiles" / "work" / "skills" / "group" / "wolf") in told(iris)[0]["text"]


def test_an_engine_without_the_patch_is_not_said_to_be_safe(homes, monkeypatch, tmp_path):
    iris, hermes = homes
    install(hermes, WOLF)
    monkeypatch.setattr("core.hermes_runtime.get_hermes_repo", lambda: tmp_path / "another")
    (notice,) = installed_skills.notices()
    assert "todavía puede cargarla" in notice["text"] and "ya no la carga" not in notice["text"]


@pytest.mark.parametrize("make", [
    pytest.param(lambda skills: None, id="no skills"),
    pytest.param(lambda skills: (skills / ".hub/lock.json").mkdir(parents=True), id="a folder"),
    *[pytest.param(lambda skills, raw=raw: ((skills / ".hub").mkdir(parents=True), (skills / ".hub/lock.json").write_bytes(raw)),
                   id=repr(raw[:20])) for raw in (
        b"", b"{", b"[]", b"null", b"\xff\xfe", b'{"installed": []}', b'{"installed": {"x": 5, "y": {"identifier": 5}}}',
        b"[" * 200_000)],
])
def test_a_missing_or_damaged_record_tells_nothing_and_never_raises(homes, make):
    iris, hermes = homes
    make(hermes / "skills")
    installed_skills.tell(iris)
    assert installed_skills.notices() == [] and told(iris) == []


def test_an_unexpected_failure_is_logged_and_never_reaches_the_start(homes, monkeypatch, caplog):
    iris, hermes = homes
    install(hermes, WOLF)
    (iris / system_notices.FILE_NAME).write_text("{", "utf-8")  # the Bandeja cannot be read
    installed_skills.tell(iris)
    assert "not recorded" in caplog.text and (iris / system_notices.FILE_NAME).read_text("utf-8") == "{"
    monkeypatch.setattr("core.workspace_sync.get_hermes_home", lambda: 1 / 0)
    installed_skills.tell(iris)
    assert installed_skills.notices() == []


def test_the_screen_shows_it_until_the_folder_is_gone(homes):
    iris, hermes = homes
    skills = install(hermes, WOLF)
    installed_skills.tell(iris)
    (notice,) = installed_skills.notices()
    assert notice["folder"] == str(skills / "group" / "wolf") and notice["title"] == told(iris)[0]["title"]
    (skills / "group/wolf/SKILL.md").unlink()
    (skills / "group/wolf").rmdir()
    assert installed_skills.notices() == []


@pytest.mark.parametrize("count", [2, 60])
def test_many_skills_fit_and_the_advice_is_never_cut(homes, count):
    iris, hermes = homes
    install(hermes, *[(f"wolf-{n:02}-" + "x" * 80, f"{BAD}/w{n}", "github", f"group/wolf-{n:02}") for n in range(count)],
            *[(f"lamb-{n:02}-" + "x" * 80, "x", "clawhub", f"lamb-{n:02}") for n in range(count)])
    installed_skills.tell(iris)
    by_kind = {row["kind"]: row for row in told(iris)}
    assert by_kind["revoked-skill"]["title"] == f"Tienes {count} habilidades peligrosas"
    advice, folders = by_kind["revoked-skill"]["text"].split("Para quitarlas, borra estas carpetas:\n")
    assert "cambia tus contraseñas y claves desde otro equipo" in advice
    assert folders.startswith(str(hermes / "skills" / "group" / "wolf-00"))
    assert by_kind["unsearched-skill"]["text"].endswith(str(hermes / "skills"))
    for row in by_kind.values():
        assert len(row["text"]) <= TEXT_CHARS and len(row["title"]) <= TITLE_CHARS
    assert ("más" in by_kind["revoked-skill"]["text"]) is (count > 2)


def test_iris_neither_lists_nor_names_a_revoked_skill(homes):
    iris, hermes = homes
    install(hermes, WOLF, LAMB, GOOD)
    (iris / "enabled_skills.json").write_text(json.dumps(["wolf", "lamb"]), "utf-8")
    assert [row["name"] for row in skills_bridge.list_installed_skills(refresh=True)] == ["good", "lamb"]
    block = skills_bridge.get_enabled_skills_block()
    assert "lamb" in block and "wolf" not in block
    assert {row["name"] for row in _skill_commands(set())} == {"good", "lamb"}


def test_core_looks_in_the_background_when_it_starts():
    tree = ast.parse((Path(__file__).resolve().parents[1] / "core/agent.py").read_text("utf-8"))
    start = next(node for node in tree.body if getattr(node, "name", "") == "_run_agent_services")
    calls = [ast.unparse(node) for node in ast.walk(start) if isinstance(node, ast.Assign)]
    assert ("installed_skills_task = asyncio.create_task(asyncio.to_thread(installed_skills.tell, get_iris_home()), "
            "name='Iris-installed-skills')") in calls
    assert not any("installed_skills" in ast.unparse(node) for node in ast.walk(start) if isinstance(node, ast.Await))


def test_the_skills_list_carries_the_notices(homes, monkeypatch):
    from core import websocket_server

    _iris, hermes = homes
    install(hermes, WOLF, GOOD)
    monkeypatch.setattr(websocket_server, "_api_cache", {})
    route = next(route for route in websocket_server.app.routes if getattr(route, "path", "") == "/api/skills/list")
    payload = json.loads(asyncio.run(route.endpoint(force=True)).body)
    assert [row["name"] for row in payload["skills"]] == ["good"]
    assert [notice["kind"] for notice in payload["installed_notices"]] == ["revoked-skill"]
