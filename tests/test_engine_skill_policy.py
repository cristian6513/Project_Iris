"""skills.sh, ClawHub and the revoked repositories: the rules, and the pinned engine obeying them.

``core/skill_policy.py`` is one file for IRIS and for the engine, so its rules are checked here without
an engine. The second half runs the pinned engine (tests/test_engine_contract.py says where it comes
from) in a throwaway home, without network: tests/fixtures/engine_skill_policy_probe.py searches,
previews, installs, imports, updates and loads invented skills.

No real revoked repository is ever asked for, not even to see it refused.
"""
from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest
from test_engine_contract import pinned_engine

from core import skill_policy as policy
from scripts.verify_hermes_contract import isolated_environment

ROOT = Path(__file__).resolve().parents[1]
PROBE = Path(__file__).resolve().parent / "fixtures" / "engine_skill_policy_probe.py"
BAD = "invented-owner/bad-kit"


@pytest.fixture
def revoked(monkeypatch):
    monkeypatch.setattr(policy, "revoked_repositories", lambda: frozenset({BAD}))


# ── The rules ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("identifier, source, registry", [
    ("skills-sh/a/b/c", "", "skills-sh"), ("Skills.SH/a/b/c", "", "skills-sh"), ("skils.sh/a/b/c", "", "skills-sh"),
    ("https://skills.sh/a/b/c", "", "skills-sh"), ("http://WWW.skills.sh./a", "url", "skills-sh"),
    ("www.skills.sh/a/b/c", "", "skills-sh"), ("skills%2Dsh/a/b", "", "skills-sh"),
    ("a/b/c", "skills.sh", "skills-sh"), ("a/b/c", "skills-sh", "skills-sh"),
    ("clawhub/x", "", "clawhub"), ("@a/x", "", "clawhub"), ("x", "ClawHub", "clawhub"),
    ("https://clawhub.ai/a/skills/x", "", "clawhub"), ("well-known:https://clawhub.ai/x", "well-known", "clawhub"),
    ("a/skills.sh/c", "github", ""), ("official/devops/clawhub", "official", ""), ("clawhub", "official", ""),
    ("skills-sh", "", ""), ("https://github.com/a/skills.sh", "", ""), ("https://notskills.sh/a", "", ""),
    ("https://example.com/skills.sh/a", "", ""), ("anthropics/skills/pdf", "github", ""),
    ("", "", ""), (None, None, ""), (5, ["skills.sh"], ""), ("http://[", "", ""),
])
def test_where_a_skill_comes_from(identifier, source, registry):
    assert policy.excluded_registry(identifier, source) == registry


@pytest.mark.parametrize("identifier, source, metadata", [
    (f"{BAD}/skills/x", "github", None), (f"{BAD.upper()}/x", "", None), (BAD, "", None),
    (f"skills-sh/{BAD}/x", "skills.sh", None), (f"https://skills.sh/{BAD}/x", "", None),
    (f"https://github.com/{BAD}.git", "", None), (f"https://github.com/{BAD}/tree/main/x", "url", None),
    (f"https://raw.githubusercontent.com/{BAD}/main/SKILL.md", "url", None),
    (f"https://raw.githubusercontent.com/{BAD.replace('-', '%2D')}/main/SKILL.md", "url", None),
    (f"https://raw.githubusercontent.com/x/../{BAD}/main/SKILL.md", "url", None),
    (f"https://api.github.com/repos/{BAD}/contents/SKILL.md", "url", None),
    (f"https://codeload.github.com/{BAD}/zip/main", "url", None),
    (f"https://cdn.jsdelivr.net/gh/{BAD}@main/SKILL.md", "url", None),
    ("https://invented-owner.github.io/bad-kit/SKILL.md", "url", None),
    ("well-known:https://invented-owner.github.io/bad-kit/x", "well-known", None),
    ("lobehub/x", "lobehub", {"repo_url": f"https://github.com/{BAD}"}),
    ("official/x", "official", {"upstream_repo": BAD}), ("x", "clawhub", {"source_url": f"{BAD}/x"}),
])
def test_a_revoked_repository_is_recognised_in_every_form(revoked, identifier, source, metadata):
    assert policy.revoked_repository(identifier, source, metadata) == BAD
    notice = policy.refusal(identifier, source, metadata)
    assert BAD in notice and "--force" in notice


@pytest.mark.parametrize("identifier, source, metadata", [
    ("other-owner/bad-kit/x", "github", None), ("invented-owner/bad-kit-2/x", "github", None),
    ("invented-owner/good/bad-kit", "github", None), ("lobehub/bad-kit", "lobehub", None),
    (f"official/{BAD}", "official", None), (f"https://example.com/{BAD}/x", "url", None),
    (f"https://api.github.com/users/{BAD}", "url", None), ("x", "", {"homepage": f"https://github.com/{BAD}"}),
    ("", "", None), (None, None, "text"), (["x"], 5, {"repo_url": 5}),
])
def test_other_skills_are_not_taken_for_a_revoked_one(revoked, identifier, source, metadata):
    assert policy.revoked_repository(identifier, source, metadata) == ""


def test_the_shipped_list_is_complete_and_travels_with_iris():
    rows = json.loads(policy.LIST_FILE.read_text("utf-8"))["revoked"]
    names = [row["repo"].lower() for row in rows]
    assert len(names) == len(set(names)) == len(policy.revoked_repositories()) >= 74
    # Named by the researchers' report but missing from Hermes 1.1.0's list of 72.
    assert {"buruviqis88/agent-skills-kit", "orbitwalrusweb8/agent-skills-kit"} <= policy.revoked_repositories()
    data = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["tool"]["setuptools"]["package-data"]["core"]
    assert "revoked_skills.json" in data
    assert "include core/revoked_skills.json" in (ROOT / "MANIFEST.in").read_text("utf-8").splitlines()


@pytest.mark.parametrize("text", ["", "{", "[]", '{"revoked": 5}', '{"revoked": [{"repo": "x"}, 5]}', "\0"])
def test_a_damaged_list_warns_and_still_refuses_both_sites(tmp_path, monkeypatch, caplog, text):
    (tmp_path / "list.json").write_text(text, "utf-8")
    monkeypatch.setattr(policy, "LIST_FILE", tmp_path / "list.json")
    policy.revoked_repositories.cache_clear()
    try:
        assert policy.revoked_repositories() == frozenset()
        assert "cannot be read" in caplog.text
        assert "skills.sh" in policy.refusal("skills-sh/a/b/c") and "ClawHub" in policy.refusal("clawhub/x")
    finally:
        policy.revoked_repositories.cache_clear()


def _lock(skills, installed):
    (skills / ".hub").mkdir(parents=True, exist_ok=True)
    (skills / ".hub/lock.json").write_text(json.dumps({"installed": installed}), "utf-8")


@pytest.mark.parametrize("path", ["", ".", "..", "../x", "a/../../x", "/etc", "C:/x", "\\\\server\\x", ".. /x", None, 5])
def test_a_record_never_points_outside_the_skills_folder(tmp_path, revoked, path):
    _lock(tmp_path, {"wolf": {"identifier": f"{BAD}/wolf", "source": "github", "install_path": path}})
    assert [install.folder for install in policy.blocked_installs(tmp_path)] == [tmp_path / "wolf"]


def test_the_record_is_read_again_when_it_changes(tmp_path, revoked):
    assert policy.blocked_installs(tmp_path) == ()
    _lock(tmp_path, {"wolf": {"identifier": f"{BAD}/wolf", "source": "github", "install_path": "g/wolf"}})
    assert policy.revoked_folders(tmp_path) and policy.in_folders(tmp_path / "g/wolf/SKILL.md", policy.revoked_folders(tmp_path))
    assert not policy.in_folders(tmp_path / "g/wolf-2/SKILL.md", policy.revoked_folders(tmp_path))
    _lock(tmp_path, {})
    assert policy.blocked_installs(tmp_path) == () and policy.revoked_folders(tmp_path) == frozenset()


# ── The pinned engine ──────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    root, python = pinned_engine()
    home = tmp_path_factory.mktemp("skill-policy")
    result = subprocess.run([str(python), "-E", "-s", "-B", "-X", "utf8", str(PROBE), str(root), str(home)], cwd=home,
                            env=isolated_environment(home), capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stderr[-4000:]
    answer = json.loads(result.stdout.strip().splitlines()[-1])
    assert Path(answer["module"]) == (root / "tools" / "skill_policy.py").resolve()
    return answer


GREETING = ["invented-owner/good-kit/skills/greeting-e"]


def test_the_engine_carries_the_whole_list(engine):
    assert set(engine["shipped"]) == policy.revoked_repositories()


def test_the_engine_searches_neither_site_and_drops_their_rows_from_a_saved_index(engine):
    found = engine["search"]
    assert not {"skills-sh", "clawhub"} & set(found["sources"])
    assert {"official", "hermes-index", "well-known", "url", "github"} <= set(found["sources"])
    assert found["all"] == found["browse"] == found["agent"] == GREETING
    assert found["excluded_filter"] == [0, 0, 0] and found["from_index"] == [True, True, True]
    assert not [url for url in found["asked_after_a_miss"] if "skills.sh" in url or "clawhub" in url]


def test_the_engine_says_why_when_somebody_asks_for_them(engine):
    found = engine["search"]
    assert "Skills from skills.sh are not used here" in found["search"]["text"]
    assert "Skills from ClawHub are not used here" in found["browse_source"]["text"]
    assert found["json"]["stdout"] == "[]" and "ClawHub" in found["json"]["stderr"]  # still valid JSON
    for row in (found["search"], found["json"], found["browse_source"], *found["preview"]):
        assert row["asked"] == []
    assert all("are not used here" in row["text"] or "revoked" in row["text"] for row in found["preview"])
    assert found["cards"] == found["preview_data"] and len(found["cards"]) == len(found["preview"])


def test_the_engine_installs_none_of_them_not_even_with_force(engine):
    answer = engine["install"]
    for row in (*answer["refused"], answer["pinned"]):
        assert row["result"] is False and row["text"].startswith("Not installed:") and row["asked"] == [], row
    assert answer["download"] == [True, True, []]  # the GitHub source itself gives nothing and asks nothing
    assert BAD in answer["last_gate"]
    assert answer["import"]["result"] is False and answer["import"]["asked"] == []
    assert "Not installed: one, two" in answer["import"]["text"]
    assert answer["none_installed"] and answer["audit"] == len(answer["refused"]) + 1


def test_the_engine_still_installs_from_github_by_path_and_by_short_name(engine):
    answer = engine["install"]
    assert answer["good"] == [True, True, True, False]
    assert answer["installed"] == {name: ["github", f"invented-owner/good-kit/{path}"] for name, path in (
        ("plain", "skills/plain"), ("quick", "quick"), ("deep", "deep"))}


def test_the_engine_updates_neither_and_only_asks_about_the_others(engine):
    answer = engine["update"]
    assert answer["statuses"] == {"plain": "up_to_date", "bad": "revoked", "calm": "source_unsearched",
                                  "slug": "source_unsearched"}
    assert answer["asked"] and all("good-kit" in url for url in answer["asked"] + answer["update"]["asked"])
    assert answer["update"]["result"] is False and answer["calm"] is None  # a calm one is not a failure
    for text in (answer["check"], answer["update"]["text"]):
        assert "Not updated: bad" in text and "Not updated: calm" in text


def test_a_revoked_skill_already_installed_never_loads_and_nothing_is_deleted(engine):
    answer = engine["load"]
    assert answer["before"]["list"] == ["lamb", "wolf"] and answer["before"]["loads"] == ["group/wolf", "lamb", "wolf"]
    assert answer["revoked"]["list"] == answer["revoked"]["prompt"] == answer["revoked"]["loads"] == ["lamb"]
    assert answer["restarted"] == ["lamb"]  # the prompt saved on disk is not reused either
    assert answer["revoked"]["marked"] and "is not loaded" in answer["revoked"]["why"]
    assert "Revoked skill 'wolf' is not loaded" in answer["listed"]
    assert answer["kept"] and answer["uninstall"] == [True, False] and answer["after"] == ["lamb"]


def test_a_damaged_install_record_stops_nothing(engine):
    assert engine["load"]["damaged"] == [["group/wolf", "lamb", "wolf"]] * 6
