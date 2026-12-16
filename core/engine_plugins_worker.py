"""Executed as a file by the engine's Python; deliberately imports no Iris modules.

Installs, enables, disables or removes one plugin of the engine's reviewed catalog for Iris Store
(``core.engine_plugins``), with the engine's own plugin code:

- ``install``: ``install_catalog_entry`` at the catalog's exact 40-character pin (a clone whose HEAD
  is not that commit is refused), the engine's security scan with every "caution" verdict declined,
  the official removal list, and the plugin published DISABLED.

  With ``--source <folder>`` (the normal case) there is no Git and no clone: Core already downloaded
  GitHub's archive of that commit, checked it and extracted only the plugin's folder
  (``core.engine_plugin_source``). The engine's clone step (``plugins_cmd._clone_plugin_repo``,
  which its installer reads from the facade at call time) then places that folder where the clone
  would have put it and answers the pin, and the engine is told there is no Git
  (``_resolve_git_executable``). Everything after it is the engine's own code, unchanged: the same
  checks, the same ``.install-metadata.json`` record (source, revision, ``pinned`` and the catalog
  block with ``pin``/``sha``), the same ``.hermes-catalog.json``, the same publication. Without
  ``--source`` the engine clones with Git, as before (Core's fallback when Git exists).
- ``enable`` / ``disable``: the plugin's key in ``plugins.enabled`` / ``plugins.disabled``.
- ``remove``: ``dashboard_remove_user_plugin`` (tree, install record, config traces).

The engine's package manager (PM) is not used to change anything in IRIS's Python: IRIS's runtime
is not a PM environment, and PM would first download its own Python and then build a separate
environment (checked on a copy of the runtime with the network cut, 2026-12-09). So:

- PM runs in this process and may only publish an inactive plugin's files (``_inactive_only``);
  anything that would build or change an environment stops before any download.
- A plugin whose declared Python packages are not already in IRIS's runtime is refused before
  its files are published (``needs_packages``), and again before an enable.
- Enable/disable write the two lists themselves (``_set_enabled``), under the engine's selection
  lock and Iris' ``.iris-config.lock``, because the engine's admission transaction is a PM
  environment sync.

Output: ``IRIS_PLUGIN_PHASE=<code>`` lines while working, then one ``IRIS_PLUGIN_RESULT=<json>``.
Never prints the values of environment variables.
"""

from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

PHASE = "IRIS_PLUGIN_PHASE="
RESULT = "IRIS_PLUGIN_RESULT="
REVIEWED_TIERS = ("official", "verified")
LOCK_NAME = ".iris-config.lock"  # core.hermes_api_tools_worker.LOCK_NAME
SOURCE_FILE = "source.json"  # core.engine_plugin_source.SOURCE_FILE
TREE_DIR = "tree"  # core.engine_plugin_source.TREE_DIR
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_SHA = re.compile(r"[0-9a-f]{40}")
_TOOLSET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")
_SKIP_DIRS = frozenset({"tests", "test", "node_modules", "__pycache__", "docs", "examples"})
MAX_SCANNED_FILES = 2000
MAX_SCANNED_BYTES = 1024 * 1024
# PluginOperationError.failure_class values Iris explains in Spanish (core.engine_plugins).
KNOWN_FAILURES = frozenset({
    "git_missing", "clone_failed", "invalid_source", "removed_from_catalog", "incompatible",
    "already_installed", "manifest_invalid", "deps_failed", "permission", "filesystem_error",
})
_SAFE_PART = re.compile(r"[^<>:\"|?*\\/\x00-\x1f]{1,255}")


class Refused(Exception):
    """A step Iris refuses itself; ``code`` is one of core.engine_plugins' message keys."""

    def __init__(self, code: str, count: int = 0):
        super().__init__(code)
        self.code = code
        self.count = count


def phase(code: str) -> None:
    print(PHASE + code, flush=True)


def _cause(exc: BaseException, kind: type) -> BaseException | None:
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, kind):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def _inactive_only() -> None:
    """Let PM publish only an inactive plugin's files, in this process, never download or build.

    ``is_runtime`` makes PM work here instead of starting its own worker on a Python it would
    download; ``runtime_python`` (that download) and every sync other than "publish this disabled
    plugin" (``_publish_unbuilt``, what PM itself does for one) refuse.
    """
    import pm.client
    import pm.install
    import pm.runtime
    from pm.publication import StagedPlugin

    def no_runtime(*_args, **_kwargs):
        raise Refused("environment")

    def publish_inactive(extras, *, package, plugins, **_kwargs):
        change = pm.install._publication(plugins)
        if not (isinstance(change, StagedPlugin) and not change.active):
            raise Refused("environment")
        pm.install._publish_unbuilt(change, "inactive plugin")

    pm.runtime.is_runtime = lambda: True
    pm.client.is_runtime = lambda: True
    pm.runtime.runtime_python = no_runtime
    pm.install._sync_locked = publish_inactive


@contextmanager
def _iris_config_lock(home: Path):
    """``core.hermes_api_tools_worker._iris_config_lock``: one byte of ``<home>/.iris-config.lock``."""
    path = home / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _home() -> Path:
    return Path(os.environ["HERMES_HOME"]).resolve()


def _config_lists(raw: dict) -> tuple[set[str], set[str]]:
    plugins = raw.get("plugins") if isinstance(raw.get("plugins"), dict) else {}

    def names(value: object) -> set[str]:
        return {item for item in value if isinstance(item, str) and item} if isinstance(value, list) else set()

    return names(plugins.get("enabled")), names(plugins.get("disabled"))


def _read_config() -> dict:
    from hermes_cli.config import require_readable_config_before_write

    path = _home() / "config.yaml"
    return require_readable_config_before_write(path) if path.exists() else {}


def _set_enabled(key: str, enable: bool) -> bool:
    """``plugins_cmd._activate_key`` without PM's environment sync: same lists, same aliases."""
    from hermes_cli import managed_scope, plugins_cmd
    from hermes_cli.config import atomic_config_write, is_managed

    home = _home()
    config_path = home / "config.yaml"
    aliases = plugins_cmd._plugin_aliases(key)
    with plugins_cmd._selection_lock(), _iris_config_lock(home):
        raw = _read_config()
        enabled, disabled = _config_lists(raw)
        target, other = (enabled, disabled) if enable else (disabled, enabled)
        if key in target and not aliases & other:
            return False
        if is_managed() or managed_scope.is_key_managed("plugins.enabled") \
                or managed_scope.is_key_managed("plugins.disabled"):
            raise Refused("managed")
        plugins_cmd._apply_activation(enabled, disabled, key, aliases, enable=enable)
        replacement = copy.deepcopy(raw)
        section = replacement.get("plugins") if isinstance(replacement.get("plugins"), dict) else {}
        section = {**section, "enabled": sorted(enabled), "disabled": sorted(disabled)}
        replacement["plugins"] = section
        atomic_config_write(config_path, replacement)
    return True


def _unmet_requirements(tree: Path) -> list[str]:
    """Declared Python packages this runtime does not have (read from files, no plugin code runs)."""
    from hermes_cli.plugins_loader import missing_dependencies_in

    return list(missing_dependencies_in(tree))


def scan_toolsets(tree: Path) -> list[str]:
    """Toolsets named literally in ``register_tool(..., toolset=...)`` calls, read with ``ast`` only.

    A first guess for Permisos before the plugin ever runs; the enable step adds what the engine's
    registry really holds.
    """
    found: set[str] = set()
    files = 0
    for path in sorted(tree.rglob("*.py")):
        relative = path.relative_to(tree).parts
        if any(part.startswith(".") or part in _SKIP_DIRS for part in relative[:-1]):
            continue
        files += 1
        if files > MAX_SCANNED_FILES:
            break
        try:
            if path.stat().st_size > MAX_SCANNED_BYTES:
                continue
            module = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(module):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            if name != "register_tool":
                continue
            value = next((kw.value for kw in node.keywords if kw.arg == "toolset"), None)
            if value is None and len(node.args) >= 2:
                value = node.args[1]
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and _TOOLSET.fullmatch(value.value):
                found.add(value.value)
    return sorted(found)[:64]


def _server_slug(name: str) -> str:
    """``core.hermes_api_tools_worker._server_slug`` (the engine's portable MCP toolset name)."""
    slug = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "_-") else "-" for ch in name.lower())
    return slug.strip("-_") or "plugin"


def mcp_servers(tree: Path) -> list[str]:
    """The toolsets of the MCP servers a portable package (``plugin.json``) declares in ``mcp.json``."""
    if (tree / "plugin.yaml").exists() or (tree / "plugin.yml").exists() or not (tree / "plugin.json").exists():
        return []
    try:
        declared = json.loads((tree / "mcp.json").read_text("utf-8")).get("mcpServers")
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(declared, dict):
        return []
    return sorted({_server_slug(name) for name in declared if isinstance(name, str) and name})[:64]


def _live_toolsets(key: str) -> list[str]:
    """The toolsets of the tools the engine registered for *key* once loaded (best effort)."""
    try:
        from hermes_cli.plugins import discover_plugins, get_plugin_manager
        from tools.registry import registry

        discover_plugins(force=True)
        loaded = getattr(get_plugin_manager(), "_plugins", {}).get(key)
        names = list(getattr(loaded, "tools_registered", None) or ())
        toolsets = {getattr(registry.get_entry(name), "toolset", None) for name in names}
        return sorted(t for t in toolsets if isinstance(t, str) and _TOOLSET.fullmatch(t))[:64]
    except Exception:
        return []


def _plugin_dir(name: str) -> Path | None:
    from hermes_cli import plugins_cmd

    target = plugins_cmd._catalog_installed_dir(name)
    if target is None:
        entry = plugins_cmd._find_plugin_entry(name)
        if entry is not None and entry[3] != "bundled" and entry[4]:
            target = Path(str(entry[4]))
    return target if target is not None and target.is_dir() else None


def describe(name: str, target: Path, key: str) -> dict:
    manifest = {}
    try:
        from hermes_cli import plugins_cmd

        manifest = plugins_cmd._read_manifest(target) or {}
    except Exception:
        pass
    version = manifest.get("version") if isinstance(manifest.get("version"), str) else ""
    return {
        "name": name, "key": key, "folder": target.name, "version": version[:64],
        "toolsets": scan_toolsets(target), "mcp_servers": mcp_servers(target),
    }


def read_source(source: Path) -> tuple[dict, Path]:
    """Core's ``source.json`` and the extracted ``tree/`` next to it (``core.engine_plugin_source``)."""
    try:
        meta = json.loads((source / SOURCE_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        raise Refused("source_mismatch") from None
    tree = source / TREE_DIR
    subdir = meta.get("subdir") if isinstance(meta, dict) else None
    if not (isinstance(meta, dict) and isinstance(meta.get("repo"), str) and isinstance(meta.get("sha"), str)
            and _SHA.fullmatch(meta["sha"]) and isinstance(subdir, str)
            and all(_SAFE_PART.fullmatch(part) and part not in {".", ".."} for part in subdir.split("/") if subdir)
            and tree.is_dir() and not tree.is_symlink()):
        raise Refused("source_mismatch")
    return meta, tree


def refuse_links(tree: Path) -> None:
    """Only regular files and folders: a link would point the engine outside the plugin."""
    import stat

    for root, dirs, names in os.walk(tree):
        for item in (*dirs, *names):
            info = os.lstat(os.path.join(root, item))
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 \
                    or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise Refused("unsafe_archive")


def use_extracted_tree(entry, source: Path) -> None:
    """The engine's clone step, for this one install, without Git or network: place Core's folder.

    The installer calls ``_clone_plugin_repo(tmp_clone, git_url, revision, subdir)`` and then reads
    ``tmp_clone/<subdir>``; it learns the installed commit from the return value. Only the catalog
    entry's own URL at its own pin is answered, and only once; anything else is refused, never cloned.
    """
    import shutil

    from hermes_cli import plugins_cmd
    from hermes_cli.plugin_catalog import _normalize_repo

    meta, tree = read_source(source)
    git_url, subdir = plugins_cmd._resolve_git_url(entry.install_identifier)
    subdir = (subdir or "").strip("/")
    pin = entry.sha.lower()
    if (_normalize_repo(meta["repo"]) != _normalize_repo(entry.repo) or meta["sha"] != pin
            or meta["subdir"].strip("/") != subdir):
        raise Refused("source_mismatch")
    refuse_links(tree)
    placed: list[Path] = []

    def clone_from_tree(tmp_clone: Path, url: str, revision=None, _subdir=None) -> str:
        if placed or url != git_url or str(revision or "").lower() != pin:
            raise plugins_cmd.PluginOperationError("Only the reviewed pin is installed without Git.",
                                                   failure_class="invalid_source")
        target = Path(tmp_clone).joinpath(*subdir.split("/")) if subdir else Path(tmp_clone)
        shutil.copytree(tree, target)  # creates tmp_clone (and the folders above the plugin) like a clone
        placed.append(target)
        return pin

    plugins_cmd._clone_plugin_repo = clone_from_tree
    plugins_cmd._resolve_git_executable = lambda: None  # this install runs no git (and needs none)


def op_install(name: str, sha: str, source: Path | None = None) -> dict:
    from hermes_cli import plugins_cmd
    from hermes_cli.plugin_catalog import get_catalog_entry
    from hermes_cli.plugins_cmd_catalog import install_catalog_entry

    entry = get_catalog_entry(name)
    if entry is None:
        raise Refused("not_in_catalog")
    if entry.tier not in REVIEWED_TIERS:
        raise Refused("not_reviewed")
    if entry.sha != sha:
        raise Refused("pin_changed")
    enabled, _ = _config_lists(_read_config())
    if name in enabled:
        raise Refused("enabled_elsewhere")
    if source is not None:
        use_extracted_tree(entry, source)
    elif plugins_cmd._resolve_git_executable() is None:
        raise Refused("git_missing")

    def check_tree(manifest: dict, tree: Path):
        phase("checking")
        if manifest.get("name") in _config_lists(_read_config())[0]:
            raise Refused("enabled_elsewhere")
        unmet = _unmet_requirements(tree)
        if unmet:
            raise Refused("needs_packages", len(unmet))
        return None

    _inactive_only()
    phase("catalog" if source is not None else "downloading")  # the removal list is read either way
    notes: list = []
    target, _manifest, installed = install_catalog_entry(
        entry, force=False, ref=entry.sha, scan_decision_cb=lambda _report: False,
        before_swap=check_tree, inspected_sha=entry.sha, scan_notes=notes)
    phase("finishing")
    key = plugins_cmd._resolve_plugin_key(installed) or installed
    _set_enabled(key, False)  # installed disabled, also a provider plugin that would start on its own
    return {**describe(name, Path(target), key), "scan_notes": len(notes)}


def op_enable(name: str) -> dict:
    from hermes_cli import plugins_cmd

    target = _plugin_dir(name)
    key = plugins_cmd._resolve_plugin_key(name) if target is not None else None
    if target is None or key is None:
        raise Refused("not_installed")
    plugins_cmd._refuse_recalled_entry(plugins_cmd._find_plugin_entry(key))
    unmet = _unmet_requirements(target)
    if unmet:
        raise Refused("needs_packages", len(unmet))
    phase("enabling")
    _set_enabled(key, True)
    phase("loading")
    live = _live_toolsets(key)
    try:
        plugins_cmd._toggle_plugin_toolset(key, enable=True)
    except Exception:
        pass  # only the saved per-platform lists; Permisos' blocks do not depend on it
    reloaded = False
    try:
        from hermes_cli.plugins_activation import reload_running_gateway

        reloaded = bool((reload_running_gateway() or {}).get("reloaded"))
    except Exception:
        reloaded = False
    info = describe(name, target, key)
    info["toolsets"] = sorted(set(info["toolsets"]) | set(live))[:64]
    return {**info, "live": reloaded}


def op_disable(name: str) -> dict:
    from hermes_cli import plugins_cmd

    target = _plugin_dir(name)
    key = plugins_cmd._resolve_plugin_key(name) if target is not None else None
    if target is None or key is None:
        raise Refused("not_installed")
    toolset_key = None
    try:
        toolset_key = plugins_cmd._saved_list_toolset_key(key)
    except Exception:
        toolset_key = None
    phase("disabling")
    changed = _set_enabled(key, False)
    if changed and toolset_key:
        try:
            plugins_cmd._toggle_plugin_toolset(key, enable=False, toolset_key=toolset_key)
        except Exception:
            pass
    return describe(name, target, key)


def op_remove(name: str) -> dict:
    from hermes_cli.plugins_cmd_remove import dashboard_remove_user_plugin

    target = _plugin_dir(name)
    if target is None:
        return {"name": name, "removed": False, "missing": True}
    phase("removing")
    with _iris_config_lock(_home()):
        answer = dashboard_remove_user_plugin(target.name)
    if not isinstance(answer, dict) or answer.get("ok") is not True:
        raise Refused("remove_failed")
    return {"name": name, "removed": True}


def _failure(exc: BaseException) -> dict:
    refused = _cause(exc, Refused)
    if refused is not None:
        return {"ok": False, "code": refused.code, "count": refused.count}
    kind = type(exc).__name__
    if kind == "PluginScanBlocked":
        return {"ok": False, "code": "scan_blocked"}
    if kind == "PluginSourceMoved":
        return {"ok": False, "code": "source_moved"}
    failure = getattr(exc, "failure_class", None)
    if isinstance(failure, str) and failure in KNOWN_FAILURES:
        return {"ok": False, "code": failure}
    return {"ok": False, "code": "unknown"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hermes-root", required=True)
    parser.add_argument("op", choices=("install", "enable", "disable", "remove"))
    parser.add_argument("--name", required=True)
    parser.add_argument("--sha", default="")
    parser.add_argument("--source", default="")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(args.hermes_root).resolve()))
    if not _NAME.fullmatch(args.name) or (args.op == "install" and not _SHA.fullmatch(args.sha)) \
            or (args.source and args.op != "install"):
        payload = {"ok": False, "code": "invalid_request"}
    else:
        try:
            if args.op == "install":
                source = Path(args.source).resolve() if args.source else None
                payload = {"ok": True, **op_install(args.name, args.sha, source)}
            elif args.op == "enable":
                payload = {"ok": True, **op_enable(args.name)}
            elif args.op == "disable":
                payload = {"ok": True, **op_disable(args.name)}
            else:
                payload = {"ok": True, **op_remove(args.name)}
        except BaseException as exc:  # noqa: BLE001 - one JSON answer, never a traceback with paths or values
            payload = _failure(exc)
    print(RESULT + json.dumps(payload, sort_keys=True), flush=True)
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
