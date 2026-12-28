"""Plain texts (audit 2026-12-20) for the messages Core and the wizard write in Python.

What people read is in Spanish, with its accents and with «tú». This test reads the strings of
core/ and wizard/ (not docstrings, logs or prints) and fails on a common word without its accent
(«instalacion»), on voseo («revisá») and on a message that is only an English label («Ready»).
The words live in tests/fixtures/plain_text_rules.json, shared with tests/js/plain_texts.test.mjs,
which covers the screens. test_brand_iris_first.py guards the engine's name.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "tests/fixtures/plain_text_rules.json").read_text(encoding="utf-8"))
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
# Fields that carry a sentence to the screen: here even a single word counts.
MESSAGE_KEYS = {"detail", "description", "error", "hint", "label", "message", "reason", "summary", "title", "warning"}

# Exact pieces that look wrong and are not, and why.
ALLOWED = {
    "core/hermes_bridge.py": ["`emocion`"],  # a field name inside the model prompt
    "core/personality.py": ["`emocion`", '"emocion"'],  # a field name inside the model prompt
    "wizard/autostart.py": ["al iniciar sesion."],  # a comment inside a .vbs file, kept in plain ASCII
}
# Files whose strings are not messages, and why.
SKIPPED = {
    "core/vision_snapshot.py": "patterns that read what the user says, with and without accents",
    "core/widget_catalog.py": "generated from apps/*/app.json, which the screens' test covers",
}


def _words(words: list[str], extra: str = "") -> re.Pattern[str]:
    # Not inside a path or a name («core/rapido.py»), but yes at the end of a sentence («rápido.»).
    return re.compile(rf"(?<![\w./-])(?:{'|'.join(words)}{extra})(?![\w/-]|\.\w)", re.IGNORECASE)


ACCENTS = _words(RULES["missing_accents"], r"|[^\W\d_]{2,}cion")
VOSEO = _words(RULES["voseo"])
LABELS = {label.lower() for label in RULES["english_labels"]}


def _quiet_nodes(tree: ast.AST) -> set[int]:
    """Docstrings, and the arguments of logs."""
    quiet: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                quiet.add(id(first.value))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS:
            owner = getattr(node.func.value, "id", "") or getattr(node.func.value, "attr", "")
            if "log" in owner.lower():
                quiet.update(id(sub) for sub in ast.walk(node))
    return quiet


def _message_nodes(tree: ast.AST) -> set[int]:
    """Values of `"detail": "…"` and `detail="…"`: what the screen shows."""
    shown: set[int] = set()
    for node in ast.walk(tree):
        values = []
        if isinstance(node, ast.Dict):
            values = [value for key, value in zip(node.keys, node.values)
                      if isinstance(key, ast.Constant) and key.value in MESSAGE_KEYS]
        elif isinstance(node, ast.Call):
            values = [keyword.value for keyword in node.keywords if keyword.arg in MESSAGE_KEYS]
        for value in values:
            shown.update(id(sub) for sub in ast.walk(value) if isinstance(sub, ast.Constant))
    return shown


def _problems(source: str, name: str) -> list[str]:
    tree = ast.parse(source)
    quiet, shown = _quiet_nodes(tree), _message_nodes(tree)
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or id(node) in quiet:
            continue
        text = " ".join(node.value.split())
        for piece in ALLOWED.get(name, ()):
            text = text.replace(piece, "")
        message = id(node) in shown
        if message and text[:1].isupper() and text.lower() in LABELS:
            found.append(f"inglés · {name}:{node.lineno}: {text}")
        if " " not in text and not (message and text[:1].isupper()):
            continue  # a single word is a name inside the program
        for kind, pattern in (("tilde", ACCENTS), ("voseo", VOSEO)):
            match = pattern.search(text)
            if match:
                found.append(f"{kind} · {name}:{node.lineno}: «{match.group()}» in {text[:120]!r}")
    return found


def test_messages_are_in_spanish_with_accents_and_tu() -> None:
    found = []
    for folder in ("core", "wizard"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            if name not in SKIPPED:
                found += _problems(path.read_text(encoding="utf-8-sig"), name)
    assert found == [], "Write the accents, use «tú», and say labels in Spanish."


def test_the_reader_catches_mistakes_and_leaves_code_alone() -> None:
    def kinds(source: str) -> list[str]:
        return [item.split(" · ")[0] for item in _problems(source, "x.py")]

    assert kinds('raise ValueError("No se encontro la instalacion local.")') == ["tilde"]
    assert kinds('item = {"detail": f"Hay una actualizacion de {name}"}') == ["tilde"]
    assert kinds('raise ValueError("El motor abre rapido.")') == ["tilde"]  # also right before the period
    assert kinds('raise ValueError("Falta core/rapido.py en esta copia")') == []
    assert kinds('error = "Probá de nuevo en un minuto."') == ["voseo"]
    assert kinds('check(label="Ready", status="ready")') == ["inglés"]
    assert kinds('return {"label": "Listo", "status": "Ready"}') == []
    assert kinds('"""La seleccion."""\nlogger.warning("Configuracion rota %s", x)\nkey = "sesion"') == []
    assert kinds('message = "La versión y la sesión están listas."') == []


def test_the_exceptions_stay_true() -> None:
    for name in [*ALLOWED, *SKIPPED]:
        source = (ROOT / name).read_text(encoding="utf-8-sig")
        for piece in ALLOWED.get(name, ()):
            assert piece in source, f"{name}: {piece}"
