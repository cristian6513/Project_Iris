"""A ``format.json`` cut by a power loss does not close IRIS for good; one that can be read still decides."""

from __future__ import annotations

import json

import pytest

from core.profile_paths import ProfileBusyError, ProfilePaths, persisted_profile_format, profile_writer


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_HOME", str(tmp_path / "iris"))
    (tmp_path / "iris").mkdir()
    found = ProfilePaths(tmp_path / "iris")
    with profile_writer("prueba", paths=found):
        pass
    assert persisted_profile_format(found) == 1
    return found


@pytest.mark.parametrize("raw", [b"", b"\0" * 44, b'{"schema_version": 1, "form', b"\xff\xfe\x00"],
                         ids=["empty", "zeros", "cut", "binary"])
def test_a_damaged_file_is_kept_and_written_again(paths, raw):
    (paths.state / "format.json").write_bytes(raw)
    with pytest.raises(ProfileBusyError):
        persisted_profile_format(paths)  # only reading repairs nothing
    with profile_writer("prueba", paths=paths):
        assert persisted_profile_format(paths) == 1
    kept = list(paths.state.glob("format-danado-*.json"))
    assert [path.read_bytes() for path in kept] == [raw]


@pytest.mark.parametrize("data", [{"schema_version": 1, "format_version": 2}, {"schema_version": 9, "format_version": 1}, [], None, {}])
def test_a_file_that_can_be_read_is_never_replaced(paths, data):
    raw = json.dumps(data).encode()
    (paths.state / "format.json").write_bytes(raw)
    with pytest.raises(ProfileBusyError):
        with profile_writer("prueba", paths=paths):
            pass
    assert (paths.state / "format.json").read_bytes() == raw and not list(paths.state.glob("format-danado-*"))
