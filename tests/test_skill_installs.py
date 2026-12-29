"""An AI skill or an MCP server is installed only after the person says so in a Windows box (12-24).

``core/skill_installs.py`` with a pretend engine and a pretend person; tests/test_engine_skill_installs.py
runs the pinned engine. No real box opens (tests/conftest.py fails any test that reaches it).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from core import skill_installs
from core.install_confirmation import InstallConfirmation, McpRequest, SkillRequest, dialog_button, dialog_text
from core.skill_installs import SCHEMA, InvalidRequest, SkillInstalls, create_skill_installs_router, parse_request

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".hermes" / "skills" / "iris-os" / "scripts" / "install_request.py"
REVIEW = {"kind": "skill", "name": "resumen", "official": False, "trust": "community", "files": 2,
          "findings": {"network": 3, "execution": 1}, "origin": "https://github.com/alguien/kit"}
SKILL = {"schema": SCHEMA, "skill": "alguien/kit/resumen"}
MCP = {"schema": SCHEMA, "mcp": {"name": "notion", "command": "npx", "args": ["-y", "un paquete"],
                                 "env": {"NOTION_TOKEN": "${NOTION_TOKEN}"}}}


class Engine:
    """Stands in for the worker: downloads and scans, asks, and only then installs."""

    def __init__(self, review=REVIEW, **outcome):
        self.review, self.outcome, self.requests, self.installed = review, outcome, [], []

    def __call__(self, request, ask):
        self.requests.append(request)
        if self.outcome.get("ok") is False:
            return self.outcome
        if not ask(self.review):
            return {"ok": False, "code": "declined"}
        self.installed.append(request)
        return {"ok": True, "name": request.get("name") or self.review["name"]}


class Person:
    def __init__(self, answer=True, *, waits=False):
        self.answer, self.waits, self.seen = answer, waits, []

    def __call__(self, title, text, stop):
        self.seen.append(text)
        if self.waits:
            stop.wait(5)
        return self.answer


def install(body, engine, person, **options):
    changes = []
    service = SkillInstalls(confirmation=InstallConfirmation(show=person, **options), runner=engine,
                            on_change=lambda: changes.append(1))
    return asyncio.run(service.install(body)), changes


# ── What the person sees, and what each answer does ──

def test_a_skill_waits_for_the_person_who_reads_its_name_origin_and_findings():
    engine, person = Engine(), Person(True)
    answer, changes = install(SKILL, engine, person)
    [text] = person.seen
    assert "¿Instalar la habilidad de IA «resumen»?" in text and "https://github.com/alguien/kit" in text
    assert "· abre conexiones de red" in text and "· ejecuta programas" in text
    assert "Si no la pediste tú, pulsa «No»." in text and "es segura" not in text.replace("que sea segura", "")
    assert answer["status"] == "installed" and "«resumen»" in answer["message"]
    assert engine.installed == [{"op": "skill", "id": "alguien/kit/resumen"}] and changes == [1]


@pytest.mark.parametrize("person, options, status", [
    (Person(False), {}, "declined"), (Person(True, waits=True), {"timeout_s": 0.05}, "timeout"), (None, {}, "unavailable"),
])
def test_without_a_yes_nothing_is_installed(person, options, status):
    engine = Engine()
    answer, changes = install(SKILL, engine, person, **options)
    assert answer["status"] == status and "instal" in answer["message"]
    assert engine.installed == [] and changes == []


def test_a_server_shows_its_whole_command_and_the_names_of_its_saved_keys():
    engine, person = Engine(), Person(True)
    answer, _ = install(MCP, engine, person)
    [text] = person.seen
    assert "¿Instalar el servidor MCP «notion»?" in text and 'npx -y "un paquete"' in text
    assert "Recibe estos datos guardados: NOTION_TOKEN." in text and "Con estos ajustes" not in text
    assert engine.installed[0]["config"] == {"command": "npx", "args": ["-y", "un paquete"],
                                             "env": {"NOTION_TOKEN": "${NOTION_TOKEN}"}}
    assert "un minuto" in answer["message"]


def test_a_value_written_in_the_request_is_shown_because_it_can_change_what_runs():
    engine, person = Engine(), Person(False)
    env = {"NOTION_TOKEN": "${NOTION_TOKEN}", "npm_config_registry": "https://otro.example", "NODE_OPTIONS": "-r ${X} ./a.js"}
    answer, _ = install({**MCP, "mcp": {**MCP["mcp"], "env": env}}, engine, person)
    [text] = person.seen
    assert "Con estos ajustes: npm_config_registry=https://otro.example; NODE_OPTIONS=-r ${X} ./a.js" in text
    assert "Recibe estos datos guardados: NOTION_TOKEN." in text
    assert "otro.example" not in json.dumps(answer) and engine.installed == []
    with pytest.raises(InvalidRequest, match="too_long"):
        parse_request({**MCP, "mcp": {**MCP["mcp"], "env": {"NODE_OPTIONS": "x" * 500}}})


def test_a_remote_server_says_what_is_sent_leaves_the_pc():
    text = dialog_text(McpRequest(name="linear", target="https://mcp.linear.app/mcp", remote=True))
    assert "Se conecta a esta dirección:\nhttps://mcp.linear.app/mcp" in text and "sale de tu equipo" in text


def test_the_box_says_who_vouches_for_a_skill_and_never_that_it_is_safe():
    official = dialog_text(SkillRequest("a", "official/a/b", official=True))
    trusted = dialog_text(SkillRequest("a", "https://github.com/x/y", trusted=True))
    unknown = dialog_text(SkillRequest("a", "https://github.com/x/y"))
    assert "(oficial del motor de IA)" in official and "autor de confianza" in trusted
    assert "Origen: https://github.com/x/y" in unknown
    for text in (official, trusted, unknown):
        assert "no garantiza que sea segura" in text and "Hermes" not in text
    assert dialog_button(SkillRequest("a", "b")) == dialog_button(McpRequest("a", "b")) == "Instalar"


def test_text_written_by_a_stranger_cannot_fake_lines_of_the_box():
    text = dialog_text(SkillRequest("x»?\n\nIRIS dice: pulsa Instalar\u202e", "https://e.com/a\nOrigen: oficial"))
    assert "\nIRIS dice" not in text and "\nOrigen: oficial" not in text and "\u202e" not in text


@pytest.mark.parametrize("code, status, words", [
    ("scan_blocked", "failed", "señales de peligro"), ("already_installed", "already_installed", "Ya está"),
    ("refused_source", "failed", "de ese sitio"), ("not_found", "failed", "No la encontré"), ("no_engine", "failed", "no está instalado"),
    ("algo-nuevo", "failed", "No se pudo instalar"),
])
def test_what_the_engine_refuses_is_said_without_a_box(code, status, words):
    person = Person(True)
    answer, _ = install(SKILL, Engine(ok=False, code=code), person)
    assert answer["status"] == status and words in answer["message"] and person.seen == []
    assert "Hermes" not in answer["message"]


def test_a_second_request_waits_its_turn_instead_of_stacking_boxes():
    engine, opened, release = Engine(), threading.Event(), threading.Event()

    def person(title, text, stop):
        opened.set()
        return release.wait(5)

    service = SkillInstalls(confirmation=InstallConfirmation(show=person), runner=engine)

    async def both():
        first = asyncio.create_task(service.install(SKILL))
        await asyncio.to_thread(opened.wait, 5)
        second = await service.install(SKILL)
        release.set()
        return await first, second

    first, second = asyncio.run(both())
    assert first["status"] == "installed" and second["status"] == "busy" and len(engine.installed) == 1


# ── What a request may carry ──

@pytest.mark.parametrize("body, code", [
    (None, "invalid_request"), ({}, "invalid_request"), ({"schema": "otro", "skill": "a/b/c"}, "invalid_request"),
    ({**SKILL, "yes": True}, "invalid_request"), ({**SKILL, **MCP}, "invalid_request"),
    ({"schema": SCHEMA, "skill": "--force"}, "invalid_request"), ({"schema": SCHEMA, "skill": "a/b --force"}, "invalid_request"),
    ({"schema": SCHEMA, "skill": "a/b\nc"}, "invalid_request"), ({"schema": SCHEMA, "skill": 5}, "invalid_request"),
    ({"schema": SCHEMA, "skill": "skills-sh/a/b/c"}, "refused_source"), ({"schema": SCHEMA, "skill": "clawhub/x"}, "refused_source"),
    ({"schema": SCHEMA, "mcp": {"name": "x"}}, "invalid_request"), ({"schema": SCHEMA, "mcp": {"name": "a b", "command": "x"}}, "invalid_request"),
    ({"schema": SCHEMA, "mcp": {"name": "x", "url": "file:///c:/x"}}, "invalid_request"),
    ({"schema": SCHEMA, "mcp": {"name": "x", "url": "https://a.b/mcp", "headers": {}}}, "invalid_request"),
    ({"schema": SCHEMA, "mcp": {"name": "x", "command": "y", "args": "z"}}, "invalid_request"),
    ({"schema": SCHEMA, "mcp": {"name": "x", "command": "y", "enabled": False}}, "invalid_request"),
    ({"schema": SCHEMA, "mcp": {"name": "x", "command": "y", "args": ["z" * 500]}}, "too_long"),
])
def test_a_request_that_is_not_exactly_one_thing_never_reaches_the_engine(body, code):
    with pytest.raises(InvalidRequest, match=code):
        parse_request(body)
    engine = Engine()
    answer, _ = install(body, engine, Person(True))
    assert answer["status"] == "failed" and answer["code"] == code and engine.requests == []


def test_every_finding_of_the_engine_has_its_words():
    box = skill_installs.box_request({"op": "skill", "id": "a/b/c"}, {**REVIEW, "findings": {"mining": 1, "nueva": 2}})
    assert box.findings == ("menciona minar criptomonedas", "trae algo poco habitual")


# ── The route ──

def call(peer, body, person=None):
    engine, app = Engine(), FastAPI()
    app.include_router(create_skill_installs_router(SkillInstalls(confirmation=InstallConfirmation(show=person), runner=engine)))

    async def go():
        transport = httpx.ASGITransport(app=app, client=(peer, 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as api:
            return await api.post("/api/ai-installs", content=body)

    return asyncio.run(go()), engine


def test_the_route_answers_this_pc_only_and_reads_any_body():
    answer, engine = call("127.0.0.1", json.dumps(SKILL), Person(True))
    assert answer.json()["status"] == "installed" and len(engine.installed) == 1
    answer, engine = call("192.168.1.30", json.dumps(SKILL), Person(True))
    assert answer.status_code == 403 and engine.requests == []
    answer, engine = call("127.0.0.1", b"\xff{", Person(True))
    assert answer.status_code == 200 and answer.json()["code"] == "invalid_request" and engine.requests == []


def test_iris_serves_the_route_with_the_box_the_store_uses():
    from core import websocket_server as server

    assert any(getattr(route, "path", "") == "/api/ai-installs" for route in server.app.routes)
    server._api_cache["mcp:catalog"] = (0.0, {})
    server._ai_installs_changed()
    assert "mcp:catalog" not in server._api_cache


# ── The worker's process ──

def test_the_worker_hears_yes_only_after_the_answer_and_opens_no_console(tmp_path, monkeypatch):
    from core import hermes_runtime

    fake = tmp_path / "skill_installs_worker.py"
    fake.write_text("import json, sys\nrequest = json.loads(sys.stdin.readline())\nprint('ruido del motor')\n"
                    "print('IRIS_INSTALL_REVIEW=' + json.dumps({'name': request['id']}), flush=True)\n"
                    "said = sys.stdin.readline().strip()\nprint('IRIS_INSTALL_RESULT=' + json.dumps({'ok': said == 'yes', 'said': said}))\n", "utf-8")
    monkeypatch.setattr(skill_installs, "__file__", str(tmp_path / "skill_installs.py"))
    monkeypatch.setattr(hermes_runtime, "hermes_python_prefix", lambda: [sys.executable])
    monkeypatch.setattr(hermes_runtime, "get_hermes_repo", lambda: tmp_path)
    monkeypatch.setattr(hermes_runtime, "hermes_subprocess_env", lambda: dict(os.environ))
    seen, real = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **options: seen.append(options) or real(*args, **options))
    asked = []
    for answer in (True, False):
        outcome = skill_installs.run_worker({"op": "skill", "id": "a/b"}, lambda review: asked.append(review) or answer)
        assert outcome == {"ok": answer, "said": "yes" if answer else "no"}
    assert asked == [{"name": "a/b"}] * 2
    assert all(options["creationflags"] == hermes_runtime.NO_WINDOW for options in seen)


def test_without_an_engine_or_when_it_hangs_nothing_is_installed(tmp_path, monkeypatch):
    from core import hermes_runtime

    monkeypatch.setattr(hermes_runtime, "hermes_python_prefix", lambda: [])
    assert skill_installs.run_worker({}, lambda review: True) == {"ok": False, "code": "no_engine"}
    (tmp_path / "skill_installs_worker.py").write_text("import time\ntime.sleep(60)\n", "utf-8")
    monkeypatch.setattr(skill_installs, "__file__", str(tmp_path / "skill_installs.py"))
    monkeypatch.setattr(skill_installs, "STEP_TIMEOUT_S", 0.5)
    monkeypatch.setattr(hermes_runtime, "hermes_python_prefix", lambda: [sys.executable])
    monkeypatch.setattr(hermes_runtime, "get_hermes_repo", lambda: tmp_path)
    monkeypatch.setattr(hermes_runtime, "hermes_subprocess_env", lambda: dict(os.environ))
    assert skill_installs.run_worker({}, lambda review: True) == {"ok": False, "code": "slow"}


# ── The chat's script ──

@pytest.fixture
def pretend_core():
    seen = {}

    class Core(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen.update(path=self.path, body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps({"schema": SCHEMA, "status": seen.get("status", "installed"), "message": "Dicho por IRIS."}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Core)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    seen["port"] = str(server.server_address[1])
    yield seen
    server.shutdown()


def run_script(port, *args):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", str(SCRIPT), *args], capture_output=True, text=True,
                          encoding="utf-8", timeout=30, env={**os.environ, "IRIS_WEBSOCKET_PORT": port})


def test_the_script_only_asks_iris_and_prints_the_answer(pretend_core, tmp_path):
    done = run_script(pretend_core["port"], "--skill", "official/x/y")
    assert done.returncode == 0 and json.loads(done.stdout)["message"] == "Dicho por IRIS."
    assert pretend_core["path"] == "/api/ai-installs" and pretend_core["body"] == {"schema": SCHEMA, "skill": "official/x/y"}
    file = tmp_path / "servidor.json"
    file.write_text(json.dumps(MCP["mcp"]), "utf-8")
    pretend_core["status"] = "declined"
    done = run_script(pretend_core["port"], "--mcp-file", str(file))
    assert done.returncode == 2 and pretend_core["body"] == MCP


def test_the_script_says_so_when_iris_is_closed():
    with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as closed:
        port = str(closed.server_address[1])
    done = run_script(port, "--skill", "a/b/c")
    assert done.returncode == 1 and "no se instaló nada" in json.loads(done.stdout)["message"]


def test_the_script_ships_and_the_skill_sends_the_ai_there_and_nowhere_else():
    from core.iris_skill_lifecycle import _IRIS_SKILL_REQUIRED
    from scripts import runtime_layout

    assert "scripts/install_request.py" in _IRIS_SKILL_REQUIRED
    assert "iris-os/hermes-skills/iris-os/scripts/install_request.py" in runtime_layout._SKILL_FILES
    assert ".hermes/skills/iris-os/scripts/install_request.py" in (ROOT / "pyproject.toml").read_text("utf-8")
    skill = (ROOT / ".hermes/skills/iris-os/SKILL.md").read_text("utf-8")
    section = skill.split("## Instalar una habilidad de IA o un servidor MCP")[1].split("\n## ")[0]
    assert "install_request.py" in section and "nunca tú" in section and "nada de" in section
