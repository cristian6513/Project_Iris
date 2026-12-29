"""The engine's plugin catalog, read for the MCP screen (Hermes 1.0.0 removed optional-mcps/)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import hermes_mcp
from core.engine_plugin_summaries import SUMMARIES
from core.hermes_plugin_catalog import (
    installed_plugins,
    mcp_screen_entries,
    parse_entry,
    read_catalog,
    requires_hermes_ok,
)

SHA = "0123456789abcdef0123456789abcdef01234567"


def _entry(name: str, **extra) -> str:
    base = {
        "name": name,
        "repo": f"https://github.com/example/{name}",
        "sha": SHA,
        "description": f"{name} plugin",
        "maintainer": "Example",
        "tier": "official",
        "category": "tools",
        "capabilities": {"provides_tools": [], "provides_hooks": [], "provides_middleware": [], "requires_env": []},
    }
    base.update(extra)
    return json.dumps(base)  # JSON is valid YAML


def _catalog(tmp_path: Path, files: dict[str, str]) -> Path:
    folder = tmp_path / "repo" / "plugin-catalog"
    folder.mkdir(parents=True)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return tmp_path / "repo"


def test_parse_entry_keeps_the_engine_rules():
    raw = json.loads(_entry("demo", tier="weird", category="nope", platforms=["Windows", "linux"],
                            title="Demo\u202e title", description="Bundles an MCP server\x07 for demos"))
    entry, reason = parse_entry(raw, "demo")
    assert reason == "" and entry is not None
    assert entry.tier == "community" and entry.category == "general"
    assert entry.platforms == ("windows", "linux") and entry.windows_ok
    assert entry.mentions_mcp
    assert "\u202e" not in entry.title and "\x07" not in entry.description


@pytest.mark.parametrize(
    ("changes", "stem", "reason"),
    [
        ({"name": "Bad Name"}, "demo", "nombre no válido"),
        ({}, "other", "el nombre no coincide con el archivo"),
        ({"repo": "http://github.com/example/demo"}, "demo", "repo debe ser https://"),
        ({"sha": "abc123"}, "demo", "sha debe ser un commit completo de 40 caracteres"),
    ],
)
def test_parse_entry_refuses_what_the_loader_refuses(changes, stem, reason):
    raw = {**json.loads(_entry("demo")), **changes}
    entry, why = parse_entry(raw, stem)
    assert entry is None and why == reason


def test_read_catalog_skips_bad_and_removed_files(tmp_path):
    repo = _catalog(tmp_path, {
        "good.yaml": _entry("good"),
        "broken.yaml": "name: [unclosed",
        "gone.yaml": _entry("gone"),
        "huge.yaml": "# " + "x" * (70 * 1024),
        "removed.yaml": "removed:\n- name: gone\n  reason: test\n  date: '2026-12-01'\n",
        "README.md": "not an entry",
    })
    read = read_catalog(repo)
    assert [e.name for e in read.entries] == ["good"]
    skipped = {row["file"]: row["reason"] for row in read.skipped}
    assert skipped["gone.yaml"] == "retirado del catálogo"
    assert set(skipped) == {"broken.yaml", "gone.yaml", "huge.yaml"}


def test_read_catalog_is_cached_until_the_folder_changes(tmp_path):
    repo = _catalog(tmp_path, {"one.yaml": _entry("one")})
    first = read_catalog(repo)
    assert read_catalog(repo) is first
    (repo / "plugin-catalog" / "two.yaml").write_text(_entry("two"), encoding="utf-8")
    assert [e.name for e in read_catalog(repo).entries] == ["one", "two"]


def test_read_catalog_without_folder_is_empty(tmp_path):
    read = read_catalog(tmp_path)
    assert read.entries == [] and read.skipped == []


@pytest.mark.parametrize(
    ("spec", "version", "expected"),
    [
        ("", "1.0.0", True),
        (">=0.22.3", "0.23.3", True),
        (">=0.23.6", "0.23.3", False),
        (">=0.21.3,<0.22", "1.0.0", False),
        (">=0.19", "1.0.0", True),
        (">=0.21", None, None),
        ("~=1.0", "1.0.0", None),
    ],
)
def test_requires_hermes(spec, version, expected):
    assert requires_hermes_ok(spec, version) is expected


def test_installed_plugins_reads_names_and_switches(tmp_path):
    home = tmp_path / "hermes"
    plugins = home / "plugins"
    (plugins / "td").mkdir(parents=True)
    (plugins / "spotify").mkdir()
    (plugins / ".hidden").mkdir()
    (plugins / ".install-metadata.json").write_text(
        json.dumps({"td": {"catalog": {"name": "touchdesigner"}}}), encoding="utf-8")
    config = {"plugins": {"enabled": ["td", "spotify"], "disabled": ["spotify"]}}
    found = installed_plugins(home, config)
    assert found == {"td": True, "touchdesigner": True, "spotify": False}


def test_mcp_screen_entries_only_reviewed_windows_mcp_plugins(tmp_path, monkeypatch):
    repo = _catalog(tmp_path, {
        "alpha.yaml": _entry("alpha", description="Bundles an MCP server", requires_hermes=">=0.23.6",
                             capabilities={"provides_tools": ["alpha_run"], "requires_env": ["DEMO_SERVICE_URL"]}),
        "beta.yaml": _entry("beta", description="An MCP bridge", tier="community"),
        "gamma.yaml": _entry("gamma", description="MCP for macs", platforms=["macos"]),
        "delta.yaml": _entry("delta", description="No servers here", tier="verified"),
    })
    rows = mcp_screen_entries(read_catalog(repo), engine_version="0.23.3", installed={"alpha": True})
    assert [r["name"] for r in rows] == ["alpha"]
    row = rows[0]
    assert row["install_supported"] is False and row["kind"] == "plugin"
    assert row["compatible"] is False and row["installed"] is True and row["enabled"] is True
    assert row["requires_env"] == ["DEMO_SERVICE_URL"] and row["auth"] == "variables"
    assert row["default_tools"] == ["alpha_run"] and row["pin"] == SHA[:12]
    assert row["summary"] == "" and row["description"] == "Bundles an MCP server"  # new here: the catalog's own text
    monkeypatch.setitem(SUMMARIES, "alpha", "Resumen en español.")
    assert mcp_screen_entries(read_catalog(repo), engine_version="1.0.0")[0]["summary"] == "Resumen en español."
    everyone = mcp_screen_entries(read_catalog(repo), engine_version="1.0.0",
                                  tiers=("official", "verified", "community"))
    assert [r["name"] for r in everyone] == ["alpha", "beta"]


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"runtime-pin.json": '{"version": "1.0.0", "revision": "x", "schema_version": 1}',
          "pyproject.toml": 'version = "0.0.0"\n'}, "1.0.0"),
        ({"pyproject.toml": '[project]\nversion = "0.0.0"\n'}, None),
        ({"pyproject.toml": '[project]\nversion = "0.23.3"\n'}, "0.23.3"),
        ({}, None),
    ],
)
def test_engine_version_without_starting_the_engine(monkeypatch, tmp_path, files, expected):
    import core.runtime_descriptor as descriptor

    monkeypatch.setattr(descriptor, "get_runtime", lambda: type("R", (), {"packaged": False, "hermes": None})())
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert hermes_mcp._engine_version(tmp_path) == expected


def _point_mcp_at(monkeypatch, tmp_path, repo: Path):
    home = tmp_path / "hermes-home"
    home.mkdir(exist_ok=True)
    (home / "config.yaml").write_text("mcp_servers:\n  mine:\n    command: demo\n", encoding="utf-8")
    monkeypatch.setattr(hermes_mcp, "_hermes_repo", lambda: repo)
    monkeypatch.setattr(hermes_mcp, "get_hermes_config_path", lambda: home / "config.yaml")
    monkeypatch.setattr(hermes_mcp, "get_hermes_home", lambda: home)
    monkeypatch.setattr(hermes_mcp, "_engine_version", lambda _repo: "1.0.0")

    def no_cli(*_args, **_kwargs):
        raise AssertionError("the MCP screen must not start the engine's console here")

    monkeypatch.setattr(hermes_mcp, "run_hermes_cli", no_cli)


def test_mcp_screen_reads_the_plugin_catalog_when_optional_mcps_is_gone(monkeypatch, tmp_path):
    repo = _catalog(tmp_path, {"alpha.yaml": _entry("alpha", description="Bundles an MCP server")})
    _point_mcp_at(monkeypatch, tmp_path, repo)
    result = hermes_mcp.list_mcp_catalog()
    assert result["source_mode"] == "plugin-catalog" and result["supports_catalog"] is True
    names = [entry["name"] for entry in result["catalog"]]
    assert names == ["alpha", "mine"]
    assert result["installed_count"] == 1  # only the configured server
    assert all(entry.get("install_supported") is not True for entry in result["catalog"])


def test_mcp_screen_keeps_optional_mcps_when_present(monkeypatch, tmp_path):
    repo = _catalog(tmp_path, {"alpha.yaml": _entry("alpha", description="Bundles an MCP server")})
    manifest = repo / "optional-mcps" / "demo" / "manifest.yaml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("name: demo\ndescription: Demo server\n", encoding="utf-8")
    _point_mcp_at(monkeypatch, tmp_path, repo)
    result = hermes_mcp.list_mcp_catalog()
    assert result["source_mode"] == "filesystem-fallback"
    assert [entry["name"] for entry in result["catalog"]] == ["demo", "mine"]
