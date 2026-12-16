"""Branding rule (audit 2026-12-08) for the messages Core and the wizard send to people.

Messages say «Iris» / «IRIS» or «el motor de IA», never the engine's name. The name stays in
diagnostics, licences, logs, model prompts, internal error texts and the wake phrase «Hey Hermes».
This test reads every string of core/ and wizard/ (not docstrings, log or print calls, header
names or task names) and fails when the name appears outside the short lists below.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"\bHermes\b|\bHERMES\b")
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}

# Whole files that are not user messages, and why.
SKIPPED_FILES = {
    "core/hermes_doctor.py": "Diagnóstico",
    "core/hermes_compatibility.py": "Diagnóstico (compatibilidad del motor)",
    "core/runtime_descriptor.py": "Diagnóstico del runtime incluido",
    "core/agent.py": "console output when Core starts",
    "core/personality.py": "model prompt (Iris' backstory)",
    "core/skills_bridge.py": "model prompt",
    "core/workspace_sync.py": "model prompt",
    "core/hermes_cron.py": "internal errors; the API answers in Spanish",
    "core/hermes_kanban.py": "internal errors; the API answers in Spanish",
    "core/hermes_api_tools.py": "internal errors",
    "core/hermes_service_registry.py": "internal errors",
    "wizard/licenses.py": "licences",
    "wizard/autostart.py": "file names and comments of the autostart entry",
    "wizard/hermes_config.py": "internal errors",
    "wizard/iris_messaging_plugin.py": "model prompt",
}

# Exact snippets that may keep the name inside other files, and why.
ALLOWED_SNIPPETS = {
    "core/hermes_bridge.py": [
        "Invalid Hermes session ID",  # internal ValueError
        "Si Hermes dispone de herramientas",  # model prompt
    ],
    "core/hermes_commands.py": [
        "Show Hermes Agent version", "Toggle the Hey Hermes listener",  # replaced by Spanish overrides
        "Usa la skill instalada de Hermes",  # model prompt
    ],
    "core/hermes_updates.py": ["Hermes Agent v"],  # version line, as the engine prints it
    "core/capability_permissions.py": ["Hermes Agent v"],  # version line, as the engine prints it
    "core/app_references.py": ["<perfil de Hermes>"],  # skill reference read by the model
    "core/hermes_wake.py": ["«Hey Hermes»"],  # the wake phrase
    "core/websocket_server.py": ["Hey Hermes"],  # default wake phrase
    "wizard/app.py": ["PATH no contiene Hermes", "[Hermes sync]"],  # diagnostic detail and console lines
    "wizard/providers.py": ["Hermes 4", "Hermes 3"],  # Nous model names
    "wizard/provider_sync.py": ["the list Hermes itself offers"],  # comment inside a worker script
}


# Whole strings that are data, not text, and why.
ALLOWED_VALUES = {
    "core/hermes_commands.py": {"Hermes"},  # a command's source id; the palette shows «Motor de IA»
    # Patterns that take the engine's name out of catalog titles and descriptions shown in Iris Store.
    "core/engine_plugins.py": {r"\b(?:(The|the|An|an|A|a) )?Hermes( Agent| Desktop)?('s|'(?=\s))?",
                               r"^(?:Hermes(?: Agent)?\s+|hermes-)"},
}


def _hidden_nodes(tree: ast.AST) -> set[int]:
    """Docstrings, log and print calls, task names, header names and log contexts."""
    hidden: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                hidden.add(id(body[0].value))
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        quiet = (
            (isinstance(func, ast.Attribute) and func.attr in LOG_METHODS
             and "log" in (getattr(func.value, "id", "") or getattr(func.value, "attr", "")).lower())
            or (isinstance(func, ast.Name) and func.id == "print")
        )
        if quiet:
            hidden.update(id(sub) for sub in ast.walk(node))
        if isinstance(func, ast.Name) and func.id == "_logged_http_error" and len(node.args) >= 3:
            hidden.update(id(sub) for sub in ast.walk(node.args[2]))  # goes only to the log
        for keyword in node.keywords:
            if keyword.arg == "name":
                hidden.update(id(sub) for sub in ast.walk(keyword.value))  # thread and task names
    return hidden


def _visible_names() -> list[str]:
    found = []
    for folder in ("core", "wizard"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel in SKIPPED_FILES:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            hidden = _hidden_nodes(tree)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or id(node) in hidden:
                    continue
                text = node.value
                if not NAME.search(text) or text.startswith("X-Hermes-") or text in ALLOWED_VALUES.get(rel, ()):
                    continue
                rest = text
                for snippet in ALLOWED_SNIPPETS.get(rel, ()):
                    rest = rest.replace(snippet, "")
                if NAME.search(rest):
                    found.append(f"{rel}:{node.lineno}: {text[:140]!r}")
    return found


def test_backend_messages_say_iris_or_motor_de_ia() -> None:
    assert _visible_names() == [], (
        "Say «Iris», «IRIS» or «el motor de IA» in messages people read. Keep the engine's name only "
        "in diagnostics, licences, logs and model prompts (and list it here with the reason)."
    )


def test_the_allowlists_stay_short_and_true() -> None:
    for rel in [*SKIPPED_FILES, *ALLOWED_SNIPPETS, *ALLOWED_VALUES]:
        assert (ROOT / rel).is_file(), rel
    for rel, snippets in ALLOWED_SNIPPETS.items():
        text = (ROOT / rel).read_text(encoding="utf-8-sig")
        for snippet in snippets:
            assert snippet in text, f"{rel}: {snippet}"
