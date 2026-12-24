"""Every internal engine module IRIS uses still exists in the pinned engine (audit 2026-12-20).

IRIS' workers run inside the AI engine's Python and import its internal modules, some of them
from scripts kept in strings. Upstream moves those modules without notice, and until now only a
build-time script would have told. Here the imports are read from IRIS' own source, so a new one is
covered the day it is written, and the pinned engine's own Python then imports all of them, with a
throwaway home and no network.

Which engine: the one pinned in scripts/runtime_sources.json, never another version.
- ``IRIS_ENGINE_ROOT`` and ``IRIS_ENGINE_PYTHON``: an engine source tree and its interpreter
  (.github/workflows/windows-nightly.yml prepares both);
- otherwise the IRIS installed on this PC, when it carries exactly the pinned engine. It is only
  read: its Python runs with ``-B`` and every home and temporary folder redirected.
Without either, the import test skips and says which engine it needs.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from scripts.hermes_source import CODE_DIRECTORIES
from scripts.verify_hermes_contract import isolated_environment

ROOT = Path(__file__).resolve().parents[1]
PROBE = Path(__file__).resolve().parent / "fixtures" / "engine_contract_probe.py"
# The packages the build ships, and the single modules at the engine's root that IRIS uses.
ENGINE_PACKAGES = CODE_DIRECTORIES | {"hermes_constants", "toolsets"}
IRIS_PACKAGES = frozenset({"core", "wizard", "hardware", "personality", "scripts", "face"})
IMPORT_ERRORS = frozenset({"ImportError", "ModuleNotFoundError"})
# Read only on engines without pm.extras (0.21.4), and the pinned one must have it: the same test
# requires that import. (file, module, name, attribute; * = all of them)
OLDER_ENGINES = {
    ("wizard/hermes_messaging_worker.py", "hermes_constants", "", "find_node_executable_on_path"),
    ("wizard/hermes_messaging_worker.py", "tools", "lazy_deps", "*"),
}


# ── What IRIS uses, read from its source ───────────────────────────────────

def _text(node: ast.AST) -> str | None:
    """The text of a string literal; the values an f-string inserts become ``0``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else "0" for part in node.values)
    return None


def _top(module: str) -> str:
    return module.partition(".")[0]


def _caught(handler: ast.ExceptHandler) -> set[str]:
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return {kind.id for kind in kinds if isinstance(kind, ast.Name)}


def _attributes(scope: ast.AST, alias: str) -> list[str]:
    """``alias.a.b`` read in the scope of the import, except what the code checks with
    ``hasattr``/``getattr`` or an ``except AttributeError`` first."""
    guarded, tolerated, inner, chains = set(), set(), set(), set()
    for node in ast.walk(scope):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"hasattr", "getattr"}
                and len(node.args) > 1 and isinstance(node.args[0], ast.Name) and node.args[0].id == alias
                and isinstance(node.args[1], ast.Constant)):
            guarded.add(node.args[1].value)
        if isinstance(node, ast.Try) and any("AttributeError" in _caught(handler) for handler in node.handlers):
            tolerated |= {id(child) for statement in node.body for child in ast.walk(statement)}
    for node in ast.walk(scope):
        if not isinstance(node, ast.Attribute) or id(node) in inner:
            continue
        parts, current = [], node
        while isinstance(current, ast.Attribute):
            inner.add(id(current))
            parts.append(current.attr)
            current = current.value
        if (isinstance(current, ast.Name) and current.id == alias and isinstance(node.ctx, ast.Load)
                and parts[-1] not in guarded and id(node) not in tolerated):
            chains.add(".".join(reversed(parts)))
    return sorted(chains)


def _requirements(statement: ast.stmt, scope: ast.AST) -> list[dict[str, Any]]:
    found = []
    if isinstance(statement, ast.Import):
        for item in statement.names:
            if _top(item.name) in ENGINE_PACKAGES:
                alias, chains = item.asname, []
                if alias:
                    chains = _attributes(scope, alias)
                else:  # «import pm.client» binds «pm»: keep the reads that go through pm.client
                    rest = item.name.partition(".")[2]
                    chains = [chain[len(rest) + 1:] if rest else chain for chain in _attributes(scope, _top(item.name))
                              if not rest or chain.startswith(rest + ".")]
                found.append({"module": item.name, "name": "", "attributes": chains})
    elif isinstance(statement, ast.ImportFrom) and statement.level == 0 and _top(statement.module or "") in ENGINE_PACKAGES:
        for item in statement.names:
            found.append({"module": statement.module, "name": item.name,
                          "attributes": _attributes(scope, item.asname or item.name)})
    return found


def _checks(node: ast.AST, scope: ast.AST, where: str) -> Iterator[dict[str, Any]]:
    """One check per import; an import with a fallback on ImportError is one check with both ways."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        scope = node
    if isinstance(node, ast.Try):
        fallbacks = [handler for handler in node.handlers if _caught(handler) & IMPORT_ERRORS]
        ways = [[item for child in part for check in _checks(child, scope, where)
                 for way in check["alternatives"] for item in way]
                for part in ([*node.body, *node.orelse], *(handler.body for handler in fallbacks))]
        ways = [way for way in ways if way]
        if len(ways) > 1:
            yield {"where": f"{where}:{node.lineno}", "alternatives": ways}
            for child in [*(handler for handler in node.handlers if handler not in fallbacks), *node.finalbody]:
                yield from _checks(child, scope, where)
            return
    for item in _requirements(node, scope):
        yield {"where": f"{where}:{node.lineno}", "alternatives": [[item]]}
    for child in ast.iter_child_nodes(node):
        yield from _checks(child, scope, where)


def _mentions_engine_import(text: str) -> bool:
    words = [line.split() for line in text.splitlines()]
    return any(len(line) > 1 and line[0] in {"from", "import"} and _top(line[1].rstrip(",")) in ENGINE_PACKAGES
               and (line[0] == "import" or line[2:3] == ["import"]) for line in words)


def engine_contract(root: Path = ROOT) -> tuple[list[dict[str, Any]], set[str], list[str]]:
    """(checks, top-level names that are neither IRIS nor stdlib nor engine, unreadable scripts)."""
    checks, others, unreadable = [], set(), []
    folders = [root / "core", root / "wizard", root / ".hermes" / "skills"]
    for path in sorted(file for folder in folders for file in folder.rglob("*.py")):
        name = path.relative_to(root).as_posix()
        trees = [(ast.parse(path.read_text("utf-8-sig")), name)]
        parts = {id(value) for node in ast.walk(trees[0][0]) if isinstance(node, ast.JoinedStr) for value in node.values}
        for node in ast.walk(trees[0][0]):
            text = None if id(node) in parts else _text(node)
            if not text or not _mentions_engine_import(text):
                continue
            try:
                trees.append((ast.parse(textwrap.dedent(text)), f"{name}:{node.lineno} (script)"))
            except SyntaxError as exc:
                unreadable.append(f"{name}:{node.lineno}: {exc.msg}")
        for tree, where in trees:
            checks.extend(_checks(tree, tree, where))
            for node in ast.walk(tree):
                modules = ([item.name for item in node.names] if isinstance(node, ast.Import)
                           else [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
                others |= {_top(module) for module in modules}
    return checks, others - ENGINE_PACKAGES - IRIS_PACKAGES - sys.stdlib_module_names, unreadable


# ── The pinned engine ──────────────────────────────────────────────────────

def _pin(document: Path) -> dict[str, Any]:
    return json.loads(document.read_text("utf-8"))["hermes"]


def _identity(pin: dict[str, Any]) -> tuple[Any, ...]:
    """Everything that decides the engine's files: version, commit, archive, IRIS' patches and added files."""
    return (pin["version"], pin["revision"], pin["source_archive_sha256"],
            json.dumps([pin.get("source_patches"), pin.get("source_additions"),
                        [{key: value for key, value in plugin.items() if key != "reason"}
                         for plugin in pin.get("bundled_plugins") or []]], sort_keys=True))


def pinned_engine() -> tuple[Path, Path]:
    """(source tree, interpreter) of the pinned engine; skips, saying what is missing, without one."""
    pin = _pin(ROOT / "scripts" / "runtime_sources.json")
    wanted = f"{pin['version']} ({pin['revision'][:8]})"
    declared = [os.environ.get(name, "").strip() for name in ("IRIS_ENGINE_ROOT", "IRIS_ENGINE_PYTHON")]
    if any(declared):
        # A wrong setting must fail, not hide the check.
        assert all(declared), "set both IRIS_ENGINE_ROOT and IRIS_ENGINE_PYTHON"
        source, python = Path(declared[0]), Path(declared[1])
        assert (source / "hermes_cli" / "__init__.py").is_file() and python.is_file(), declared
        carried = source / "runtime-pin.json"
        stamp = json.loads((source / "install-stamp.json").read_text("utf-8")) if not carried.is_file() else {}
        revision = _revision(json.loads(carried.read_text("utf-8"))) if carried.is_file() else stamp.get("commit")
        assert revision == pin["revision"], f"IRIS_ENGINE_ROOT is {revision}, the pin asks for {wanted}"
        return source, python
    seen = []
    base = os.environ.get("LOCALAPPDATA", "").strip()
    versions = Path(base) / "Programs" / "Iris OS" / "v" if os.name == "nt" and base else None
    for folder in sorted(versions.iterdir()) if versions and versions.is_dir() else []:
        document, python = folder / "runtime-pin.json", folder / "runtimes" / "hermes" / "python.exe"
        if not document.is_file() or not python.is_file() or not (folder / "hermes").is_dir():
            continue
        installed = _pin(document)
        if _identity(installed) == _identity(pin):
            return folder / "hermes", python
        seen.append(f"{installed['version']} ({installed['revision'][:8]})")
    pytest.skip(f"the AI engine {wanted} is not available: install the IRIS that carries it or set IRIS_ENGINE_ROOT "
                f"and IRIS_ENGINE_PYTHON (found: {', '.join(seen) or 'none'})")


def _revision(document: dict[str, Any]) -> str | None:
    return (document.get("hermes") or document).get("revision")


# ── Tests ──────────────────────────────────────────────────────────────────

def _sources(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(textwrap.dedent(text), "utf-8")
    return tmp_path


def test_the_contract_is_read_from_plain_imports_scripts_and_fallbacks(tmp_path):
    root = _sources(tmp_path, {
        "core/worker.py": '''
            import json
            import httpx
            from core import config

            def use():
                import pm.client
                from hermes_cli import kanban_db as kb
                kb.create_task(pm.client.build())
                kb.old_name if hasattr(kb, "old_name") else None

            SCRIPT = f"""
            from tools.cronjob_tools import cronjob
            print({1 + 1})
            """
            ''',
        "wizard/other.py": """
            try:
                from speech.wake_word.listener import check
            except ImportError:
                from tools.wake_word import check
            try:
                from gateway.status import stop
            except Exception:
                stop = None
            """,
    })
    checks, others, unreadable = engine_contract(root)
    assert unreadable == [] and others == {"httpx"}
    assert [[(item["module"], item["name"], item["attributes"]) for item in way]
            for check in checks for way in check["alternatives"]] == [
        [("pm.client", "", ["build"])],
        [("hermes_cli", "kanban_db", ["create_task"])],
        [("tools.cronjob_tools", "cronjob", [])],
        [("speech.wake_word.listener", "check", [])],
        [("tools.wake_word", "check", [])],
        [("gateway.status", "stop", [])],
    ]
    assert [len(check["alternatives"]) for check in checks] == [1, 1, 1, 2, 1]  # the wake word has two ways


def test_a_script_that_cannot_be_read_is_reported_instead_of_ignored(tmp_path):
    root = _sources(tmp_path, {"core/worker.py": 'SCRIPT = "from hermes_cli import config\\nif True print(1)\\n"\n'})
    assert [line.partition(": ")[0] for line in engine_contract(root)[2]] == ["core/worker.py:1"]


def test_iris_contract_covers_every_file_that_uses_the_engine():
    checks, _others, unreadable = engine_contract()
    assert unreadable == [], "make these scripts readable or their imports go unchecked"
    modules = {item["module"] for check in checks for way in check["alternatives"] for item in way}
    files = {check["where"].partition(":")[0] for check in checks}
    # Not exact counts: only a floor, so a broken scan cannot pass as «nothing to check».
    assert len(modules) >= 50 and len(files) >= 15, (sorted(modules), sorted(files))
    assert {"core/hermes_kanban.py", "core/hermes_cron.py", "wizard/provider_sync.py"} <= files  # scripts in strings


def _drop_older_engines(checks: list[dict[str, Any]]) -> set[tuple[str, str, str, str]]:
    """Take the declared exceptions out of the checks; returns the ones that were found."""
    found = set()
    for check in checks:
        for item in (item for way in check["alternatives"] for item in way):
            use = (check["where"].partition(":")[0], item["module"], item["name"])
            matched = {(*use, name) for name in [*item["attributes"], "*"] if (*use, name) in OLDER_ENGINES}
            skipped = {name for *_use, name in matched}
            item["attributes"] = [] if "*" in skipped else sorted(set(item["attributes"]) - skipped)
            found |= matched
    return found


def _probe(root: Path, python: Path, home: Path, checks: list[dict[str, Any]], others: set[str]) -> dict[str, Any]:
    request = json.dumps({"root": str(root), "checks": checks, "unclassified": sorted(others),
                          "packages": sorted(ENGINE_PACKAGES)})
    result = subprocess.run([str(python), "-E", "-s", "-B", "-X", "utf8", str(PROBE)], input=request, cwd=home,
                            env=isolated_environment(home), capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stderr[-4000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_the_pinned_engine_has_every_module_and_name_iris_uses(tmp_path):
    root, python = pinned_engine()
    checks, others, _unreadable = engine_contract()
    assert _drop_older_engines(checks) == OLDER_ENGINES, "an exception nobody uses any more: remove it"
    answer = _probe(root, python, tmp_path, checks, others)
    assert answer["failures"] == [], "the pinned engine changed under IRIS:\n" + "\n".join(answer["failures"])
    assert answer["unclassified"] == [], "add these engine modules to ENGINE_PACKAGES"
    assert answer["modules"] >= 50


def test_the_probe_reports_what_is_missing_and_accepts_a_working_fallback(tmp_path):
    """Checked with a small stand-in engine and this Python, so it runs everywhere."""
    engine = _sources(tmp_path / "engine", {
        "hermes_cli/__init__.py": "", "hermes_cli/kanban_db.py": "def create_task(): ...\n",
        "tools/__init__.py": "", "tools/wake_word.py": "check = 1\n", "hermes_extra.py": "",
        "gateway/__init__.py": "raise SystemExit(3)\n",
    })
    root = _sources(tmp_path / "iris", {
        "core/good.py": """
            from hermes_cli import kanban_db as kb
            kb.create_task()
            try:
                from speech.wake_word.listener import check
            except ImportError:
                from tools.wake_word import check
            """,
        "core/moved.py": """
            import hermes_extra
            import gateway.status
            from hermes_cli import kanban_db
            from hermes_cli.models import catalog
            from tools.wake_word import gone
            kanban_db.connect()
            """,
    })
    checks, others, _unreadable = engine_contract(root)
    home = tmp_path / "home"
    home.mkdir()
    answer = _probe(engine, Path(sys.executable), home, checks, others)
    assert answer["unclassified"] == ["hermes_extra"]
    assert [line.partition(": ")[0] for line in answer["failures"]] == [
        "core/moved.py:3", "core/moved.py:4", "core/moved.py:5", "core/moved.py:6"]
    text = "\n".join(answer["failures"])
    assert "import gateway.status: SystemExit" in text and "kanban_db.connect: it no longer exists" in text
    assert "import hermes_cli.models" in text and "from tools.wake_word import gone" in text
