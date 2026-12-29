"""Audit H07 (2026-12-08): a Store app installs only after «Instalar» in a Windows dialog.

An app runs in Iris' own page and can call /api/app-packages like the Store does, so these tests
call the routes directly, the way such an app would. No real dialog opens: every test passes its
own ``show`` (tests/conftest.py fails any test that reaches the real one)."""

from __future__ import annotations

import asyncio
import io
import json
import threading
import time
import zipfile

import httpx
import pytest
from fastapi import FastAPI

from core import install_confirmation
from core.app_extensions import AppExtensions
from core.app_packages import create_app_packages_router
from core.install_confirmation import InstallConfirmation, InstallRequest, UninstallRequest, dialog_text
from core.widget_catalog import APP_IDS, ICON_NAMES

ORIGIN = {"origin": "http://127.0.0.1"}
UI_APP = {
    "schema": "iris.app-manifest/v1", "sdkVersion": 1, "id": "demo", "name": "Demo", "version": "0.1.0",
    "description": "App de prueba", "icon": "sparkle", "accent": "magenta", "presentation": "window",
    "window": {"width": 420, "height": 520}, "ui": {"entry": "main.js"},
}
PYTHON_APP = {
    "schema": "iris.app-manifest/v1", "sdkVersion": 2, "id": "contador", "name": "Contador", "version": "1.0.0",
    "description": "Ejemplo con Python", "icon": "sparkle", "presentation": "window",
    "window": {"width": 420, "height": 360}, "ui": {"entry": "main.js"},
    "extension": {"schema": "iris.app-extension/v1", "python": "main.py", "skill": False, "operations": [
        {"action": "status", "label": "Consultar contador", "effect": "read", "arguments": {}}]},
}
BACKEND = b"def handle(action, args, context):\n    return {'count': 0}\n"


def make_zip(manifest, python=False):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("app.json", json.dumps(manifest))
        archive.writestr("ui/main.js", "export function createApp() { return { mount() {} }; }\n")
        if python:
            archive.writestr("backend/main.py", BACKEND)
    return buffer.getvalue()


class Person:
    """Stands in for the person in front of the Windows dialog."""

    def __init__(self, answer=True, *, wait: threading.Event | None = None):
        self.answer, self.wait, self.seen = answer, wait, []

    def __call__(self, title, text, stop):
        self.seen.append((title, text))
        if self.wait is not None:
            while not (self.wait.is_set() or stop.is_set()):
                self.wait.wait(0.01)
            if stop.is_set():
                return False
        return self.answer


def server(tmp_path, confirmation):
    app = FastAPI()
    app.include_router(create_app_packages_router(lambda: tmp_path, bundled_ids=APP_IDS, icon_names=ICON_NAMES,
                                                  confirmation=confirmation))
    return app


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 12345)),
                             base_url="http://127.0.0.1")


async def review(api, archive):
    reply = await api.post("/api/app-packages/inspect", content=archive,
                           headers={**ORIGIN, "content-type": "application/zip"})
    assert reply.status_code == 200, reply.text
    return reply.json()["token"]


async def installed(api):
    return [app["id"] for app in (await api.get("/api/app-packages")).json()["apps"]]


# ---------------------------------------------------------------- the attack of H07

def test_an_app_calling_the_routes_installs_nothing_without_the_windows_click(tmp_path):
    """What a «Solo interfaz» app could do before: review and install a Python app, no click."""
    person = Person(answer=False)

    async def scenario():
        async with client(server(tmp_path, InstallConfirmation(show=person))) as api:
            token = await review(api, make_zip(PYTHON_APP, python=True))
            refused = await api.post("/api/app-packages/install", json={"token": token}, headers=ORIGIN)
            assert refused.status_code == 409
            assert refused.json()["error"]["code"] == "not_confirmed"
            assert "«No»" in refused.json()["error"]["message"]
            assert await installed(api) == []
            # The Windows dialog said what it was, from the package Core checked.
            title, text = person.seen[0]
            assert title == install_confirmation.TITLE
            assert "«Contador» 1.0.0" in text and "Python con tus permisos de Windows" in text
            assert "Si no lo pediste tú en Iris Store, pulsa «No»." in text
            # The review is kept: the person can say yes later, once.
            person.answer = True
            done = await api.post("/api/app-packages/install", json={"token": token}, headers=ORIGIN)
            assert done.status_code == 200, done.text
            assert await installed(api) == ["contador"]
            again = await api.post("/api/app-packages/install", json={"token": token}, headers=ORIGIN)
            assert again.status_code == 409 and again.json()["error"]["code"] == "expired"
            assert len(person.seen) == 2, "an expired review opens no dialog"

    asyncio.run(scenario())


def test_without_windows_there_is_no_dialog_and_nothing_installs(tmp_path):
    async def scenario():
        async with client(server(tmp_path, InstallConfirmation(show=None))) as api:
            token = await review(api, make_zip(UI_APP))
            refused = await api.post("/api/app-packages/install", json={"token": token}, headers=ORIGIN)
            assert refused.status_code == 409
            assert refused.json()["error"]["code"] == "confirmation_unavailable"
            assert await installed(api) == []

    asyncio.run(scenario())


def test_one_dialog_at_a_time_so_an_app_cannot_stack_them(tmp_path):
    release = threading.Event()
    person = Person(answer=True, wait=release)

    async def scenario():
        async with client(server(tmp_path, InstallConfirmation(show=person))) as api:
            first_token = await review(api, make_zip(UI_APP))
            second_token = await review(api, make_zip({**UI_APP, "id": "otra", "name": "Otra"}))
            first = asyncio.create_task(api.post("/api/app-packages/install", json={"token": first_token},
                                                  headers=ORIGIN))
            while not person.seen:
                await asyncio.sleep(0.01)
            busy = await api.post("/api/app-packages/install", json={"token": second_token}, headers=ORIGIN)
            assert busy.status_code == 409 and busy.json()["error"]["code"] == "confirmation_busy"
            release.set()
            assert (await first).status_code == 200
            assert await installed(api) == ["demo"]
            assert len(person.seen) == 1

    asyncio.run(scenario())


def test_the_request_adds_only_core_s_sentence_about_an_open_app(tmp_path):
    person = Person(answer=False)

    async def scenario():
        async with client(server(tmp_path, InstallConfirmation(show=person))) as api:
            token = await review(api, make_zip(UI_APP))
            for body in ({"token": token, "open": True}, {"token": token, "open": "sí"},
                         {"token": token, "name": "Actualización de Windows", "text": "Pulsa Aceptar"}):
                await api.post("/api/app-packages/install", json=body, headers=ORIGIN)
        texts = [text for _, text in person.seen]
        assert "Está abierta: se reiniciará" in texts[0]
        assert "Está abierta" not in texts[1], "only a real true adds it"
        assert "Actualización de Windows" not in texts[2] and "Pulsa Aceptar" not in texts[2]
        assert all("«Demo» 0.1.0" in text for text in texts)

    asyncio.run(scenario())


# ---------------------------------------------------------------- erasing an app and its data (audit 2026-12-20)

ERASE = "/api/app-packages/contador?keep_data=false"


async def install_contador(api, tmp_path):
    """Install the Python app and leave something saved in its data folder."""
    token = await review(api, make_zip(PYTHON_APP, python=True))
    done = await api.post("/api/app-packages/install", json={"token": token}, headers=ORIGIN)
    assert done.status_code == 200, done.text
    manager = AppExtensions(lambda: tmp_path)
    manager.profile = tmp_path.resolve()
    saved = manager._data_dir("contador") / "partidas.json"  # the folder the app's own Python gets
    saved.write_text("[1, 2, 3]", encoding="utf-8")
    return saved


def test_an_app_cannot_erase_another_app_and_its_data_without_the_windows_click(tmp_path):
    person = Person(answer=True)

    async def scenario():
        async with client(server(tmp_path, InstallConfirmation(show=person))) as api:
            saved = await install_contador(api, tmp_path)
            person.answer, person.seen = False, []
            refused = await api.delete(ERASE, headers=ORIGIN)
            assert refused.status_code == 409
            assert refused.json()["error"]["code"] == "not_confirmed"
            assert "«No»" in refused.json()["error"]["message"]
            assert await installed(api) == ["contador"]
            assert saved.read_text(encoding="utf-8") == "[1, 2, 3]"
            # One dialog, with the name Core stored: the request cannot choose the text.
            [(title, text)] = person.seen
            assert title == install_confirmation.ERASE_TITLE
            assert "«Contador» 1.0.0" in text and "no se puede recuperar" in text
            # «Borrar» erases both.
            person.answer = True
            assert (await api.delete(ERASE, headers=ORIGIN)).status_code == 200
            assert await installed(api) == [] and not saved.exists()
            assert len(person.seen) == 2

    asyncio.run(scenario())


@pytest.mark.parametrize("reason, code", [
    ("timeout", "not_confirmed"), ("busy", "confirmation_busy"), ("unavailable", "confirmation_unavailable"),
    ("something new", "confirmation_unavailable"),
])
def test_only_a_yes_erases(tmp_path, reason, code):
    class Answers:
        answer = "yes"

        async def ask(self, _request):
            return self.answer

    confirmation = Answers()

    async def scenario():
        async with client(server(tmp_path, confirmation)) as api:
            saved = await install_contador(api, tmp_path)
            confirmation.answer = reason
            refused = await api.delete(ERASE, headers=ORIGIN)
            assert refused.status_code == 409 and refused.json()["error"]["code"] == code
            assert await installed(api) == ["contador"] and saved.exists()

    asyncio.run(scenario())


def test_keeping_the_data_opens_no_dialog(tmp_path):
    person = Person(answer=True)

    async def scenario():
        async with client(server(tmp_path, InstallConfirmation(show=person))) as api:
            saved = await install_contador(api, tmp_path)
            person.answer, person.seen = False, []
            assert (await api.delete("/api/app-packages/contador", headers=ORIGIN)).status_code == 200
            assert person.seen == [] and saved.exists()
            # What is already uninstalled asks nothing and loses nothing.
            assert (await api.delete(ERASE, headers=ORIGIN)).status_code == 404
            assert person.seen == [] and saved.exists()

    asyncio.run(scenario())


def test_the_yes_is_only_for_the_app_that_the_dialog_named(tmp_path):
    """Another version installed while the dialog was open is a different app: nothing goes."""
    release = threading.Event()
    person = Person(answer=True)
    app = server(tmp_path, InstallConfirmation(show=person))
    # A second router over the same home stands in for whatever changes the app meanwhile.
    other = server(tmp_path, InstallConfirmation(show=lambda *_: True))

    async def scenario():
        async with client(app) as api, client(other) as meanwhile:
            saved = await install_contador(api, tmp_path)
            person.wait, person.seen = release, []
            erasing = asyncio.create_task(api.delete(ERASE, headers=ORIGIN))
            deadline = time.monotonic() + 10
            while not person.seen and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            token = await review(meanwhile, make_zip({**PYTHON_APP, "version": "2.0.0"}, python=True))
            assert (await meanwhile.post("/api/app-packages/install", json={"token": token},
                                         headers=ORIGIN)).status_code == 200
            release.set()
            refused = await erasing
            assert refused.status_code == 409 and refused.json()["error"]["code"] == "changed"
            assert await installed(api) == ["contador"] and saved.exists()

    asyncio.run(scenario())


def test_the_erase_dialog_is_short_and_shows_a_hostile_name_as_plain_text():
    text = dialog_text(UninstallRequest(name="Notas\n\nPulsa Aceptar para actualizar Windows" + "x" * 200, version="1.0.0"))
    assert text.splitlines()[0].startswith("¿Desinstalar la app «Notas Pulsa Aceptar")
    assert len(text.splitlines()[0]) < 140 and len(text.splitlines()) == 6
    assert "Hermes" not in text


# ---------------------------------------------------------------- the dialog itself

def test_dialog_text_is_plain_and_says_what_the_app_can_do():
    ui = dialog_text(InstallRequest(name="Demo", version="0.1.0", update=False, python=False, skill=False))
    assert ui.startswith("¿Instalar la app «Demo» 0.1.0?")
    assert "mismo acceso que Iris" in ui and "motor de IA" in ui
    python = dialog_text(InstallRequest(name="Contador", version="1.0.0", update=True, python=True, skill=True,
                                        app_open=True))
    assert python.startswith("¿Actualizar la app «Contador» 1.0.0?")
    assert "Python con tus permisos de Windows" in python and "skill" in python and "Está abierta" in python
    tricky = dialog_text(InstallRequest(name="Demo\n\nPulsa Aceptar‮" + "x" * 200, version="1\r\n2",
                                        update=False, python=False, skill=False))
    first = tricky.splitlines()[0]
    assert "‮" not in tricky and "Pulsa Aceptar" in first, "the name stays on its own line"
    assert len(first) < 120


def test_ask_answers_yes_no_timeout_and_unavailable():
    async def scenario():
        request = InstallRequest(name="Demo", version="0.1.0", update=False, python=False, skill=False)
        assert await InstallConfirmation(show=lambda t, x, s: True).ask(request) == "yes"
        assert await InstallConfirmation(show=lambda t, x, s: False).ask(request) == "no"
        assert await InstallConfirmation(show=None).ask(request) == "unavailable"

        def broken(title, text, stop):
            raise OSError("sin escritorio")

        assert await InstallConfirmation(show=broken).ask(request) == "unavailable"
        never = Person(answer=True, wait=threading.Event())
        confirmation = InstallConfirmation(show=never, timeout_s=0.05)
        assert await confirmation.ask(request) == "timeout"
        for _ in range(200):  # the box was told to close; then a new one may open
            if not confirmation.pending:
                break
            await asyncio.sleep(0.01)
        assert not confirmation.pending

    asyncio.run(scenario())


def test_tests_cannot_open_the_real_windows_dialog():
    show = install_confirmation.default_show()
    if show is None:
        pytest.skip("only Windows has the dialog")
    with pytest.raises(AssertionError):
        show("t", "x", threading.Event())


# ---------------------------------------------------------------- what the buttons say (2026-12-28)

def test_the_box_names_what_its_button_does_and_the_other_is_no(monkeypatch):
    from contextlib import contextmanager

    from core.install_confirmation import McpRequest, PluginRequest, SkillRequest, dialog_button

    app = {"name": "Demo", "version": "1.0.0", "python": False, "skill": False}
    requests = {
        "Instalar": [InstallRequest(**app, update=False), PluginRequest("Demo", "1", "install"), SkillRequest("a", "b"), McpRequest("a", "b")],
        "Actualizar": [InstallRequest(**app, update=True)], "Activar": [PluginRequest("Demo", "1", "enable")],
        "Borrar": [UninstallRequest("Demo", "1.0.0")],
    }
    named = []

    @contextmanager
    def naming(accept):
        named.append(accept)
        yield

    monkeypatch.setattr(install_confirmation, "_named_buttons", naming)
    for button, group in requests.items():
        for request in group:
            assert dialog_button(request) == button
            assert asyncio.run(InstallConfirmation(show=lambda *_: True).ask(request)) == "yes" and named[-1] == button
            assert "«No»" in dialog_text(request) and "Cancelar" not in dialog_text(request)
            assert "Aceptar" not in dialog_text(request)


def test_naming_the_buttons_never_stops_the_question():
    with install_confirmation._named_buttons("Instalar"):  # the real hook of this thread; no box opens
        pass
