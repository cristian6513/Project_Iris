"""The engine asks before each computer-use click, key or text; IRIS answers it in the chat turn.

Two halves, both faked: the bridge reading ``approval.request`` from the session stream and
answering ``POST /v1/runs/{id}/approval`` (a mock engine), and Core asking the person in Iris'
own dialog during a local turn (fake surfaces, as in test_desktop_actions.py). No key is pressed.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from core.hermes_bridge import APPROVAL_ASKER
from tests import test_desktop_actions as desktop
from tests.test_hermes_session_transport import FakeHermes, _prepared_api_tools, make_bridge, recorded

core, turn, desk, isolated_gates, camera = desktop.core, desktop.turn, desktop.desk, desktop.isolated_gates, desktop.camera
_prepared_api_tools = _prepared_api_tools
RUN = "run_eff87de77e4947a99fe249f96c385773"  # the recorded turn's run


def approval_sse(session_id: str, **fields) -> bytes:
    event = {"run_id": RUN, "request_id": "req-1", "pattern_key": "cua:click:background",
             "pattern_keys": ["cua:click:background"], "command": "computer_use: click at (120, 340)",
             "description": "Allow computer_use to perform `click`?", "choices": ["once", "session", "deny"],
             "timeout_s": 300, "session_id": session_id, "seq": 5}
    event.update(fields)
    return b"event: approval.request\ndata: " + json.dumps(event).encode() + b"\n\n"


class ApprovingHermes(FakeHermes):
    """The session stream stops at the approval, as the engine's tool does, until it is answered."""

    def __init__(self, run_status: dict | None = None):
        super().__init__("locked_completed.sse")
        self.run_status = run_status
        self.answered = asyncio.Event()
        self.answers: list[dict] = []
        self.waits = True

    def play(self, session_id: str, **fields) -> None:
        raw = recorded("locked_completed.sse", session_id=session_id)
        head, sep, tail = raw.partition(b"event: assistant.completed")
        approval = approval_sse(session_id, **fields)

        async def stream():
            yield head + approval
            if self.waits:
                await asyncio.wait_for(self.answered.wait(), 5)
            yield sep + tail

        self.pending_stream = stream()

    def __call__(self, request: httpx.Request):
        path = request.url.path
        if path == f"/v1/runs/{RUN}/approval":
            self.requests.append((request.method, path, json.loads(request.content)))
            self.auth.append((path, request.headers.get("authorization", "")))
            self.answers.append(json.loads(request.content))
            self.answered.set()
            return httpx.Response(200, json={"ok": True, "status": "resolved"})
        if path == f"/v1/runs/{RUN}" and request.method == "GET":
            self.requests.append((request.method, path, {}))
            if self.run_status is None:
                return httpx.Response(404, json={"error": {"message": "no run"}})
            return httpx.Response(200, json=self.run_status)
        return super().__call__(request)


def converse(bridge, asker):
    async def go():
        token = APPROVAL_ASKER.set(asker)
        try:
            return await bridge.send_message("haz clic en Aceptar")
        finally:
            APPROVAL_ASKER.reset(token)
            await bridge._client.aclose()
    return asyncio.run(go())


# ── The bridge ──


def test_a_computer_use_step_is_asked_and_answered_once_with_the_run_generation(tmp_path):
    hermes = ApprovingHermes(run_status={"status": "running", "execution_generation": 2, "pending_controls": [
        {"kind": "approval", "prompt_id": "req-1", "execution_generation": 2}]})
    bridge = make_bridge(tmp_path, hermes)
    hermes.play(bridge.session_id)
    asked = []

    async def asker(request):
        asked.append(request)
        return "once"

    reply = converse(bridge, asker)

    [request] = asked
    assert (request["action"], request["mode"], request["summary"]) == ("click", "background", "click at (120, 340)")
    assert hermes.answers == [{"request_id": "req-1", "choice": "once", "execution_generation": 2}]
    assert reply["_model_turn"]["status"] == "completed"
    stream_auth = next(auth for path, auth in hermes.auth if path.endswith("/chat/stream"))
    assert all(auth == stream_auth for path, auth in hermes.auth if path.startswith("/v1/runs/"))


def test_without_iris_to_ask_the_step_is_refused_at_once(tmp_path):
    hermes = ApprovingHermes()
    bridge = make_bridge(tmp_path, hermes)
    hermes.play(bridge.session_id, execution_generation=5)  # the event carries it: no lookup needed
    converse(bridge, None)
    assert hermes.answers == [{"request_id": "req-1", "choice": "deny", "execution_generation": 5}]
    assert not [path for method, path, _ in hermes.requests if method == "GET" and path.startswith("/v1/runs/")]


@pytest.mark.parametrize("behaviour", ["raises", "session", "always"])
def test_a_failed_or_wider_answer_becomes_no(tmp_path, behaviour):
    hermes = ApprovingHermes()
    bridge = make_bridge(tmp_path, hermes)
    hermes.play(bridge.session_id)

    async def asker(request):
        if behaviour == "raises":
            raise RuntimeError("the window went away")
        return behaviour

    converse(bridge, asker)
    assert hermes.answers == [{"request_id": "req-1", "choice": "deny"}]


DANGEROUS = {"pattern_key": "recursive_delete", "pattern_keys": ["recursive_delete"], "command": "rm -rf build",
             "description": "recursive delete"}


@pytest.mark.parametrize("choice", ["once", "deny"])
def test_a_dangerous_command_is_asked_and_answered_once(tmp_path, choice):
    """The engine waited five minutes for it, with the chat in silence (2026-12-22)."""
    hermes = ApprovingHermes()
    bridge = make_bridge(tmp_path, hermes)
    hermes.play(bridge.session_id, execution_generation=3, **DANGEROUS)
    asked = []

    async def asker(request):
        asked.append(request)
        return choice

    converse(bridge, asker)
    [request] = asked
    assert request["command"] == "rm -rf build" and "action" not in request
    assert hermes.answers == [{"request_id": "req-1", "choice": choice, "execution_generation": 3}]


def test_a_dangerous_command_with_nobody_to_ask_is_refused_at_once(tmp_path):
    hermes = ApprovingHermes()
    bridge = make_bridge(tmp_path, hermes)
    hermes.play(bridge.session_id, **DANGEROUS)
    converse(bridge, None)
    assert [answer["choice"] for answer in hermes.answers] == ["deny"]


def test_a_question_still_open_when_the_turn_ends_is_dropped(tmp_path):
    hermes = ApprovingHermes()
    bridge = make_bridge(tmp_path, hermes)
    hermes.play(bridge.session_id)
    started, cancelled = hermes.answered, []  # the run ends (stopped, timed out) once the question is up

    async def asker(request):
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.append(request["request_id"])
            raise

    converse(bridge, asker)
    assert cancelled == ["req-1"] and hermes.answers == []


# ── Core: Iris' own dialog in a local turn ──


class CuaAgent(camera.Agent):
    """The engine's run as the bridge sees it: each step asks through the turn's asker."""

    def __init__(self, steps):
        super().__init__()
        self.steps, self.choices, self.had_asker = list(steps), [], None

    async def _think(self, text, images=None, reasoning_effort=None, *, snapshot=None, turn_context="",
                     turn_note=""):
        await super()._think(text, images, reasoning_effort, snapshot=snapshot, turn_context=turn_context,
                             turn_note=turn_note)
        asker = APPROVAL_ASKER.get()
        self.had_asker = asker is not None
        for step in self.steps if asker else ():
            self.choices.append(await asyncio.create_task(asker(step)))  # the bridge asks from its own task
        return {"texto_hablado": "Listo.", "emocion": "neutral", "animacion_virtual": "idle"}


def step(action="click", mode="background", summary="click at (120, 340)", timeout_s=300.0):
    return {"run_id": RUN, "request_id": f"req-{action}", "generation": None, "action": action, "mode": mode,
            "summary": summary, "timeout_s": timeout_s}


@pytest.fixture
def cua(core, desk, monkeypatch):
    def agent(*steps):
        made = CuaAgent(steps)
        monkeypatch.setattr(core.server.app.state, "agent", made, raising=False)
        core.agent = made
        return made

    desk.cua = agent
    return desk


def run(core, origin, text="Abre el bloc de notas y escribe hola"):
    asyncio.run(core.server._handle_user_text_unlocked(origin, text))


def audit(core):
    return [row for row in core.store.snapshot()["audit"] if row.get("capability") == "computer.control"
            or "Control del equipo" in str(row.get("detail"))]


def test_iris_asks_in_her_window_with_the_persons_words(core, cua):
    agent = cua.cua(step("type", "foreground", "type 'hola'"))
    face = cua.surface(answer=True)
    run(core, face)
    [dialog] = face.dialogs()
    assert dialog["title"] == "Iris quiere usar tu ratón o tu teclado"
    assert "escribir un texto en tu equipo para responder a «Abre el bloc de notas y escribe hola»" in dialog["message"]
    assert dialog["confirm_label"] == "Permitir una vez" and dialog["tone"] == "danger"
    assert 20 <= dialog["timeout_s"] <= 110
    assert agent.choices == ["once"]
    [row] = audit(core)[:1]
    assert row["verdict"] == "allow" and "permitido una vez" in row["detail"]
    assert "hola" not in json.dumps(audit(core)), "the typed text never reaches the activity log"


def test_a_no_is_passed_on(core, cua):
    agent = cua.cua(step())
    face = cua.surface(answer=False)
    run(core, face)
    assert agent.choices == ["deny"] and audit(core)[0]["verdict"] == "deny"


def test_permitir_still_asks_each_step(core, cua):
    core.store.set_mode("computer.control", "allow")
    agent = cua.cua(step(), step("scroll"))
    face = cua.surface(answer=True)
    run(core, face)
    assert agent.choices == ["once", "once"] and len(face.dialogs()) == 2


def test_bloquear_answers_no_without_a_dialog(core, cua):
    core.store.set_mode("computer.control", "deny")
    agent = cua.cua(step())
    face = cua.surface(answer=True)
    run(core, face)
    assert agent.choices == ["deny"] and face.dialogs() == []
    assert "bloqueado en Permisos" in audit(core)[0]["detail"]


def test_without_a_window_to_ask_in_the_answer_is_no(core, cua):
    agent = cua.cua(step())
    face = cua.surface(answer=True, confirms=False)
    run(core, face)
    assert agent.choices == ["deny"] and face.dialogs() == []


def test_a_lan_device_turn_has_no_asker_so_the_engine_hears_no(core, cua):
    agent = cua.cua(step())
    phone = cua.surface(answer=True, host="192.168.1.30")
    run(core, phone)
    assert agent.had_asker is False and agent.choices == [] and phone.dialogs() == []


def test_blocking_while_the_dialog_is_open_answers_no(core, cua):
    agent = cua.cua(step())
    face = cua.surface(answer=None)
    original = face.send_json

    async def block_then_say_yes(message):
        await original(message)
        if message["type"] == "desktop_action_request":
            core.store.set_mode("computer.control", "deny")
            await core.server._reconcile_runtime_capability_policy("computer.control")
            await core.server._handle_face_message(face, {"type": "desktop_action_answer", "payload": {
                "request_id": message["payload"]["request_id"], "confirmed": True}})

    face.send_json = block_then_say_yes
    run(core, face)
    assert agent.choices == ["deny"] and face.closed()


def test_no_answer_in_time_is_no_and_the_dialog_closes(core, cua):
    agent = cua.cua(step(timeout_s=0))
    face = cua.surface(answer=None)
    loop_timeout = []

    def fast(request):
        loop_timeout.append(request)
        return 0.05

    from core import computer_use
    original = computer_use.approval_timeout
    computer_use.approval_timeout = fast
    try:
        run(core, face)
    finally:
        computer_use.approval_timeout = original
    assert agent.choices == ["deny"] and face.closed()
    assert "nadie respondió" in audit(core)[0]["detail"]


def test_while_a_windows_box_asks_to_install_something_the_ai_cannot_click(core, cua, monkeypatch):
    """Only the person answers that box, so a click or a key meanwhile is a no, without a dialog."""
    from types import SimpleNamespace

    monkeypatch.setattr(core.server, "_install_confirmation", SimpleNamespace(pending=True))
    agent = cua.cua(step("key"))
    face = cua.surface(answer=True)
    run(core, face)
    assert agent.choices == ["deny"] and face.dialogs() == []
    assert "esperando tu respuesta" in audit(core)[0]["detail"]
