"""IRIS' guides locked in the engine: what IRIS writes, and the pinned engine obeying it."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from test_engine_contract import pinned_engine

from core import engine_skill_lock
from core.engine_skill_lock import set_skill_locks
from scripts.verify_hermes_contract import isolated_environment

PROBE = Path(__file__).resolve().parent / "fixtures" / "engine_skill_lock_probe.py"
SKILL = "---\nname: {name}\ndescription: Invented skill {name} for a test.\n---\n\n# {name}\n\nSay hello.\n"


@pytest.fixture(autouse=True)
def _forget(monkeypatch):
    for name in ("_seen", "_failed"):
        monkeypatch.setattr(engine_skill_lock, name, {})
    monkeypatch.setattr(engine_skill_lock, "_warned", set())


def _record(skills: Path) -> dict:
    return json.loads((skills / ".usage.json").read_text("utf-8"))


def test_only_the_locked_field_changes_and_everything_else_stays(tmp_path):
    before = {"iris-app-demo": {"use_count": 7, "pinned": True, "future_field": [1]}, "mine": {"locked": True, "use_count": 3},
              "odd": "not a record", "acentos ñ": {"use_count": 1}}
    (tmp_path / ".usage.json").write_text(json.dumps(before), "utf-8")
    assert set_skill_locks(tmp_path, ["iris-app-demo", "iris-os"])
    after = _record(tmp_path)
    assert after.pop("iris-app-demo") == {**before.pop("iris-app-demo"), "locked": True}
    new = after.pop("iris-os")
    assert new["locked"] is True and new["use_count"] == 0 and new["created_by"] is None
    assert after == before
    assert set_skill_locks(tmp_path, ["iris-app-demo"], locked=False)
    assert _record(tmp_path)["iris-app-demo"]["locked"] is False and _record(tmp_path)["iris-os"]["locked"] is True
    assert [path.name for path in tmp_path.iterdir() if path.name not in (".usage.json", ".usage.json.lock")] == []


def test_nothing_is_written_when_the_locks_are_already_there(tmp_path, monkeypatch):
    assert set_skill_locks(tmp_path, ["iris-os"])
    stamp = (tmp_path / ".usage.json").stat().st_mtime_ns
    monkeypatch.setattr(engine_skill_lock, "_set", lambda *args: pytest.fail("not even opened"))
    assert set_skill_locks(tmp_path, ["iris-os"]) and (tmp_path / ".usage.json").stat().st_mtime_ns == stamp
    monkeypatch.undo()
    # The engine wrote meanwhile and somebody removed the lock: it is seen and put back.
    (tmp_path / ".usage.json").write_text('{"iris-os": {"locked": false, "use_count": 5}}', "utf-8")
    assert set_skill_locks(tmp_path, ["iris-os"])
    assert _record(tmp_path) == {"iris-os": {"locked": True, "use_count": 5}}


@pytest.mark.parametrize("damage", ["{", "", "[]", '"text"', "\0\0", "{\"a\": 1"])
def test_a_damaged_record_is_never_written_over_and_nothing_raises(tmp_path, caplog, damage):
    (tmp_path / ".usage.json").write_text(damage, "utf-8")
    assert not set_skill_locks(tmp_path, ["iris-os"]) and not set_skill_locks(tmp_path, ["iris-os"])
    assert (tmp_path / ".usage.json").read_text("utf-8") == damage
    assert caplog.text.count("dañado") == 1, "said once, not on every app action"


def test_a_record_repaired_later_is_locked_then(tmp_path, monkeypatch):
    (tmp_path / ".usage.json").write_text("{", "utf-8")
    assert not set_skill_locks(tmp_path, ["iris-os"])
    (tmp_path / ".usage.json").write_text("{}", "utf-8")
    assert not set_skill_locks(tmp_path, ["iris-os"]), "within a minute it is not even tried"
    monkeypatch.setattr(engine_skill_lock, "_failed", {})
    assert set_skill_locks(tmp_path, ["iris-os"])


def test_a_profile_without_skills_is_left_alone(tmp_path):
    assert not set_skill_locks(tmp_path / "skills", ["iris-os"])
    assert not (tmp_path / "skills").exists()
    assert set_skill_locks(tmp_path, []) and not list(tmp_path.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="an open handle only blocks the lock file on Windows")
def test_an_engine_that_keeps_its_file_busy_only_delays_a_little(tmp_path, monkeypatch):
    import msvcrt

    monkeypatch.setattr(engine_skill_lock, "WAIT_S", 0.2)
    (tmp_path / ".usage.json.lock").write_text(" ", "utf-8")
    with open(tmp_path / ".usage.json.lock", "r+") as held:
        msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
        assert not set_skill_locks(tmp_path, ["iris-os"])
        held.seek(0)
        msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, 1)
    assert not (tmp_path / ".usage.json").exists()


# ── The pinned engine ──────────────────────────────────────────────────────

def _start(home: Path, *extra: str) -> subprocess.Popen:
    root, python = pinned_engine()
    return subprocess.Popen([str(python), "-E", "-s", "-B", "-X", "utf8", str(PROBE), str(root), str(home), *extra],
                            cwd=home, env=isolated_environment(home), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    home = tmp_path_factory.mktemp("skill-lock")
    skills = home / "hermes" / "skills"
    for name in ("iris-app-demo", "iris-os", "mine"):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_bytes(SKILL.format(name=name).encode())
    assert set_skill_locks(skills, ["iris-app-demo", "iris-os"])
    process = _start(home)
    out, err = process.communicate(timeout=600)
    assert process.returncode == 0, err[-4000:]
    return skills, json.loads(out.strip().splitlines()[-1])


def test_neither_the_automatic_review_nor_a_turn_changes_a_locked_guide(engine):
    folder, answer = engine
    assert answer["locked"] == ["iris-app-demo", "iris-os"]
    assert {result for tried in answer["tried"].values() for result in tried.values()} == {False}, answer["tried"]
    for name in ("iris-app-demo", "iris-os"):
        assert (folder / name / "SKILL.md").read_bytes() == SKILL.format(name=name).encode()
        assert sorted(path.name for path in (folder / name).iterdir()) == ["SKILL.md"]
    assert answer["control"]["patch"], "the same calls do change a skill that is not locked"
    assert answer["refused"] == [True] * 4


def test_the_lock_never_gets_in_the_way_of_iris_scripts(engine):
    assert engine[1]["allowed"] == [None] * 3


def test_a_new_record_is_the_one_the_engine_would_write(engine):
    assert sorted(engine_skill_lock._new_row()) == engine[1]["fields"]


def test_iris_and_the_engine_writing_at_once_lose_nothing(tmp_path):
    skills = tmp_path / "hermes" / "skills"
    skills.mkdir(parents=True)
    # From the second write on the lock file exists. While it is being created the engine drops its own
    # count by itself (``skill_file_lock`` writes into a byte IRIS already holds; its counts are best
    # effort): about one run in eight lost 1-4 of them that way (2026-12-31), and never a lock of IRIS.
    (skills / engine_skill_lock.RECORD_LOCK).write_text(" ", "utf-8")
    process = _start(tmp_path, "race")
    try:
        assert process.stdout.readline().strip() == "ready"
        names = [f"iris-app-n{number}" for number in range(40)]
        assert all([set_skill_locks(skills, [name]) for name in names])
        assert process.poll() is None, "control: the engine was still writing"
        _, err = process.communicate(timeout=300)
    finally:
        process.kill()
    assert process.returncode == 0, err[-4000:]
    record = _record(skills)
    assert record["mine"]["use_count"] == 80
    assert all(record[name]["locked"] is True for name in names)
