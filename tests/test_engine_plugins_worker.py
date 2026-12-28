"""The worker that runs the engine's own plugin code for Iris Store (core/engine_plugins_worker.py).

Only the parts that need no engine: reading a plugin's code without running it, the MCP servers a
portable package declares, the failure codes and the argument checks. The install, enable, disable
and remove steps were checked on a copy of the runtime with the network cut and local fake plugins
(artifacts/store-plugins-20261209/LEEME.md); no real plugin is installed here.
"""
from __future__ import annotations

import json

import pytest

from core import engine_plugins_worker as worker


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_toolsets_are_read_from_literal_register_tool_calls_only(tmp_path):
    _write(tmp_path / "__init__.py", (
        "def register(ctx):\n"
        "    ctx.register_tool('search', 'demo_web', schema={}, handler=None)\n"
        "    ctx.register_tool(name='read', toolset='demo_files', schema={}, handler=None)\n"
        "    ctx.register_tool('dynamic', TOOLSET, schema={}, handler=None)\n"
        "    ctx.register_tool('bad', 'bad name', schema={}, handler=None)\n"
        "    other('x', 'not_a_toolset')\n"
    ))
    _write(tmp_path / "sub" / "more.py", "register_tool('x', toolset='demo_more')\n")
    _write(tmp_path / "tests" / "test_x.py", "register_tool('x', toolset='from_tests')\n")
    _write(tmp_path / ".git" / "hook.py", "register_tool('x', toolset='from_git')\n")
    _write(tmp_path / "broken.py", "def (:\n")
    assert worker.scan_toolsets(tmp_path) == ["demo_files", "demo_more", "demo_web"]


def test_portable_packages_name_their_mcp_servers_as_the_engine_does(tmp_path):
    _write(tmp_path / "plugin.json", json.dumps({"name": "notas"}))
    _write(tmp_path / "mcp.json", json.dumps({"mcpServers": {"Notas Locales": {}, "busqueda_web": {}, "": {}}}))
    assert worker.mcp_servers(tmp_path) == ["busqueda_web", "notas-locales"]
    _write(tmp_path / "plugin.yaml", "name: notas\n")  # a native plugin: its mcp.json is not read
    assert worker.mcp_servers(tmp_path) == []


def test_mcp_servers_of_a_broken_package_are_none(tmp_path):
    _write(tmp_path / "plugin.json", "{}")
    _write(tmp_path / "mcp.json", "{ no es json")
    assert worker.mcp_servers(tmp_path) == []
    _write(tmp_path / "mcp.json", json.dumps({"mcpServers": ["x"]}))
    assert worker.mcp_servers(tmp_path) == []


def test_failures_become_codes_core_explains():
    class PluginScanBlocked(Exception):
        pass

    class PluginSourceMoved(Exception):
        pass

    class PluginOperationError(Exception):
        def __init__(self, failure_class):
            super().__init__("x")
            self.failure_class = failure_class

    wrapped = RuntimeError("outer")
    wrapped.__cause__ = worker.Refused("needs_packages", 2)
    assert worker._failure(wrapped) == {"ok": False, "code": "needs_packages", "count": 2}
    assert worker._failure(PluginScanBlocked())["code"] == "scan_blocked"
    assert worker._failure(PluginSourceMoved())["code"] == "source_moved"
    assert worker._failure(PluginOperationError("clone_failed"))["code"] == "clone_failed"
    assert worker._failure(PluginOperationError("something_new"))["code"] == "unknown"
    assert worker._failure(ValueError("x"))["code"] == "unknown"


def test_every_code_the_worker_returns_has_a_spanish_text():
    from core.engine_plugins import ERRORS

    assert worker.KNOWN_FAILURES <= set(ERRORS)
    for code in ("needs_packages", "environment", "managed", "not_installed", "not_reviewed", "pin_changed",
                 "enabled_elsewhere", "scan_blocked", "source_moved", "invalid_request", "unknown"):
        assert code in ERRORS


@pytest.mark.parametrize("argv", [
    ["install", "--name", "demo", "--sha", "short"],
    ["install", "--name", "Bad Name", "--sha", "0" * 40],
    ["enable", "--name", "../x"],
])
def test_bad_arguments_never_reach_the_engine(tmp_path, capsys, monkeypatch, argv):
    import sys

    monkeypatch.setattr(sys, "path", list(sys.path))  # main() puts the engine's folder first
    assert worker.main(["--hermes-root", str(tmp_path), *argv]) == 1
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith(worker.RESULT)]
    assert len(lines) == 1
    assert json.loads(lines[0].removeprefix(worker.RESULT)) == {"ok": False, "code": "invalid_request"}


def test_the_config_lists_are_read_as_the_engine_writes_them():
    enabled, disabled = worker._config_lists({"plugins": {"enabled": ["a", 3, "b"], "disabled": "c"}})
    assert enabled == {"a", "b"} and disabled == set()
    assert worker._config_lists({"plugins": None}) == (set(), set())


# ── Install without Git: the engine's clone step gets Core's folder (--source) ──


class _FakeEngine:
    """Just the names ``use_extracted_tree`` touches in the engine's ``plugins_cmd``."""

    class PluginOperationError(Exception):
        def __init__(self, message, failure_class="other"):
            super().__init__(message)
            self.failure_class = failure_class

    def __init__(self):
        self.cloned = []
        self._clone_plugin_repo = lambda *args: self.cloned.append(args)
        self._resolve_git_executable = lambda: "C:/Program Files/Git/cmd/git.exe"

    @staticmethod
    def _resolve_git_url(identifier):
        url, _, subdir = identifier.partition("#")
        return url, subdir or None


@pytest.fixture
def engine(monkeypatch):
    import sys
    import types

    fake = _FakeEngine()
    package = types.ModuleType("hermes_cli")
    catalog = types.ModuleType("hermes_cli.plugin_catalog")
    catalog._normalize_repo = lambda url: url.strip().rstrip("/").removesuffix(".git").lower()
    package.plugins_cmd, package.plugin_catalog = fake, catalog
    monkeypatch.setitem(sys.modules, "hermes_cli", package)
    monkeypatch.setitem(sys.modules, "hermes_cli.plugins_cmd", fake)
    monkeypatch.setitem(sys.modules, "hermes_cli.plugin_catalog", catalog)
    return fake


class _Entry:
    name, repo, sha, subdir = "hermes-security", "https://github.com/NousResearch/hermes-official-plugins", "f" * 40, \
        "hermes-security"

    @property
    def install_identifier(self):
        return f"{self.repo}#{self.subdir}" if self.subdir else self.repo


def _staging(tmp_path, **meta):
    staging = tmp_path / "staging"
    _write(staging / "tree" / "plugin.yaml", "name: hermes-security\n")
    _write(staging / "tree" / "rules" / "a.yaml", "rules: []\n")
    row = {"repo": _Entry.repo, "sha": _Entry.sha, "subdir": "hermes-security", **meta}
    _write(staging / worker.SOURCE_FILE, json.dumps(row))
    return staging


def test_the_clone_step_places_cores_folder_where_the_clone_would_be(tmp_path, engine):
    worker.use_extracted_tree(_Entry(), _staging(tmp_path))
    assert engine._resolve_git_executable() is None  # this install runs no git
    clone = tmp_path / "engine-tmp" / "plugin"
    head = engine._clone_plugin_repo(clone, _Entry.repo, _Entry.sha, "hermes-security")
    assert head == _Entry.sha
    assert (clone / "hermes-security" / "plugin.yaml").read_text("utf-8") == "name: hermes-security\n"
    assert (clone / "hermes-security" / "rules" / "a.yaml").is_file()
    assert sorted(p.name for p in clone.iterdir()) == ["hermes-security"]
    with pytest.raises(engine.PluginOperationError):  # once only
        engine._clone_plugin_repo(tmp_path / "again", _Entry.repo, _Entry.sha, "hermes-security")


def test_an_update_style_call_without_subdir_still_gets_only_the_plugin_folder(tmp_path, engine):
    worker.use_extracted_tree(_Entry(), _staging(tmp_path))
    clone = tmp_path / "update" / "plugin"
    assert engine._clone_plugin_repo(clone, _Entry.repo, _Entry.sha) == _Entry.sha
    assert (clone / "hermes-security" / "plugin.yaml").is_file()


@pytest.mark.parametrize("url,revision", [
    ("https://github.com/evil/other", "f" * 40),
    (_Entry.repo, "e" * 40),
    (_Entry.repo, None),
])
def test_the_clone_step_answers_only_the_entrys_own_url_and_pin(tmp_path, engine, url, revision):
    worker.use_extracted_tree(_Entry(), _staging(tmp_path))
    with pytest.raises(engine.PluginOperationError) as caught:
        engine._clone_plugin_repo(tmp_path / "c" / "plugin", url, revision, "hermes-security")
    assert caught.value.failure_class == "invalid_source"
    assert not (tmp_path / "c").exists()


@pytest.mark.parametrize("meta", [
    {"repo": "https://github.com/someone/else"},
    {"sha": "e" * 40},
    {"subdir": "other-plugin"},
    {"subdir": "../escape"},
    {"sha": "short"},
])
def test_a_staging_folder_for_another_plugin_or_pin_is_refused(tmp_path, engine, meta):
    with pytest.raises(worker.Refused) as caught:
        worker.use_extracted_tree(_Entry(), _staging(tmp_path, **meta))
    assert caught.value.code == "source_mismatch"
    assert engine._resolve_git_executable() is not None, "nothing of the engine was changed"


def test_a_staging_folder_without_its_description_or_tree_is_refused(tmp_path, engine):
    staging = _staging(tmp_path)
    (staging / worker.SOURCE_FILE).unlink()
    with pytest.raises(worker.Refused):
        worker.use_extracted_tree(_Entry(), staging)
    staging = _staging(tmp_path / "b")
    import shutil

    shutil.rmtree(staging / "tree")
    with pytest.raises(worker.Refused):
        worker.use_extracted_tree(_Entry(), staging)


def test_a_link_planted_in_the_staging_folder_is_refused(tmp_path, engine):
    staging = _staging(tmp_path)
    try:
        (staging / "tree" / "planted").symlink_to(tmp_path)
    except OSError:
        pytest.skip("this Windows account cannot create symlinks")
    with pytest.raises(worker.Refused) as caught:
        worker.use_extracted_tree(_Entry(), staging)
    assert caught.value.code == "unsafe_archive"


def test_a_root_plugin_fills_the_clone_folder_itself(tmp_path, engine):
    class Root(_Entry):
        subdir = ""

    worker.use_extracted_tree(Root(), _staging(tmp_path, subdir=""))
    clone = tmp_path / "root" / "plugin"
    assert engine._clone_plugin_repo(clone, Root.repo, Root.sha, None) == Root.sha
    assert (clone / "plugin.yaml").is_file()


def test_source_is_only_for_install(tmp_path, capsys, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "path", list(sys.path))
    assert worker.main(["--hermes-root", str(tmp_path), "enable", "--name", "demo", "--source", str(tmp_path)]) == 1
    line = next(line for line in capsys.readouterr().out.splitlines() if line.startswith(worker.RESULT))
    assert json.loads(line.removeprefix(worker.RESULT)) == {"ok": False, "code": "invalid_request"}


def test_the_new_refusals_have_spanish_texts():
    from core.engine_plugins import ERRORS

    for code in ("source_mismatch", "unsafe_archive"):
        assert code in ERRORS
