"""The library poll reads only what changed (audit 2026-12-20), and still notices every change."""

import hashlib
import json
import os
import time

import pytest
from asset_upload_fixtures import animation

from core import animation_library as module
from core.animation_library import AnimationLibrary, read_library_manifest
from core.animation_store import AnimationStoreError

HOUR_AGO = time.time() - 3600


def write(path, payload, *, when=HOUR_AGO):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    os.utime(path, (when, when))
    return path


def catalog(root, clips):
    write(root / "manifest.json", json.dumps({"clips": clips}).encode())


@pytest.fixture
def clock(monkeypatch):
    """The cache's own clock, so a test can let the minutes pass."""
    now = [1000.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    return now


@pytest.fixture
def reads(monkeypatch):
    names, real = [], module.checked_bytes

    def checked_bytes(root, filename):
        names.append(filename)
        return real(root, filename)

    monkeypatch.setattr(module, "checked_bytes", checked_bytes)
    monkeypatch.setattr(module, "_DIGESTS", {})
    return names


@pytest.fixture
def library(tmp_path, reads):
    factory, user = tmp_path / "factory", tmp_path / "profile" / "animations"
    for name in ("idle", "wave"):
        write(factory / f"{name}.vrma", animation(name + "-factory"))
    payload = animation("mine")
    mine = f"dance.{hashlib.sha256(payload).hexdigest()}.vrma"
    write(user / mine, payload)
    catalog(factory, {"idle": "idle.vrma", "wave": "wave.vrma"})
    catalog(user, {"dance": mine})
    result = AnimationLibrary(factory, user)
    result.mine = mine
    return result


def revision(library, name):
    return library.snapshot()["resources"][name]["revision"]


def same_size(payload):
    """Other bytes, as many as before."""
    changed = payload[:-1] + bytes([payload[-1] ^ 1])
    assert len(changed) == len(payload) and changed != payload
    return changed


def test_a_poll_without_changes_reads_no_clip(library, reads):
    first = library.snapshot()
    assert sorted(reads) == sorted(["idle.vrma", "wave.vrma", library.mine])
    reads.clear()
    # Each request builds its own library object.
    assert AnimationLibrary(library.factory, library.user).snapshot() == first
    library.merged_manifest()
    library.resolve_file("wave.vrma")
    assert reads == []


def test_an_edit_of_the_same_size_is_noticed_and_only_that_clip_is_read(library, reads):
    before = revision(library, "wave")
    path = library.factory / "wave.vrma"
    payload = same_size(path.read_bytes())
    write(path, payload, when=HOUR_AGO + 1)
    reads.clear()
    assert revision(library, "wave") == hashlib.sha256(payload).hexdigest() != before
    assert reads == ["wave.vrma"]


def test_a_replacement_with_the_same_size_and_time_is_noticed(library):
    before = revision(library, "wave")
    path = library.factory / "wave.vrma"
    payload = same_size(path.read_bytes())
    other = write(path.with_name("new.tmp"), payload, when=HOUR_AGO)
    os.replace(other, path)
    assert path.stat().st_mtime == pytest.approx(HOUR_AGO)
    assert revision(library, "wave") == hashlib.sha256(payload).hexdigest() != before


def test_an_edit_that_hides_itself_is_found_within_minutes(library, clock):
    before = revision(library, "wave")
    path = library.factory / "wave.vrma"
    info, payload = path.stat(), same_size(path.read_bytes())
    with path.open("r+b") as handle:
        handle.write(payload)
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    clock[0] += 2 * module._REREAD_SECONDS
    assert revision(library, "wave") == hashlib.sha256(payload).hexdigest() != before


def test_a_persons_clip_that_was_tampered_with_is_never_served(library, clock):
    library.snapshot()
    path = library.user / library.mine
    info, payload = path.stat(), same_size(path.read_bytes())
    with path.open("r+b") as handle:
        handle.write(payload)
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    with pytest.raises(AnimationStoreError, match="hash inválido"):
        library.resolve_file(library.mine)  # at once, whatever its times say
    clock[0] += 2 * module._REREAD_SECONDS
    with pytest.raises(AnimationStoreError):
        library.snapshot()


def test_a_missing_or_linked_clip_is_refused_after_it_was_known(library, tmp_path):
    library.snapshot()
    path = library.factory / "wave.vrma"
    twin = tmp_path / "twin.vrma"
    try:
        os.link(path, twin)
    except OSError:
        pytest.skip("no hard links here")
    with pytest.raises(AnimationStoreError):
        library.snapshot()
    twin.unlink()
    library.snapshot()
    path.unlink()
    with pytest.raises(AnimationStoreError):
        library.snapshot()


def test_a_file_written_just_now_is_not_trusted_yet(library, reads):
    write(library.factory / "wave.vrma", animation("new wave"), when=time.time())
    library.snapshot()
    reads.clear()
    library.snapshot()
    assert reads == ["wave.vrma"]


def test_each_poll_reads_a_few_clips_again_and_all_of_them_in_a_while(tmp_path, reads, clock):
    factory, count = tmp_path / "factory", 95
    names = [f"clip_{index}" for index in range(count)]
    for name in names:
        write(factory / f"{name}.vrma", animation(name))
    catalog(factory, {name: f"{name}.vrma" for name in names})
    library = AnimationLibrary(factory, tmp_path / "profile" / "animations")
    library.snapshot()
    assert len(reads) == count
    reads.clear()
    most = 0
    for _ in range(int(2 * module._REREAD_SECONDS / 5)):
        clock[0] += 5
        before = len(reads)
        library.snapshot()
        most = max(most, len(reads) - before)
    assert set(reads) == {f"{name}.vrma" for name in names}
    assert most <= 20


def test_a_migration_still_reads_every_clip_of_a_person(library, reads):
    library.snapshot()
    reads.clear()
    read_library_manifest(library.user, user=True)
    assert reads == [library.mine]
