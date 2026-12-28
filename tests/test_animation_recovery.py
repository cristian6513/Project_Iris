"""A damaged personal animation library is repaired with its healthy clips, and IRIS opens."""

import hashlib
import io
import json

import pytest
from asset_upload_fixtures import animation

from core import animation_recovery as recovery
from core import profile_migration as migration
from core.animation_library import AnimationLibrary
from core.animation_store import AnimationStoreError
from tests.test_profile_migration import isolated_profile_scanner, put, write_manifest  # noqa: F401


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A profile already migrated, with two clips the person added."""
    monkeypatch.setattr(recovery, "_repairs", [])
    factory, user = tmp_path / "factory", tmp_path / "profile" / "animations"
    write_manifest(factory, {"idle": put(factory, "iris_idle", animation("factory"))})
    recovery.prepare(factory, user)
    clips = {name: put(user, name, animation(name), managed=True) for name in ("sit", "wave")}
    document = json.loads((user / "manifest.json").read_text("utf-8"))
    document.update(clips=clips, revision=7, facial_profiles={"sit": {"emotion": "feliz"}})
    (user / "manifest.json").write_text(json.dumps(document), "utf-8")
    return factory, user, clips


def opened(factory, user):
    recovery.prepare(factory, user)
    return AnimationLibrary(factory, user).merged_manifest()["clips"]


def test_a_healthy_library_is_not_touched(library):
    factory, user, clips = library
    before = {path.name: path.read_bytes() for path in user.iterdir() if path.is_file()}
    assert opened(factory, user).keys() == {"idle", "sit", "wave"}
    assert {path.name: path.read_bytes() for path in user.iterdir() if path.is_file()} == before
    assert recovery._repairs == []


@pytest.mark.parametrize("raw", [b"", bytes(3000), b'{"clips": {"sit": "sit.', b"[]", b'{"clips": []}', None])
def test_a_broken_or_missing_list_is_rebuilt_from_the_healthy_files(library, raw):
    factory, user, clips = library
    (user / "manifest.json").unlink() if raw is None else (user / "manifest.json").write_bytes(raw)
    merged = opened(factory, user)
    assert {name: merged[name] for name in clips} == clips and "idle" in merged
    kept = [path.read_bytes() for path in user.glob("manifest-danado-*.json")]
    assert kept == ([] if raw is None else [raw])
    assert len(recovery._repairs) == 1
    opened(factory, user)  # the next start finds it healthy
    assert len(recovery._repairs) == 1


@pytest.mark.parametrize("damage", ["deleted", "cut"])
def test_a_lost_clip_leaves_the_others_and_can_be_added_again(library, damage):
    factory, user, clips = library
    clip = user / clips["sit"]
    clip.unlink() if damage == "deleted" else clip.write_bytes(clip.read_bytes()[:20])
    merged = opened(factory, user)
    assert "sit" not in merged and merged["wave"] == clips["wave"]
    document = json.loads((user / "manifest.json").read_text("utf-8"))
    assert document["revision"] == 7 and document["facial_profiles"] == {"sit": {"emotion": "feliz"}}
    assert (user / f"{clips['sit']}.danado").exists() is (damage == "cut")
    assert recovery._repairs[0]["topic"].endswith("|sit")
    AnimationLibrary(factory, user).save_upload(io.BytesIO(animation("sit")), "sit.vrma", "sit")
    assert opened(factory, user)["sit"] == clips["sit"]


def test_a_clip_another_program_holds_is_not_taken_as_damaged(library, monkeypatch):
    factory, user, clips = library
    (user / clips["sit"]).unlink()
    real = recovery.checked_bytes

    def held(root, filename):
        if filename == clips["wave"]:
            raise PermissionError(13, "in use")
        return real(root, filename)

    monkeypatch.setattr(recovery, "checked_bytes", held)
    assert recovery.repair(user)
    assert json.loads((user / "manifest.json").read_text("utf-8"))["clips"] == {"wave": clips["wave"]}
    assert (user / clips["wave"]).exists() and recovery._repairs[0]["topic"].endswith("|sit")


def test_the_newest_version_of_a_clip_wins(library):
    import os

    factory, user, clips = library
    newer = put(user, "sit", animation("newer"), managed=True)
    os.utime(user / newer, ns=(2**62, 2**62))
    (user / "manifest.json").write_bytes(b"")
    assert opened(factory, user)["sit"] == newer


def test_a_library_of_a_newer_iris_is_left_alone(library):
    factory, user, clips = library
    raw = write_manifest(user, clips, schema_version=2)
    with pytest.raises(AnimationStoreError):
        recovery.prepare(factory, user)
    assert (user / "manifest.json").read_bytes() == raw and recovery._repairs == []


def test_the_bandeja_tells_it_once_with_the_lost_names(library, tmp_path):
    from core.system_notices import FILE_NAME, SystemNoticeStore

    factory, user, clips = library
    (user / clips["sit"]).unlink()
    opened(factory, user)
    recovery.tell(tmp_path / "profile")
    recovery.tell(tmp_path / "profile")
    [row] = SystemNoticeStore(tmp_path / "profile" / FILE_NAME).inbox_rows()
    text = json.dumps(row, ensure_ascii=False)
    assert "sit" in text and "Vuelve a añadirlas" in text and hashlib.sha256(b"").hexdigest() not in text


DAMAGED = [b"", bytes(3000), b'{"version": 1, "phase": "comp', b"[]", b"null", b'"complete"', b"\xff\xfe{",
           b"[" * 200_000, b'{"version": 1}', b'{"version": 1, "phase": "complete", "transaction": 7}']
DAMAGED_IDS = ["empty", "zeros", "cut", "list", "null", "text", "utf16", "nested", "no-fields", "wrong-types"]


def journal_of(user):
    return user.parent / "migrations" / "animations-v1" / "journal.json"


def kept_journals(user):
    return [path.read_bytes() for path in recovery.journal_copies(user.parent)]


@pytest.mark.parametrize("raw", DAMAGED, ids=DAMAGED_IDS)
def test_a_damaged_journal_of_a_finished_migration_is_written_again(library, raw):
    """N02 (2026-12-23): IRIS never opened again with one, and nobody was told."""
    factory, user, clips = library
    before = json.loads(journal_of(user).read_text("utf-8"))
    manifest = (user / "manifest.json").read_bytes()
    journal_of(user).write_bytes(raw)
    merged = opened(factory, user)
    assert {name: merged[name] for name in clips} == clips and "idle" in merged
    assert (user / "manifest.json").read_bytes() == manifest
    after = json.loads(journal_of(user).read_text("utf-8"))
    assert after == {key: value for key, value in before.items() if key != "classifications"}
    assert kept_journals(user) == [raw]
    opened(factory, user)  # the next start finds it healthy
    assert kept_journals(user) == [raw] and recovery._repairs == []


def test_a_folder_in_the_place_of_the_journal_does_not_stop_iris(library):
    factory, user, clips = library
    journal_of(user).unlink()
    journal_of(user).mkdir()
    assert opened(factory, user).keys() == {"idle", *clips}
    assert journal_of(user).is_file() and len(recovery.journal_copies(user.parent)) == 1


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    """An old installation: a pose the person put among the factory's, and one in their profile."""
    monkeypatch.setattr(recovery, "_repairs", [])
    factory, user = tmp_path / "factory", tmp_path / "profile" / "animations"
    pose = put(factory, "iris_wave", animation("personal"))
    write_manifest(factory, {"wave": pose})
    monkeypatch.setattr(migration, "_factory_contract", lambda: {
        "wave": {"filename": pose, "sha256": hashlib.sha256(animation("approved")).hexdigest()}})
    dance = put(user, "dance", animation("mine"), managed=True)
    write_manifest(user, {"dance": dance})
    return factory, user, {"dance": dance, "wave": f"wave.{hashlib.sha256(animation('personal')).hexdigest()}.vrma"}


@pytest.mark.parametrize("raw", [b"", bytes(500), b"[]"], ids=["empty", "zeros", "list"])
@pytest.mark.parametrize("phase", ["backing-up", "prepared", "publishing", "published", "complete"])
def test_a_migration_left_half_way_is_finished_even_with_its_journal_damaged(legacy, monkeypatch, phase, raw):
    factory, user, clips = legacy
    journal, publish = migration._journal, migration._publish_file

    def stop_at(root, state):
        journal(root, state)
        if state["phase"] == phase:
            raise OSError("power cut")

    def stop_publishing(*args):
        publish(*args)
        raise OSError("power cut")

    with monkeypatch.context() as patch:
        if phase == "publishing":
            patch.setattr(migration, "_publish_file", stop_publishing)
        else:
            patch.setattr(migration, "_journal", stop_at)
        with pytest.raises(AnimationStoreError):
            migration.migrate_animation_profile(factory, user)
    journal_of(user).write_bytes(raw)
    recovery.prepare(factory, user)
    # The pose of the old installation arrived to the profile: the migration was not skipped.
    assert json.loads((user / "manifest.json").read_text("utf-8"))["clips"] == clips
    state = json.loads(journal_of(user).read_text("utf-8"))
    assert state["phase"] == "complete" and kept_journals(user) == [raw]
    migration._verify_backups(journal_of(user).parent, state)
    # The person can still go back to exactly what they had before.
    migration.restore_animation_profile(user)
    assert json.loads((user / "manifest.json").read_text("utf-8"))["clips"] == {"dance": clips["dance"]}


@pytest.mark.parametrize("manifest", [None, b"", b'{"clips": {"dance": "dan'], ids=["missing", "empty", "cut"])
@pytest.mark.parametrize("finished", [True, False])
def test_the_journal_and_the_list_damaged_together_lose_no_clip(legacy, manifest, finished):
    factory, user, clips = legacy
    if finished:
        recovery.prepare(factory, user)
    else:
        journal_of(user).parent.mkdir(parents=True)
    journal_of(user).write_bytes(b"")
    (user / "manifest.json").unlink() if manifest is None else (user / "manifest.json").write_bytes(manifest)
    recovery.prepare(factory, user)
    assert json.loads((user / "manifest.json").read_text("utf-8"))["clips"] == clips
    assert json.loads(journal_of(user).read_text("utf-8"))["phase"] == "complete"


def test_backups_that_prove_nothing_are_kept_and_the_migration_runs_again(library):
    factory, user, clips = library
    root = journal_of(user).parent
    (root / "legacy" / "iris_idle.vrma").write_bytes(b"changed")
    journal_of(user).write_bytes(b"")
    assert opened(factory, user).keys() == {"idle", *clips}
    [old] = root.glob("legacy-danado-*")
    assert (old / "iris_idle.vrma").read_bytes() == b"changed"
    migration._verify_backups(root, json.loads(journal_of(user).read_text("utf-8")))


def test_the_journal_or_the_list_of_a_newer_iris_is_left_alone(library):
    factory, user, clips = library
    newer = b'{"version": 2, "phase": "something new"}'
    journal_of(user).write_bytes(newer)
    with pytest.raises(AnimationStoreError):
        recovery.prepare(factory, user)
    assert journal_of(user).read_bytes() == newer and kept_journals(user) == []
    journal_of(user).write_bytes(b"")
    raw = write_manifest(user, clips, schema_version=2)
    with pytest.raises(AnimationStoreError):
        recovery.prepare(factory, user)
    assert (user / "manifest.json").read_bytes() == raw and journal_of(user).read_bytes() == b""


def test_a_journal_another_program_holds_is_not_taken_as_damaged(library, monkeypatch):
    factory, user, clips = library
    before = journal_of(user).read_bytes()

    def held(path, **options):
        raise PermissionError(13, "in use")

    with monkeypatch.context() as patch:
        patch.setattr(migration, "read_animation_manifest", held)
        patch.setattr(recovery, "read_animation_manifest", held)
        with pytest.raises(AnimationStoreError) as error:
            recovery.prepare(factory, user)
    assert error.value.status_code == 503
    assert journal_of(user).read_bytes() == before and kept_journals(user) == []


def test_the_bandeja_tells_the_damaged_journal_once_in_plain_words(library):
    from core.system_notices import FILE_NAME, SystemNoticeStore

    factory, user, clips = library
    journal_of(user).write_bytes(b"")
    opened(factory, user)
    recovery.tell(user.parent)
    recovery.tell(user.parent)
    [row] = SystemNoticeStore(user.parent / FILE_NAME).inbox_rows()
    [kept] = recovery.journal_copies(user.parent)
    assert kept.name in row["text"] and "siguen ahí" in row["text"]
    assert not {"journal", "migración", "JSON"} & set(row["text"].replace(kept.name, "").split())


def test_the_wizard_opens_and_tells_it_too(tmp_path, monkeypatch):
    """The wizard opens the profile before Core does, so its door needs the same repair."""
    import asyncio

    from core.config import get_iris_home
    from core.system_notices import FILE_NAME, SystemNoticeStore
    from wizard.app import app

    monkeypatch.setattr(recovery, "_repairs", [])
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))

    async def start():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(start())
    journal = get_iris_home() / "migrations" / "animations-v1" / "journal.json"
    journal.write_bytes(b"")
    asyncio.run(start())
    assert json.loads(journal.read_text("utf-8"))["phase"] == "complete"
    [row] = SystemNoticeStore(get_iris_home() / FILE_NAME).inbox_rows()
    assert row["kind"] == recovery.JOURNAL_NOTICE_KIND
