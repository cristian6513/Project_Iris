"""Pinned Git source extraction never copies developer environments or profiles."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import hermes_source as source

REVISION = "fca3221df48d4ae1e4db9e8a1a041de21ea4d9cf"
FILES = {
    "LICENSE": b"MIT notice\n",
    "README.md": b"Factory documentation\n",
    "pyproject.toml": b'[project]\nversion = "0.21.4"\n',
    "uv.lock": b"version = 1\n",
    "setup.py": b"raise RuntimeError('Never execute upstream wheel build')\n",
    "hermes_cli/__init__.py": b'__version__ = "0.21.4"\n',
    "hermes_cli/main.py": b"# exact factory code\n",
    "tools/transcription_audio.py": b"# exact factory code\n",
    "skills/example/SKILL.md": b"# factory skill\n",
    "optional-skills/mail/run.py": b"# factory optional skill\n",
    "optional-mcps/server.yaml": b"name: factory\n",
    "plugin-catalog/plugin.yaml": b"name: factory\n",
    "plugins/platforms/example/plugin.yaml": b"name: factory\n",
    "locales/en.json": b'{"hello":"Hello"}\n',
    "assets/icon.png": b"factory image\n",
}
COMMIT_TIME = 1791100000
# Hermes 0.21.6: version served from the install stamp, two new top-level packages,
# and GitHub's own tarball prefix.
STAMPED = {
    **FILES,
    "pyproject.toml": b'[project]\nversion = "0.0.0"\n',
    "hermes_cli/__init__.py": b'__release_date__ = "2026.9.24"\n__version__: str\n',
    "pm/paths.py": b"# package manager\n",
    "hermes_platform/__init__.py": b"# platform layer\n",
}
GITHUB_PREFIX = f"hermes-agent-{REVISION}"
STAMP_POLICY = {"distribution": "iris", "update_mechanism": "external"}


def make_archive(tmp_path, files=None, *, revision=REVISION, extra=None, prefix="hermes"):
    files = FILES if files is None else files
    archive = tmp_path / "source.tar"
    with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as out:
        for name, payload in files.items():
            item = tarfile.TarInfo(f"{prefix}/{name}")
            item.size = len(payload)
            item.mtime = COMMIT_TIME
            out.addfile(item, io.BytesIO(payload))
        if extra is not None:
            member, data = extra
            out.addfile(member, io.BytesIO(data) if data is not None else None)
    pin = {
        "version": "0.21.4", "revision": REVISION,
        "source_archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "source_hashes": {name: hashlib.sha256(files.get(name, FILES[name])).hexdigest()
                          for name in source.REQUIRED_SOURCE_HASHES},
    }
    return archive, pin


def test_factory_bytes_preserved_with_portable_launcher_and_pin(tmp_path):
    archive, pin = make_archive(tmp_path)
    destination = tmp_path / "Iris ñ/runtimes source/hermes"
    result = source.extract_hermes_source(archive, destination, pin)
    assert result["source_files"] == len(FILES)
    assert result["source_bytes"] == sum(map(len, FILES.values()))
    assert result["source_archive_sha256"] == pin["source_archive_sha256"]
    for name, payload in FILES.items():
        assert (destination / name).read_bytes() == payload
    assert (destination / "iris_cli.py").read_text("utf8") == source.CLI_LAUNCHER
    assert json.loads((destination / "runtime-pin.json").read_text("utf8")) == {
        "schema_version": 1, "version": "0.21.4", "revision": REVISION,
    }
    assert "runpy.run_module" in source.CLI_LAUNCHER
    assert "F:" not in source.CLI_LAUNCHER


def test_archive_public_source_allowlist_excludes_profiles_tools_and_caches(tmp_path):
    excluded = {
        ".env": b"PRIVATE", "auth.json": b"PRIVATE", "state.db": b"PRIVATE",
        ".hermes/config.yaml": b"PRIVATE", "venv/Lib/site-packages/x.py": b"PRIVATE",
        "tools/__pycache__/x.pyc": b"PRIVATE", "skills/example/.env": b"PRIVATE",
        "tools/.cache/data": b"PRIVATE", "tests/test_factory.py": b"DEV",
        "scripts/install.ps1": b"DEV", "apps/desktop/main.ts": b"DEV",
        "web/src/main.ts": b"DEV", "ui-tui/main.js": b"DEV", ".github/ci.yaml": b"DEV",
    }
    archive, pin = make_archive(tmp_path, {**FILES, **excluded})
    destination = tmp_path / "hermes"
    source.extract_hermes_source(archive, destination, pin)
    for name in excluded:
        assert not (destination / name).exists()
    assert (destination / "setup.py").read_bytes() == FILES["setup.py"]


@pytest.mark.parametrize("name", [
    "/absolute.py", "../outside.py", "hermes/../outside.py", "hermes/tools/../../outside.py",
    "C:/absolute.py", "hermes/C:/absolute.py", "hermes/tools\\outside.py",
    "hermes/tools/file.py:stream", "hermes//tools/x.py", "hermes/tools/file. ",
    "wrong-prefix/tools/x.py", "//server/share.py", "hermes/tools/NUL.py",
])
def test_unsafe_archive_paths_rejected_before_creating_destination(tmp_path, name):
    item = tarfile.TarInfo(name)
    archive, pin = make_archive(tmp_path, extra=(item, b""))
    destination = tmp_path / "hermes"
    with pytest.raises(source.HermesSourceError):
        source.extract_hermes_source(archive, destination, pin)
    assert not destination.exists()
    assert not list(tmp_path.glob(".hermes-source-*"))


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE])
def test_links_and_unknown_member_methods_are_rejected(tmp_path, kind):
    item = tarfile.TarInfo("hermes/tools/linked.py")
    item.type = kind
    item.linkname = "../../outside.py"
    archive, pin = make_archive(tmp_path, extra=(item, None))
    with pytest.raises(source.HermesSourceError, match="member type"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()


@pytest.mark.parametrize("name", ["tools/transcription_audio.py", "TOOLS/TRANSCRIPTION_AUDIO.PY"])
def test_duplicate_and_windows_case_collisions_fail(tmp_path, name):
    item = tarfile.TarInfo("hermes/" + name)
    archive, pin = make_archive(tmp_path, extra=(item, b""))
    with pytest.raises(source.HermesSourceError, match="case-colliding"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


def test_wrong_archive_hash_fails(tmp_path):
    archive, pin = make_archive(tmp_path)
    pin["source_archive_sha256"] = "0" * 64
    with pytest.raises(source.HermesSourceError, match="archive SHA256"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


def test_wrong_git_revision_fails_even_when_archive_hash_matches(tmp_path):
    archive, pin = make_archive(tmp_path, revision="0" * 40)
    with pytest.raises(source.HermesSourceError, match="Git archive commit"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


@pytest.mark.parametrize("name", sorted(source.REQUIRED_SOURCE_HASHES))
def test_source_manifest_hash_is_independently_checked(tmp_path, name):
    archive, pin = make_archive(tmp_path)
    pin["source_hashes"][name] = "0" * 64
    with pytest.raises(source.HermesSourceError, match="source hash mismatch"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


@pytest.mark.parametrize("missing", sorted(source.REQUIRED_SOURCE_HASHES))
def test_missing_source_manifests_fail(tmp_path, missing):
    archive, pin = make_archive(tmp_path, {key: value for key, value in FILES.items() if key != missing})
    # Keep the reviewed expected manifest hash even if the archive omits it.
    pin["source_hashes"][missing] = hashlib.sha256(FILES[missing]).hexdigest()
    with pytest.raises(source.HermesSourceError, match="source hash mismatch"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


def test_source_version_must_match_without_executing_any_code(tmp_path):
    changed = dict(FILES)
    changed["hermes_cli/__init__.py"] = b'__version__ = "0.22.0"\nraise RuntimeError("never execute")'
    archive, pin = make_archive(tmp_path, changed)
    with pytest.raises(source.HermesSourceError, match="source version"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


@pytest.mark.parametrize("name", sorted(source.GENERATED_FILES))
def test_source_cannot_replace_iris_generated_runtime_metadata(tmp_path, name):
    archive, pin = make_archive(tmp_path, {**FILES, name: b"upstream collision"})
    with pytest.raises(source.HermesSourceError, match="collides"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


@pytest.mark.parametrize("key,value", [
    ("version", "latest"), ("revision", "main"), ("source_archive_sha256", "missing"),
    ("source_hashes", {}), ("source_hashes", {"outside": "0" * 64}),
])
def test_incomplete_or_floating_pin_fails(tmp_path, key, value):
    archive, pin = make_archive(tmp_path)
    pin[key] = value
    with pytest.raises(source.HermesSourceError):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


def test_existing_destination_is_preserved(tmp_path):
    archive, pin = make_archive(tmp_path)
    destination = tmp_path / "hermes"
    destination.mkdir()
    original = destination / "original.txt"
    original.write_bytes(b"original")
    with pytest.raises(source.HermesSourceError, match="new destination"):
        source.extract_hermes_source(archive, destination, pin)
    assert original.read_bytes() == b"original"
    assert list(destination.iterdir()) == [original]


@pytest.mark.parametrize("link_kind", ["symlink", "junction"])
def test_linked_destination_is_rejected_before_resolution(tmp_path, monkeypatch, link_kind):
    archive, pin = make_archive(tmp_path)
    destination = tmp_path / "linked/hermes"
    real_lstat = Path.lstat

    def lstat(path):
        if path == destination.parent:
            return SimpleNamespace(st_mode=stat.S_IFLNK if link_kind == "symlink" else stat.S_IFDIR,
                                   st_file_attributes=0x400 if link_kind == "junction" else 0)
        return real_lstat(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(source.HermesSourceError, match="symlink or junction"):
        source.extract_hermes_source(archive, destination, pin)
    assert not destination.exists()


def test_interrupted_extraction_never_publishes_partial_tree(tmp_path, monkeypatch):
    archive, pin = make_archive(tmp_path)
    copy = source.shutil.copyfileobj
    calls = 0

    def interrupted(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated disk failure")
        return copy(*args, **kwargs)

    monkeypatch.setattr(source.shutil, "copyfileobj", interrupted)
    with pytest.raises(OSError, match="disk failure"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()
    assert not list(tmp_path.glob(".hermes-source-*"))


def test_source_changed_during_extraction_never_publishes(tmp_path, monkeypatch):
    archive, pin = make_archive(tmp_path)
    original = source.shutil.copyfileobj
    changed = False

    def copy(*args, **kwargs):
        nonlocal changed
        result = original(*args, **kwargs)
        if not changed:
            with archive.open("r+b") as handle:
                handle.seek(0)
                handle.write(b"X")
            changed = True
        return result

    monkeypatch.setattr(source.shutil, "copyfileobj", copy)
    with pytest.raises(source.HermesSourceError, match="changed during extraction"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()
    assert not list(tmp_path.glob(".hermes-source-*"))


# ── Hermes 0.21.6 (A08.4b): install stamp, pm/hermes_platform, GitHub tarball prefix


def make_stamped(tmp_path, files=None, **policy):
    files = STAMPED if files is None else files
    archive, pin = make_archive(tmp_path, files, prefix=GITHUB_PREFIX)
    pin.update(version="0.21.6", archive_prefix=GITHUB_PREFIX, install_stamp={**STAMP_POLICY, **policy})
    pin["source_hashes"]["hermes_cli/__init__.py"] = hashlib.sha256(files["hermes_cli/__init__.py"]).hexdigest()
    return archive, pin


def test_hermes_0216_tree_gets_its_packages_and_a_sealed_install_stamp(tmp_path):
    archive, pin = make_stamped(tmp_path)
    destination = tmp_path / "hermes"
    source.extract_hermes_source(archive, destination, pin)
    assert (destination / "pm/paths.py").read_bytes() == STAMPED["pm/paths.py"]
    assert (destination / "hermes_platform/__init__.py").exists()
    stamp = json.loads((destination / "install-stamp.json").read_text("utf-8"))
    assert stamp == {
        "schemaVersion": 2, "commit": REVISION, "commitDate": COMMIT_TIME, "branch": None,
        "builtAt": "2026-10-04T07:46:40+00:00", "dirty": False, "source": "iris",
        "distribution": "iris", "updateMechanism": "external", "baseVersion": "0.21.6",
        "displayVersion": "0.21.6", "distance": 0, "payload": "bootstrap", "tag": None,
    }
    assert json.loads((destination / "runtime-pin.json").read_text("utf8"))["version"] == "0.21.6"
    # The same archive always gives the same stamp.
    again = tmp_path / "again"
    source.extract_hermes_source(archive, again, pin)
    assert (again / "install-stamp.json").read_bytes() == (destination / "install-stamp.json").read_bytes()


def test_a_literal_version_needs_no_stamp_and_writes_none(tmp_path):
    archive, pin = make_archive(tmp_path)
    source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes/install-stamp.json").exists()


@pytest.mark.parametrize("missing", ["install_stamp", "init_hash"])
def test_a_source_without_literal_version_needs_the_stamp_and_its_reviewed_init(tmp_path, missing):
    archive, pin = make_stamped(tmp_path)
    if missing == "install_stamp":
        del pin["install_stamp"]
    else:
        del pin["source_hashes"]["hermes_cli/__init__.py"]
    with pytest.raises(source.HermesSourceError, match="literal version"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()


@pytest.mark.parametrize("policy", [
    {"update_mechanism": "self"}, {"update_mechanism": "electron-updater"},
    {"distribution": "Iris OS"}, {"distribution": ""},
])
def test_the_stamp_never_lets_hermes_update_itself_and_names_a_plain_steward(tmp_path, policy):
    archive, pin = make_stamped(tmp_path, **policy)
    with pytest.raises(source.HermesSourceError, match="install stamp policy"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


def test_an_unknown_stamp_field_is_rejected(tmp_path):
    archive, pin = make_stamped(tmp_path)
    pin["install_stamp"]["payload"] = "bundled"
    with pytest.raises(source.HermesSourceError, match="install stamp policy"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


@pytest.mark.parametrize("prefix", ["hermes", "../hermes", "hermes/agent", ""])
def test_the_archive_prefix_is_the_reviewed_one(tmp_path, prefix):
    archive, pin = make_stamped(tmp_path)
    pin["archive_prefix"] = prefix
    with pytest.raises(source.HermesSourceError, match="prefix"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()


def test_a_literal_version_still_wins_over_the_pin_with_a_stamp(tmp_path):
    changed = {**STAMPED, "hermes_cli/__init__.py": b'__version__ = "0.21.4"\n'}
    archive, pin = make_stamped(tmp_path, changed)
    with pytest.raises(source.HermesSourceError, match="source version"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)


# ── Reviewed IRIS patches (2026-11-20, Hermes 0.23.3 session-lock-resolved-provider)

RUNNER = b"def settle(api):\n    settings = api['settings']\n    return settings\n"
TURN = b"def prepare(current):\n    return current\n"
PATCHED_RUNNER = RUNNER.replace(b"    return settings\n", b"    settings.setdefault('seen', True)\n    return settings\n")


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def patched_pin(tmp_path, files=None, *, entries=None):
    files = {**STAMPED, "gateway/run_turn_runner.py": RUNNER, "gateway/session_api_turn.py": TURN} if files is None else files
    archive, pin = make_stamped(tmp_path, files)
    entries = [{
        "path": "gateway/run_turn_runner.py", "sha256": _sha(RUNNER), "patched_sha256": _sha(PATCHED_RUNNER),
        "replace": [{"old": "    return settings\n", "new": "    settings.setdefault('seen', True)\n    return settings\n"}],
    }] if entries is None else entries
    pin["source_patches"] = [{"id": "session-lock-resolved-provider", "reason": "upstream bug", "files": entries}]
    return archive, pin


def test_a_reviewed_patch_changes_only_its_file(tmp_path):
    archive, pin = patched_pin(tmp_path)
    destination = tmp_path / "hermes"
    result = source.extract_hermes_source(archive, destination, pin)
    assert (destination / "gateway/run_turn_runner.py").read_bytes() == PATCHED_RUNNER
    assert (destination / "gateway/session_api_turn.py").read_bytes() == TURN
    assert (destination / "pm/paths.py").read_bytes() == STAMPED["pm/paths.py"]
    assert result["patches"] == ["session-lock-resolved-provider"]


@pytest.mark.parametrize("patched", [True, False])
def test_the_hermes_runtime_pin_keeps_exactly_its_three_fields(tmp_path, patched):
    # QA27 build, 2026-11-21: core.runtime_descriptor and the launcher (Rust, deny_unknown_fields),
    # including an installed QA26 verifying the update, refuse any other field in this file.
    from core.runtime_descriptor import RuntimeDescriptorError, _object

    archive, pin = patched_pin(tmp_path) if patched else make_stamped(tmp_path)
    result = source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert result["patches"] == (["session-lock-resolved-provider"] if patched else [])
    document = json.loads((tmp_path / "hermes/runtime-pin.json").read_text("utf8"))
    assert set(document) == {"schema_version", "version", "revision"}
    fields = {"schema_version", "version", "revision"}
    _object(document, fields, "hermes.metadata")
    with pytest.raises(RuntimeDescriptorError):
        _object({**document, "iris_patches": ["x"]}, fields, "hermes.metadata")


def test_an_upstream_change_to_a_patched_file_stops_the_build(tmp_path):
    changed = RUNNER.replace(b"settle", b"settle_turn")
    archive, pin = patched_pin(tmp_path, {**STAMPED, "gateway/run_turn_runner.py": changed})
    with pytest.raises(source.HermesSourceError, match="review IRIS patch session-lock-resolved-provider"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()
    assert not list(tmp_path.glob(".hermes-source-*"))


@pytest.mark.parametrize("old, patched, message", [
    ("    return nothing\n", PATCHED_RUNNER, "exactly once"),
    ("    ", PATCHED_RUNNER, "exactly once"),
    ("    return settings\n", RUNNER + b"# other\n", "did not produce"),
])
def test_a_patch_must_match_once_and_give_the_reviewed_bytes(tmp_path, old, patched, message):
    archive, pin = patched_pin(tmp_path, entries=[{
        "path": "gateway/run_turn_runner.py", "sha256": _sha(RUNNER), "patched_sha256": _sha(patched),
        "replace": [{"old": old, "new": "    settings.setdefault('seen', True)\n    return settings\n"}]}])
    with pytest.raises(source.HermesSourceError, match=message):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()


def test_a_patch_target_missing_upstream_stops_the_build(tmp_path):
    archive, pin = patched_pin(tmp_path, {**STAMPED, "gateway/session_api_turn.py": TURN})
    with pytest.raises(source.HermesSourceError, match="target missing"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()


def _entry(**changes):
    entry = {"path": "gateway/run_turn_runner.py", "sha256": _sha(RUNNER), "patched_sha256": _sha(PATCHED_RUNNER),
             "replace": [{"old": "    return settings\n", "new": "    x = 1\n    return settings\n"}]}
    entry.update(changes)
    return entry


@pytest.mark.parametrize("mutate, message", [
    (lambda pin: pin.update(source_patches={}), "must be a list"),
    (lambda pin: pin["source_patches"][0].update(id="Bad Id"), "patch id"),
    (lambda pin: pin["source_patches"].append(dict(pin["source_patches"][0], files=[_entry(path="gateway/x.py")])),
     "duplicate"),
    (lambda pin: pin["source_patches"][0].update(reason=" "), "needs a reason"),
    (lambda pin: pin["source_patches"][0].update(files=[]), "changes no file"),
    (lambda pin: pin["source_patches"][0].update(extra=1), "Invalid Hermes source patch"),
    (lambda pin: pin["source_patches"][0]["files"][0].update(note="x"), "Invalid file entry"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(path="skills/x/run.py")]), "unexpected path"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(path="gateway/../setup.py")]), "unexpected path"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(path="gateway/data.json")]), "unexpected path"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(path="gateway/__pycache__/x.py")]), "unexpected path"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(), _entry()]), "Two Hermes source patches"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(sha256="ABC")]), "Invalid hashes"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(patched_sha256=_sha(RUNNER))]), "Invalid hashes"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(replace=[])]), "Invalid replacements"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(replace=[{"old": "", "new": "x"}])]), "Invalid replacements"),
    (lambda pin: pin["source_patches"][0].update(files=[_entry(replace=[{"old": "a", "new": "a"}])]), "Invalid replacements"),
])
def test_an_invalid_patch_spec_is_rejected_before_anything_is_written(tmp_path, mutate, message):
    archive, pin = patched_pin(tmp_path)
    mutate(pin)
    with pytest.raises(source.HermesSourceError, match=message):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin)
    assert not (tmp_path / "hermes").exists()


def test_the_pinned_runtime_patches_are_valid_and_documented():
    pin = json.loads((Path(__file__).resolve().parents[1] / "scripts/runtime_sources.json").read_text("utf-8"))["hermes"]
    patches = source._validate_patches(pin)
    # Each reviewed patch and the files it may change; a new one is added here on review.
    # Hermes 1.0.0 (2026-12-08) ships the session-lock fix upstream (PR #161720 + 097e71d), so
    # session-lock-resolved-provider is gone; the microphone patch is still needed (#161255 open).
    assert {path: spec["id"] for path, spec in patches.items()} == {
        "hermes_cli/voice.py": "release-microphone-on-voice-off",
        "tui_gateway/methods_voice.py": "release-microphone-on-voice-off",
        # The google plugin is bundled in the runtime, so the left-core migration counts it (2026-12-09).
        "hermes_cli/left_core_migration/homes.py": "bundled-provider-plugin-present",
        # Hermes 1.1.0's skill rules on 1.0.0 (2026-12-24): drop it with that version.
        **dict.fromkeys((
            "agent/prompt_builder.py", "agent/skill_utils.py", "hermes_cli/skills_hub.py",
            "hermes_cli/subcommands/skills.py", "tools/connectors/catalog.py", "tools/skills_hub_github.py",
            "tools/skills_hub_install.py", "tools/skills_hub_official.py", "tools/skills_hub_search.py",
            "tools/skills_tool.py",
        ), "no-skills-sh-clawhub-or-revoked-skills"),
        # So does Hermes 1.1.0 with the markers of its Docker image (C:\etc\hermes): drop it with that version.
        "hermes_cli/browser_runtime.py": "no-image-markers-on-windows",
        "hermes_cli/image_provenance.py": "no-image-markers-on-windows",
        # Hermes 1.1.0 preloads the first turn's modules at start (2026-12-31): drop it with that version.
        "gateway/run_startup.py": "preload-first-turn-at-start",
    }
    for path, spec in patches.items():
        # Every patched file says where the change comes from, so a reader of the tree can tell.
        assert any(f"IRIS patch {spec['id']}" in new for _, new in spec["replace"]), path


# ── Reviewed IRIS files added to the engine (source_additions, 2026-12-24)

RULES = b"ALLOWED = True\n"


def added_pin(tmp_path, files=None, **changes):
    """A pin that adds core/rules.py of a small stand-in repository to the engine's tools folder."""
    archive, pin = make_stamped(tmp_path, {**STAMPED, **(files or {})})
    (tmp_path / "repo/core").mkdir(parents=True)
    (tmp_path / "repo/core/rules.py").write_bytes(RULES)
    pin["source_additions"] = [{"path": "tools/rules.py", "from": "core/rules.py", "sha256": _sha(RULES),
                                "reason": "shared with IRIS", **changes}]
    return archive, pin


def test_an_added_file_is_copied_and_reported_without_touching_the_rest(tmp_path):
    archive, pin = added_pin(tmp_path)
    result = source.extract_hermes_source(archive, tmp_path / "hermes", pin, repository=tmp_path / "repo")
    assert (tmp_path / "hermes/tools/rules.py").read_bytes() == RULES
    assert (tmp_path / "hermes/pm/paths.py").read_bytes() == STAMPED["pm/paths.py"]
    assert result["additions"] == ["tools/rules.py"] and result["patches"] == []
    document = json.loads((tmp_path / "hermes/runtime-pin.json").read_text("utf8"))
    assert set(document) == {"schema_version", "version", "revision"}


@pytest.mark.parametrize("changes, message", [
    ({"sha256": "0" * 64}, "does not match its reviewed hash"),
    ({"from": "core/gone.py"}, "Missing file"),
    ({"from": "../repo/core/rules.py"}, "Unexpected path"),
    ({"from": "core\\rules.py"}, "Unexpected path"),
    ({"from": "C:/rules.py"}, "Unexpected path"),
    ({"path": "tools/../rules.py"}, "Unexpected path"),
    ({"path": "/tools/rules.py"}, "Unexpected path"),
    ({"path": "skills/x/rules.py"}, "Unexpected path"),
    ({"path": "tools/rules.exe"}, "Unexpected path"),
    ({"path": "tools/.env/rules.py"}, "Unexpected path"),
    ({"reason": " "}, "needs a reason"),
    ({"extra": 1}, "Invalid Hermes source addition"),
])
def test_an_invalid_addition_stops_the_build(tmp_path, changes, message):
    archive, pin = added_pin(tmp_path, **changes)
    with pytest.raises(source.HermesSourceError, match=message):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin, repository=tmp_path / "repo")
    assert not (tmp_path / "hermes").exists()


@pytest.mark.parametrize("name", ["tools/rules.py", "tools/Rules.py"])
def test_an_added_file_never_replaces_an_upstream_one(tmp_path, name):
    archive, pin = added_pin(tmp_path, {name: b"# upstream\n"})
    with pytest.raises(source.HermesSourceError, match="already exists in the Hermes source"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin, repository=tmp_path / "repo")
    assert not (tmp_path / "hermes").exists()


def test_the_pinned_additions_are_the_files_of_this_repository():
    # After editing one of them, review it and write its new hash in scripts/runtime_sources.json.
    root = Path(__file__).resolve().parents[1]
    pin = json.loads((root / "scripts/runtime_sources.json").read_text("utf-8"))["hermes"]
    assert source._additions(pin, root) == {
        "tools/skill_policy.py": (root / "core/skill_policy.py").read_bytes(),
        "tools/revoked_skills.json": (root / "core/revoked_skills.json").read_bytes(),
    }


# ── Bundled provider plugins (Hermes 1.0.0, 2026-12-09: Google left core for the 'google' plugin)

PLUGIN_REVISION = "436d7be866a2fafa046a1c14e97ac1474bb7f767"
PLUGIN_PREFIX = f"hermes-official-plugins-{PLUGIN_REVISION}"
PLUGIN_INIT = (b"from .api_key import gemini\nfrom .account import google_ai_ultra\n\n"
               b"def register(ctx):\n    ctx.register_provider(gemini)\n    ctx.register_provider(google_ai_ultra)\n")
PLUGIN_FILES = {
    "LICENSE": b"MIT License\n\nThird-Party Credentials and Fork Notice\n",
    "plugin.yaml": b"name: google\nkind: model-provider\n",
    "__init__.py": PLUGIN_INIT,
    "api_key.py": b"gemini = 'gemini'\n",
}
PLUGIN_EXTRA = {  # in the upstream folder, never shipped: not in the pin's list
    "account.py": b"google_ai_ultra = 'oauth'\n",
    "dpop.py": b"# Nous' OAuth client\n",
    "tests/test_api_key.py": b"assert True\n",
    "README.md": b"# google\n",
}
OLD_LINES = "from .account import google_ai_ultra\n"
PATCHED_INIT = PLUGIN_INIT.replace(OLD_LINES.encode(), b"# IRIS patch gemini-api-key-only\n").replace(
    b"    ctx.register_provider(google_ai_ultra)\n", b"")


def make_plugin(tmp_path, files=None, *, extra=None, revision=PLUGIN_REVISION, prefix=PLUGIN_PREFIX, pinned=None):
    files = PLUGIN_FILES if files is None else files
    extra = PLUGIN_EXTRA if extra is None else extra
    archive = tmp_path / "plugins.tar"
    with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as out:
        for name, payload in {**{f"google/{k}": v for k, v in {**files, **extra}.items()},
                              "README.md": b"# official plugins\n", "other/__init__.py": b"x = 1\n"}.items():
            item = tarfile.TarInfo(f"{prefix}/{name}")
            item.size = len(payload)
            out.addfile(item, io.BytesIO(payload))
    plugin = {
        "id": "google", "reason": "Google (Gemini) left core in Hermes 1.0.0",
        "package": "hermes-official-plugins/google", "version": "1.0.0", "revision": PLUGIN_REVISION,
        "source_url": f"https://codeload.github.com/NousResearch/hermes-official-plugins/tar.gz/{PLUGIN_REVISION}",
        "source_archive_filename": "hermes-official-plugins-436d7be.tar.gz",
        "source_archive_sha256": _sha(archive.read_bytes()), "archive_prefix": PLUGIN_PREFIX,
        "subdir": "google", "destination": "plugins/model-providers/google", "license": "MIT",
        "files": {name: _sha(payload) for name, payload in (PLUGIN_FILES if pinned is None else pinned).items()},
        "patches": [{"id": "gemini-api-key-only", "reason": "LICENSE fork notice", "files": [{
            "path": "__init__.py", "sha256": _sha(PLUGIN_INIT), "patched_sha256": _sha(PATCHED_INIT),
            "replace": [{"old": OLD_LINES, "new": "# IRIS patch gemini-api-key-only\n"},
                        {"old": "    ctx.register_provider(google_ai_ultra)\n", "new": ""}],
        }]}],
    }
    return archive, plugin


def bundled_pin(tmp_path, files=None, *, plugin_files=None, **plugin_options):
    (tmp_path / "h").mkdir()
    (tmp_path / "p").mkdir()
    archive, pin = make_stamped(tmp_path / "h", files)
    plugin_archive, plugin = make_plugin(tmp_path / "p", plugin_files, **plugin_options)
    pin["bundled_plugins"] = [plugin]
    return archive, pin, plugin_archive


def test_a_bundled_plugin_ships_only_its_reviewed_files_with_its_patch(tmp_path):
    archive, pin, plugin_archive = bundled_pin(tmp_path)
    destination = tmp_path / "hermes"
    result = source.extract_hermes_source(archive, destination, pin, {"google": plugin_archive})
    folder = destination / "plugins/model-providers/google"
    assert sorted(path.name for path in folder.iterdir()) == ["LICENSE", "__init__.py", "api_key.py", "plugin.yaml"]
    assert (folder / "__init__.py").read_bytes() == PATCHED_INIT
    assert b"google_ai_ultra" not in (folder / "__init__.py").read_bytes()
    assert (folder / "LICENSE").read_bytes() == PLUGIN_FILES["LICENSE"]
    assert (destination / "plugins/platforms/example/plugin.yaml").read_bytes() == STAMPED["plugins/platforms/example/plugin.yaml"]
    assert result["bundled_plugins"] == ["google"] and result["bundled_patches"] == ["gemini-api-key-only"]
    assert result["patches"] == []
    assert set(json.loads((destination / "runtime-pin.json").read_text("utf8"))) == {"schema_version", "version", "revision"}


@pytest.mark.parametrize("archives", [{}, {"google": None, "other": None}, {"gemini": None}])
def test_each_bundled_plugin_needs_exactly_its_archive(tmp_path, archives):
    archive, pin, plugin_archive = bundled_pin(tmp_path)
    archives = {key: plugin_archive for key in archives}
    with pytest.raises(source.HermesSourceError, match="exactly its reviewed archive"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin, archives)
    assert not (tmp_path / "hermes").exists()


def test_a_pin_without_bundled_plugins_takes_no_archive(tmp_path):
    archive, pin = make_stamped(tmp_path)
    assert source.extract_hermes_source(archive, tmp_path / "hermes", pin)["bundled_plugins"] == []
    with pytest.raises(source.HermesSourceError, match="exactly its reviewed archive"):
        source.extract_hermes_source(archive, tmp_path / "again", pin, {"google": archive})


@pytest.mark.parametrize("case, message", [
    ("archive_hash", "archive SHA256"),
    ("revision", "commit does not match"),
    ("file_hash", "plugin hash mismatch: api_key.py"),
    ("missing", "lacks api_key.py"),
    ("upstream_change", "plugin hash mismatch: __init__.py"),
])
def test_a_plugin_that_is_not_the_reviewed_one_stops_the_build(tmp_path, case, message):
    options = {
        "revision": {"revision": "0" * 40},
        "file_hash": {"plugin_files": {**PLUGIN_FILES, "api_key.py": b"gemini = 'other'\n"}, "pinned": PLUGIN_FILES},
        "missing": {"plugin_files": {k: v for k, v in PLUGIN_FILES.items() if k != "api_key.py"},
                    "pinned": PLUGIN_FILES},
        # Upstream edited the patched file: its pinned hash (and the patch's) no longer match.
        "upstream_change": {"plugin_files": {**PLUGIN_FILES, "__init__.py": PLUGIN_INIT + b"# upstream edit\n"},
                            "pinned": PLUGIN_FILES},
    }.get(case, {})
    archive, pin, plugin_archive = bundled_pin(tmp_path, **options)
    if case == "archive_hash":
        pin["bundled_plugins"][0]["source_archive_sha256"] = "0" * 64
    with pytest.raises(source.HermesSourceError, match=message):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin, {"google": plugin_archive})
    assert not (tmp_path / "hermes").exists()
    assert not list(tmp_path.glob(".hermes-source-*"))


@pytest.mark.parametrize("upstream", [
    "plugins/model-providers/google/__init__.py",
    "plugins/model-providers/google/helper.py",
    "plugins/model-providers/Google/LICENSE",
])
def test_a_bundled_plugin_never_replaces_upstream_bytes(tmp_path, upstream):
    archive, pin, plugin_archive = bundled_pin(tmp_path, {**STAMPED, upstream: b"# upstream ships it again\n"})
    with pytest.raises(source.HermesSourceError, match="collides with the Hermes source"):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin, {"google": plugin_archive})
    assert not (tmp_path / "hermes").exists()


def _plugin_spec(**changes):
    _, plugin = make_plugin(Path(__import__("tempfile").mkdtemp()))
    plugin.update(changes)
    return plugin


@pytest.mark.parametrize("mutate, message", [
    (lambda p: p.update(extra=1), "Invalid bundled Hermes plugin"),
    (lambda p: p.update(id="Google"), "bundled plugin id"),
    (lambda p: p.update(license=" "), "needs a license"),
    (lambda p: p.update(version="1.0"), "exact version"),
    (lambda p: p.update(revision="main"), "exact lowercase Git commit"),
    (lambda p: p.update(source_url="http://example.invalid/x/" + PLUGIN_REVISION), "HTTPS source"),
    (lambda p: p.update(source_url="https://codeload.github.com/x/tar.gz/main"), "HTTPS source"),
    (lambda p: p.update(source_archive_filename="../x.tar.gz"), "portable archive filename"),
    (lambda p: p.update(subdir="../google"), "invalid subdir"),
    (lambda p: p.update(destination="plugins/google"), "must go to plugins/model-providers/google"),
    (lambda p: p.update(destination="tools/google"), "must go to plugins/model-providers/google"),
    (lambda p: p["files"].pop("LICENSE"), "needs hashed LICENSE"),
    (lambda p: p["files"].update({"tests/test_x.py": "0" * 64}), "only code, manifest or licence"),
    (lambda p: p["files"].update({"_private.py": "0" * 64}), "only code, manifest or licence"),
    (lambda p: p["files"].update({"data.json": "0" * 64}), "only code, manifest or licence"),
    (lambda p: p["files"].update({"a/b/c.py": "0" * 64}), "only code, manifest or licence"),
    (lambda p: p.update(patches={}), "patches must be a list"),
    (lambda p: p["patches"][0]["files"][0].update(path="account.py"), "unexpected path"),
    (lambda p: p["patches"][0]["files"][0].update(sha256="1" * 64), "not written against __init__.py"),
])
def test_an_invalid_bundled_plugin_spec_is_rejected_before_anything_is_read(tmp_path, mutate, message):
    archive, pin, plugin_archive = bundled_pin(tmp_path)
    mutate(pin["bundled_plugins"][0])
    with pytest.raises(source.HermesSourceError, match=message):
        source.extract_hermes_source(archive, tmp_path / "hermes", pin, {"google": plugin_archive})
    assert not (tmp_path / "hermes").exists()


def test_the_pinned_google_plugin_is_the_reviewed_api_key_only_build():
    pin = json.loads((Path(__file__).resolve().parents[1] / "scripts/runtime_sources.json").read_text("utf-8"))["hermes"]
    (plugin,) = source._validate_bundled_plugins(pin)
    assert (plugin["id"], plugin["license"], plugin["destination"]) == ("google", "MIT", "plugins/model-providers/google")
    assert plugin["source_url"].startswith("https://codeload.github.com/NousResearch/hermes-official-plugins/")
    # The LICENSE fork notice: a redistribution must not reuse Nous Research's Google OAuth client, so the
    # Google AI Ultra sign-in and its modules stay out; only the Gemini API key profile is registered.
    assert not any(name.startswith(("account", "dpop")) for name in plugin["files"])
    assert {spec["id"] for spec in plugin["patch_specs"].values()} == {"gemini-api-key-only"}
    for spec in plugin["patch_specs"].values():
        assert all("google_ai_ultra" in old for old, _ in spec["replace"])
        assert any("IRIS patch gemini-api-key-only" in new for _, new in spec["replace"])
