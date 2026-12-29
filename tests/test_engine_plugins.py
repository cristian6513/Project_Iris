"""Plugins of the engine's reviewed catalog in Iris Store and Permisos (owner decisions D2/D3, 2026-12-09).

Nothing here installs a real plugin or opens a real Windows dialog: the worker is a fake runner and
the person in front of the dialog is ``Person``. Homes and catalogs are temporary folders.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from core import engine_plugins
from core.engine_plugins import (
    ENGINE_PLUGINS_ALL,
    ERRORS,
    EnginePlugins,
    blocked_plugins,
    catalog_cards,
    create_engine_plugins_router,
    error_text,
    read_record,
    unavailable_reason,
    update_record,
    without_engine_name,
)
from core.hermes_plugin_catalog import (
    INDEX_NAME,
    build_index,
    parse_entry,
    read_index,
    read_reviewed_catalog,
    write_index,
)
from core.install_confirmation import ENABLE_TITLE, TITLE, InstallConfirmation, PluginRequest

SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER_SHA = "89abcdef0123456789abcdef0123456789abcdef"
REVISION = "fedcba9876543210fedcba9876543210fedcba98"
ORIGIN = {"origin": "http://127.0.0.1"}
GIT_WORD = re.compile(r"\bGit\b")  # «GitHub» is fine: no text asks to install Git any more


def _entry(name: str, **extra) -> dict:
    base = {
        "name": name, "repo": f"https://github.com/example/{name}", "sha": SHA,
        "description": f"Adds {name} tools.", "maintainer": "Example", "tier": "official", "category": "tools",
        "version": "1.2.0",
        "capabilities": {"provides_tools": [f"{name}_search"], "provides_hooks": [], "provides_middleware": [],
                         "requires_env": []},
    }
    capabilities = extra.pop("capabilities", None)
    base.update(extra)
    if capabilities:
        base["capabilities"] = {**base["capabilities"], **capabilities}
    return base


def _repo(tmp_path: Path, entries: list[dict], *, revision: str = "") -> Path:
    repo = tmp_path / "engine"
    folder = repo / "plugin-catalog"
    folder.mkdir(parents=True)
    for row in entries:
        (folder / f"{row['name']}.yaml").write_text(json.dumps(row), encoding="utf-8")  # JSON is YAML
    if revision:
        (repo / "runtime-pin.json").write_text(json.dumps({"revision": revision}), encoding="utf-8")
    return repo


def _entry_of(row: dict):
    entry, reason = parse_entry(row, row["name"])
    assert entry is not None, reason
    return entry


# ── Build-time index ──


def test_the_index_keeps_only_reviewed_entries_and_reads_back_the_same(tmp_path):
    repo = _repo(tmp_path, [_entry("alpha"), _entry("beta", tier="verified"), _entry("gamma", tier="community")],
                 revision=REVISION)
    document = build_index(repo)
    assert document["revision"] == REVISION and document["catalog_files"] == 3
    assert [row["name"] for row in document["entries"]] == ["alpha", "beta"]
    path = write_index(repo)
    assert path == repo / INDEX_NAME
    read = read_index(repo)
    assert read is not None and [entry.name for entry in read.entries] == ["alpha", "beta"]
    assert read_reviewed_catalog(repo) is read  # the Store reads the index when it fits the engine
    assert read.entries == [entry for entry in read_reviewed_catalog(repo).entries]


def test_an_index_for_another_engine_commit_is_stale_and_the_files_are_read(tmp_path):
    repo = _repo(tmp_path, [_entry("alpha"), _entry("gamma", tier="community")], revision=REVISION)
    write_index(repo)
    (repo / "runtime-pin.json").write_text(json.dumps({"revision": OTHER_SHA}), encoding="utf-8")
    assert read_index(repo) is None
    fallback = read_reviewed_catalog(repo)
    assert [entry.name for entry in fallback.entries] == ["alpha"]  # community stays out


def test_an_edited_index_never_widens_what_the_catalog_allows(tmp_path):
    repo = _repo(tmp_path, [_entry("alpha")], revision=REVISION)
    path = write_index(repo)
    document = json.loads(path.read_text("utf-8"))
    document["entries"].append({**_entry("sneaky"), "tier": "community"})
    document["entries"].append({**_entry("broken"), "sha": "abc"})
    path.write_text(json.dumps(document), encoding="utf-8")
    read = read_index(repo)
    assert read is not None and [entry.name for entry in read.entries] == ["alpha"]
    assert {row["file"] for row in read.skipped} == {"sneaky", "broken"}


def test_without_a_catalog_there_is_no_index(tmp_path):
    with pytest.raises(FileNotFoundError):
        build_index(tmp_path)
    assert read_index(tmp_path) is None
    assert read_reviewed_catalog(tmp_path).entries == []


def test_the_runtime_build_writes_the_index_only_when_the_engine_has_a_catalog(tmp_path):
    from scripts.prepare_private_runtime import write_plugin_index

    assert write_plugin_index(tmp_path) is None
    repo = _repo(tmp_path, [_entry("alpha")])
    assert write_plugin_index(repo) == repo / INDEX_NAME


# ── Texts and cards ──


@pytest.mark.parametrize(("text", "expected"), [
    ("Hermes plugin for search.", "The AI engine plugin for search."),
    ("Lets Hermes Agent read files.", "Lets the AI engine read files."),
    ("Gives the Hermes agent a voice. Hermes's memory too.", "Gives the AI engine agent a voice. The AI engine's memory too."),
    ("An Hermes add-on and a Hermes tool.", "An AI engine add-on and an AI engine tool."),
    ("Only for Hermes Desktop.", "Only for the AI engine's desktop app."),
    ("Run `hermes tools` to configure.", "Run a terminal command to configure."),
    ("`hermes import-agent`: imports a setup.", "A terminal command: imports a setup."),
    ("A fix is proposed (NousResearch/hermes-agent#138994).", "A fix is proposed (#138994)."),
    ("Tagged with a hermes-plugin source; in hermes model too.", "Tagged with a plugin source; in the AI engine model too."),
    ("Supports Hermes-managed OAuth.", "Supports AI engine-managed OAuth."),
    ("Runs a subagent as one of your Hermes profiles.", "Runs a subagent as one of your AI engine profiles."),
    ("Problems in your Hermes sessions; your Hermes gateway too.",
     "Problems in your AI engine sessions; your AI engine gateway too."),
    ("Keeps this hermes home and another Hermes Desktop.", "Keeps this AI engine home and another AI engine's desktop app."),
    ("A Hermes-managed sign-in for each Hermes profile.", "An AI engine-managed sign-in for each AI engine profile."),
])
def test_catalog_text_never_shows_the_engine_name(text, expected):
    assert without_engine_name(text) == expected


@pytest.mark.parametrize(("title", "name", "expected"), [
    ("Hermes Mobile", "hermes-mobile-app-connector", "Mobile"),
    ("hermes-memory-wiki", "hermes-memory-wiki", "memory-wiki"),
    ("", "hermes-security", "security"),
    ("ElevenLabs Music", "elevenlabs-music", "ElevenLabs Music"),
])
def test_card_titles_drop_the_engine_name(title, name, expected):
    from core.engine_plugins import title_without_engine

    assert title_without_engine(title, name) == expected


@pytest.mark.parametrize(("row", "code"), [
    (_entry("anthropic"), "bundled"),
    (_entry("future", requires_hermes=">=9.0.0"), "incompatible"),
    (_entry("chat", category="platform"), "platform"),
    (_entry("llm", category="models"), "models"),
    (_entry("tray", category="desktop"), "desktop"),
    (_entry("login", description="Sign in with `hermes auth add login-co` first."), "terminal_auth"),
    (_entry("oauth", description="Uses OAuth to reach your account."), "terminal_auth"),
    (_entry("keyed", description="Uses OAuth tokens you paste.", capabilities={"requires_env": ["KEYED_ENDPOINT"]}), ""),
    (_entry("plain"), ""),
])
def test_why_a_reviewed_entry_is_shown_but_not_offered(tmp_path, row, code):
    repo = tmp_path / "engine"
    (repo / "plugins" / "model-providers" / "anthropic").mkdir(parents=True)
    found, reason = unavailable_reason(_entry_of(row), repo=repo, engine_version="1.0.0")
    assert found == code
    assert bool(reason) == bool(code)
    if code:
        assert "Hermes" not in reason


def test_cards_say_what_a_plugin_brings_and_what_is_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_plugins, "git_available", lambda: True)
    monkeypatch.delenv("DEMO_REGION", raising=False)
    monkeypatch.delenv("DEMO_ENDPOINT", raising=False)
    repo = _repo(tmp_path, [
        _entry("demo", title="Hermes Demo", capabilities={"provides_hooks": ["pre_tool_call"],
                                                         "provides_middleware": ["redact"],
                                                         "requires_env": ["DEMO_REGION", "DEMO_ENDPOINT"]}),
        _entry("linux-only", platforms=["linux"]),
        _entry("other"),
    ])
    home = tmp_path / "home"
    (home / "plugins" / "demo").mkdir(parents=True)
    (home / ".env").write_text("DEMO_REGION=x\nDEMO_ENDPOINT=\n", encoding="utf-8")
    (home / "config.yaml").write_text("plugins:\n  enabled: [demo]\n", encoding="utf-8")
    update_record(home, lambda rows: rows.update(demo={"sha": SHA, "folder": "demo", "key": "demo", "allowed": False,
                                                       "version": "1.2.0"}))
    data = catalog_cards(repo, home, "1.0.0")
    assert data["source"] == "files" and data["git"] is True and data["engine_version"] == "1.0.0"
    names = [card["name"] for card in data["plugins"]]
    assert names == ["demo", "other"]  # installed first; not for Windows is not shown
    demo = data["plugins"][0]
    assert demo["title"] == "Demo"
    assert demo["installed"] and not demo["allowed"] and demo["outside"]  # enabled in the config by hand
    assert demo["provides"] == {"tools": ["demo_search"], "hooks": ["pre_tool_call"], "middleware": ["redact"],
                                "env": ["DEMO_REGION", "DEMO_ENDPOINT"], "mcp": False}
    assert demo["env_missing"] == ["DEMO_ENDPOINT"]  # names only: an empty value counts as missing
    assert demo["short_sha"] == SHA[:8] and demo["tier_label"] == "Oficial"
    assert "x" not in json.dumps(demo["env_missing"])
    other = data["plugins"][1]
    assert other["available"] and not other["installed"]
    assert "needs_git" not in other


def test_a_known_plugin_says_what_it_is_for_in_spanish_and_keeps_the_original(tmp_path):
    repo = _repo(tmp_path, [_entry("spotify", description="Spotify for Hermes."), _entry("brand-new")])
    cards = {card["name"]: card for card in catalog_cards(repo, tmp_path / "home", "1.0.0")["plugins"]}
    assert cards["spotify"]["summary"].startswith("Maneja Spotify")
    assert cards["spotify"]["description"] == "Spotify for the AI engine."
    assert cards["brand-new"]["summary"] == ""  # nobody wrote it yet: the card shows the original


def test_the_spanish_summaries_are_short_and_never_name_the_engine():
    from core.engine_plugin_summaries import SUMMARIES

    for name, text in SUMMARIES.items():
        assert 20 < len(text) <= 260 and text.endswith("."), name
        assert "hermes" not in text.lower() and "the AI engine" not in text, name


def test_a_record_without_its_folder_is_not_installed_and_no_git_is_needed(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_plugins, "git_available", lambda: False)
    repo = _repo(tmp_path, [_entry("demo"), _entry("elsewhere", repo="https://gitlab.example/team/elsewhere")])
    home = tmp_path / "home"
    update_record(home, lambda rows: rows.update(demo={"sha": SHA, "folder": "demo", "allowed": True}))
    data = catalog_cards(repo, home, "1.0.0")
    card, elsewhere = data["plugins"]
    assert card["name"] == "demo" and not card["installed"] and not card["allowed"]
    assert card["available"] and data["git"] is False  # GitHub's archive of the pin: no Git on this PC is fine
    assert not elsewhere["available"] and elsewhere["reason_code"] == "source"  # only Git could fetch it
    assert not GIT_WORD.search(elsewhere["reason"]) and "Hermes" not in elsewhere["reason"]
    monkeypatch.setattr(engine_plugins, "git_available", lambda: True)
    assert all(card["available"] for card in catalog_cards(repo, home, "1.0.0")["plugins"])


# ── Record ──


def test_the_record_ignores_what_it_cannot_trust(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "iris-engine-plugins.json").write_text(json.dumps({"schema": "iris.engine-plugins/v1", "plugins": {
        "Bad Name": {"allowed": True},
        "ok": {"sha": "short", "allowed": "yes", "toolsets": ["good", "", "bad name", 3]},
    }}), encoding="utf-8")
    rows = read_record(home)
    assert list(rows) == ["ok"]
    assert rows["ok"]["sha"] == "" and rows["ok"]["allowed"] is False and rows["ok"]["toolsets"] == ["good"]
    assert blocked_plugins(home) == ["ok"]
    (home / "iris-engine-plugins.json").write_text("{ broken", encoding="utf-8")
    assert read_record(home) == {} and blocked_plugins(home) == []


# ── Jobs (a fake worker) ──


class Runner:
    def __init__(self, answers=None):
        self.calls, self.answers, self.sources = [], answers or {}, []

    def __call__(self, op, name, sha, on_phase, source=None):
        self.calls.append((op, name, sha))
        self.sources.append(source)
        if source is not None:
            assert (source / "tree").is_dir(), "the engine gets the extracted folder while it installs"
        on_phase("checking")
        answer = self.answers.get(op, {"ok": True, "key": name, "folder": name, "version": "1.2.0",
                                       "toolsets": [f"{name}_tools"], "mcp_servers": []})
        return answer


def _wait(service: EnginePlugins, job: dict) -> dict:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        current = service.job(job["id"])
        if current and current["state"] != "running":
            return current
        time.sleep(0.01)
    raise AssertionError("the job did not finish")


class Sources:
    """Stands in for core.engine_plugin_source.PluginSources: no network, a staging folder per install."""

    def __init__(self, tmp_path: Path, error: Exception | None = None):
        self.root, self.error, self.calls, self.staged, self.seen_jobs = tmp_path / "staging", error, [], [], []
        self.service: EnginePlugins | None = None

    def prepare(self, repo, sha, subdir, *, progress=None, on_cached=None, on_verify=None):
        self.calls.append((repo, sha, subdir))
        if progress is not None:
            progress(512 * 1024, 2 * 1024 * 1024)
            if self.service is not None:
                self.seen_jobs.append(self.service.current_job())
        if self.error is not None:
            raise self.error
        if on_verify is not None:
            on_verify()
        staging = self.root / f"s{len(self.calls)}"
        (staging / "tree").mkdir(parents=True)
        (staging / "source.json").write_text("{}", encoding="utf-8")
        self.staged.append(staging)
        return staging


def _service(tmp_path, runner, *, person=None, changes=None, sources=None, git=None):
    repo = _repo(tmp_path, [_entry("demo", subdir="plugins/demo",
                                   capabilities={"provides_hooks": ["pre_tool_call"], "requires_env": ["DEMO_REGION"]}),
                            _entry("chat", category="platform")])
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    confirmation = InstallConfirmation(show=person or Person(True))
    on_change = (lambda: changes.append(1)) if changes is not None else None
    sources = sources or Sources(tmp_path)
    service = EnginePlugins(lambda: home, lambda: repo, lambda: "1.0.0", runner=runner, confirmation=confirmation,
                            on_change=on_change, sources=sources, git=git or (lambda: False))
    sources.service = service
    return service


def _install_folder(service: EnginePlugins, name: str = "demo") -> None:
    (service.home() / "plugins" / name).mkdir(parents=True, exist_ok=True)


def test_install_enable_disable_remove_keep_the_record_true(tmp_path):
    runner, changes = Runner(), []
    service = _service(tmp_path, runner, changes=changes)
    done = _wait(service, service.start("install", "demo", SHA))
    assert done["state"] == "done" and "Permisos" in done["message"]
    row = read_record(service.home())["demo"]
    assert row["allowed"] is False and row["sha"] == SHA and row["toolsets"] == ["demo_tools"]
    assert row["hooks"] == ["pre_tool_call"]
    assert blocked_plugins(service.home()) == ["demo"]
    _install_folder(service)

    assert _wait(service, service.start("enable", "demo"))["state"] == "done"
    assert read_record(service.home())["demo"]["allowed"] is True
    assert blocked_plugins(service.home()) == []

    assert _wait(service, service.start("disable", "demo"))["state"] == "done"
    assert read_record(service.home())["demo"]["allowed"] is False

    assert _wait(service, service.start("remove", "demo"))["state"] == "done"
    assert read_record(service.home()) == {}
    assert [call[0] for call in runner.calls] == ["install", "enable", "disable", "remove"]
    assert runner.calls[0][2] == SHA
    assert runner.sources[0] is not None and runner.sources[1:] == [None, None, None]
    assert service.sources.calls == [("https://github.com/example/demo", SHA, "plugins/demo")]
    assert not service.sources.staged[0].exists(), "the staging folder is removed once the engine has it"
    assert len(changes) == 4  # Permisos and the blocks are refreshed after each one


def test_the_download_shows_its_progress_in_the_job(tmp_path):
    service = _service(tmp_path, Runner())
    done = _wait(service, service.start("install", "demo", SHA))
    assert done["state"] == "done" and done["progress"] is None
    seen = service.sources.seen_jobs[0]
    assert seen["phase"] == "fetching" and seen["progress"] == {"done": 512 * 1024, "total": 2 * 1024 * 1024}
    assert seen["phase_text"] == "Descargando el código desde GitHub… 512 KB de 2,0 MB"
    # The Store's bar (as in «Actualizaciones del sistema»): the step as its title, the sizes under it.
    assert seen["phase_title"] == "Descargando el código desde GitHub…"
    assert seen["detail"] == "512 KB de 2,0 MB"


def test_without_a_size_the_bar_says_how_much_arrived_and_other_steps_clear_it(tmp_path):
    service = _service(tmp_path, Runner())
    job = service.start("install", "demo", SHA)
    assert job["phase_title"] == "Preparando…" and job["detail"] == ""
    _wait(service, job)
    service._progress(job["id"], 0, 0)
    assert service.job(job["id"])["detail"] == "", "nothing arrived yet: no «0 KB»"
    service._progress(job["id"], 3 * 1024 * 1024 + 300 * 1024, 0)
    current = service.job(job["id"])
    assert current["phase_title"] == "Descargando el código desde GitHub…"
    assert current["detail"] == "3,3 MB descargados"
    service._phase(job["id"], "verifying")
    current = service.job(job["id"])
    assert current["phase_title"] == current["phase_text"] and current["detail"] == "" and current["progress"] is None


def test_without_git_a_failed_download_is_explained_and_nothing_is_installed(tmp_path):
    from core.engine_plugin_source import SourceError

    runner = Runner()
    service = _service(tmp_path, runner, sources=Sources(tmp_path, SourceError("download_failed", fallback=True)))
    done = _wait(service, service.start("install", "demo", SHA))
    assert done["state"] == "failed" and done["message"] == ERRORS["download_failed"]
    assert runner.calls == [] and read_record(service.home()) == {}
    assert not GIT_WORD.search(done["message"])


def test_with_git_the_engine_clones_when_the_archive_could_not_be_used(tmp_path):
    from core.engine_plugin_source import SourceError

    runner = Runner()
    service = _service(tmp_path, runner, sources=Sources(tmp_path, SourceError("too_big", fallback=True)),
                       git=lambda: True)
    done = _wait(service, service.start("install", "demo", SHA))
    assert done["state"] == "done"
    assert runner.calls == [("install", "demo", SHA)] and runner.sources == [None]  # the engine's own Git path


@pytest.mark.parametrize("code", ["unsafe_archive", "plugin_too_big", "archive_invalid", "missing_subdir"])
def test_a_refused_archive_never_falls_back_to_git(tmp_path, code):
    from core.engine_plugin_source import SourceError

    runner = Runner()
    service = _service(tmp_path, runner, sources=Sources(tmp_path, SourceError(code)), git=lambda: True)
    done = _wait(service, service.start("install", "demo", SHA))
    assert done["state"] == "failed" and done["message"] == ERRORS[code]
    assert runner.calls == []


def test_a_pin_that_moved_before_the_job_downloads_nothing(tmp_path):
    runner = Runner()
    service = _service(tmp_path, runner)
    done = _wait(service, service.start("install", "demo", OTHER_SHA))
    assert done["state"] == "failed" and done["message"] == ERRORS["pin_changed"]
    assert service.sources.calls == [] and runner.calls == []


def test_a_failed_disable_still_leaves_the_plugin_blocked(tmp_path):
    service = _service(tmp_path, Runner({"disable": {"ok": False, "code": "managed"}}))
    update_record(service.home(), lambda rows: rows.update(demo={"sha": SHA, "folder": "demo", "allowed": True}))
    done = _wait(service, service.start("disable", "demo"))
    assert done["state"] == "failed" and done["message"] == ERRORS["managed"]
    assert read_record(service.home())["demo"]["allowed"] is False


def test_failures_are_spanish_and_name_no_engine(tmp_path):
    assert error_text({"code": "needs_packages", "count": 3}).startswith("Este plugin necesita 3 paquete(s)")
    assert error_text({"code": "nonsense"}) == ERRORS["unknown"]
    assert all("Hermes" not in text for text in ERRORS.values())
    service = _service(tmp_path, Runner({"install": {"ok": False, "code": "scan_blocked"}}))
    done = _wait(service, service.start("install", "demo", SHA))
    assert done["state"] == "failed" and "revisión de seguridad" in done["message"]
    assert read_record(service.home()) == {}


def test_one_job_at_a_time(tmp_path):
    import threading

    release = threading.Event()

    def slow(op, name, sha, on_phase, source=None):
        release.wait(5)
        return {"ok": True}

    service = _service(tmp_path, slow)
    first = service.start("install", "demo", SHA)
    assert service.busy() and service.start("remove", "demo") is None
    assert service.current_job()["id"] == first["id"]
    release.set()
    _wait(service, first)
    assert not service.busy()


# ── Routes (Windows dialog faked) ──


class Person:
    """Stands in for the person in front of the Windows dialog."""

    def __init__(self, answer=True):
        self.answer, self.seen = answer, []

    def __call__(self, title, text, stop):
        self.seen.append((title, text))
        return self.answer


def _client(service: EnginePlugins, client_host: str = "127.0.0.1"):
    app = FastAPI()
    app.include_router(create_engine_plugins_router(service))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(client_host, 12345)),
                             base_url="http://127.0.0.1")


async def _job(api, reply) -> dict:
    assert reply.status_code == 200, reply.text
    job = reply.json()["job"]
    for _ in range(500):
        current = (await api.get(f"/api/engine-plugins/jobs/{job['id']}")).json()["job"]
        if current["state"] != "running":
            return current
        await asyncio.sleep(0.01)
    raise AssertionError("the job did not finish")


def test_nothing_downloads_without_aceptar_in_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_plugins, "git_available", lambda: True)
    person, runner = Person(False), Runner()
    service = _service(tmp_path, runner, person=person)

    async def scenario():
        async with _client(service) as api:
            listing = (await api.get("/api/engine-plugins")).json()
            assert [card["name"] for card in listing["plugins"]] == ["demo", "chat"] and listing["job"] is None
            refused = await api.post("/api/engine-plugins/install", json={"name": "demo", "sha": SHA}, headers=ORIGIN)
            assert refused.status_code == 409 and refused.json()["error"]["code"] == "not_confirmed"
            assert "«No»" in refused.json()["error"]["message"]
            assert runner.calls == []
            title, text = person.seen[0]
            assert title == TITLE and "desactivado" in text and "Permisos" in text and "Hermes" not in text
            person.answer = True
            done = await _job(api, await api.post("/api/engine-plugins/install", json={"name": "demo", "sha": SHA},
                                                  headers=ORIGIN))
            assert done["state"] == "done"
            assert runner.calls == [("install", "demo", SHA)]

    asyncio.run(scenario())


def test_the_install_route_refuses_before_any_dialog(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_plugins, "git_available", lambda: True)
    person, runner = Person(True), Runner()
    service = _service(tmp_path, runner, person=person)

    async def scenario():
        async with _client(service) as api:
            async def post(body, headers=ORIGIN):
                return await api.post("/api/engine-plugins/install", json=body, headers=headers)

            assert (await post({"name": "demo", "sha": OTHER_SHA})).json()["error"]["code"] == "pin_changed"
            assert (await post({"name": "chat", "sha": SHA})).json()["error"]["code"] == "platform"
            assert (await post({"name": "nope", "sha": SHA})).status_code == 404
            assert (await post({"name": "demo", "sha": "short"})).json()["error"]["code"] == "invalid_request"
            assert (await post({"name": "demo", "sha": SHA}, headers={"origin": "https://example.test"})).status_code == 403
            assert (await post({"name": "demo", "sha": SHA}, headers={})).status_code == 403
        async with _client(service, client_host="192.168.1.20") as remote:
            assert (await remote.get("/api/engine-plugins")).status_code == 403
        assert person.seen == [] and runner.calls == []

    asyncio.run(scenario())


def test_enabling_asks_in_windows_and_names_hooks_disabling_does_not(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_plugins, "git_available", lambda: True)
    person, runner = Person(True), Runner()
    service = _service(tmp_path, runner, person=person)
    update_record(service.home(), lambda rows: rows.update(demo={
        "sha": SHA, "folder": "demo", "key": "demo", "allowed": False, "title": "Demo", "version": "1.2.0",
        "toolsets": ["demo_tools"], "hooks": ["pre_tool_call"]}))
    _install_folder(service)

    async def scenario():
        async with _client(service) as api:
            done = await _job(api, await api.post("/api/engine-plugins/demo/enable", headers=ORIGIN))
            assert done["state"] == "done"
            title, text = person.seen[-1]
            assert title == ENABLE_TITLE
            assert "funciones automáticas" in text and "no se puede limitar" in text
            again = await api.post("/api/engine-plugins/demo/enable", headers=ORIGIN)
            assert again.json() == {"job": None, "message": "Ya está activado."}
            seen = len(person.seen)
            done = await _job(api, await api.post("/api/engine-plugins/demo/disable", headers=ORIGIN))
            assert done["state"] == "done" and len(person.seen) == seen
            missing = await api.post("/api/engine-plugins/other/disable", headers=ORIGIN)
            assert missing.status_code == 404

    asyncio.run(scenario())


def test_plugin_variables_go_to_the_engine_env_and_are_never_returned(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_plugins, "git_available", lambda: True)
    monkeypatch.delenv("DEMO_REGION", raising=False)
    service = _service(tmp_path, Runner())
    monkeypatch.setenv("HERMES_HOME", str(service.home()))  # the wizard's writer uses the same home
    update_record(service.home(), lambda rows: rows.update(demo={"sha": SHA, "folder": "demo", "allowed": False}))
    _install_folder(service)

    async def scenario():
        async with _client(service) as api:
            refused = await api.post("/api/engine-plugins/demo/env", json={"values": {"PATH": "x"}}, headers=ORIGIN)
            assert refused.status_code == 422 and refused.json()["error"]["message"] == "Ese plugin no usa esa variable."
            spaced = await api.post("/api/engine-plugins/demo/env", json={"values": {"DEMO_REGION": "dos palabras"}},
                                    headers=ORIGIN)
            assert spaced.json()["error"]["code"] == "invalid_value"
            saved = await api.post("/api/engine-plugins/demo/env", json={"values": {"DEMO_REGION": "eu-west"}},
                                   headers=ORIGIN)
            assert saved.status_code == 200
            assert saved.json() == {"saved": ["DEMO_REGION"], "env_missing": []}
            assert "eu-west" not in saved.text
            listing = await api.get("/api/engine-plugins")
            assert "eu-west" not in listing.text

    asyncio.run(scenario())
    assert "DEMO_REGION=eu-west" in (service.home() / ".env").read_text("utf-8")


# ── The env writer ──


def test_the_env_writer_refuses_names_that_steer_the_engine(tmp_path, monkeypatch):
    from wizard.hermes_config import PluginEnvError, write_plugin_env_values

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for name in ("HERMES_HOME", "HERMES_DISABLE_LAZY_INSTALLS", "IRIS_PORT", "PYTHONPATH", "HTTPS_PROXY"):
        with pytest.raises(PluginEnvError):
            write_plugin_env_values({name: "x"}, {name})
    with pytest.raises(PluginEnvError):
        write_plugin_env_values({"DEMO_REGION": "x"}, {"OTHER"})
    with pytest.raises(PluginEnvError):
        write_plugin_env_values({"DEMO_REGION": "a\nb"}, {"DEMO_REGION"})
    assert write_plugin_env_values({"DEMO_REGION": "  "}, {"DEMO_REGION"}) == []
    assert not (tmp_path / ".env").exists()
    (tmp_path / ".env").write_text("# mine\nOTHER_SETTING=kept\n", encoding="utf-8")
    assert write_plugin_env_values({"DEMO_REGION": "eu"}, {"DEMO_REGION"}) == ["DEMO_REGION"]
    text = (tmp_path / ".env").read_text("utf-8")
    assert "# mine" in text and "OTHER_SETTING=kept" in text and "DEMO_REGION=eu" in text


# ── Permisos' blocks ──


def test_permisos_blocks_name_engine_plugins_while_one_is_not_allowed(tmp_path, monkeypatch):
    from core import capability_permissions, hermes_api_tools

    monkeypatch.setattr(capability_permissions, "engine_blocks", lambda: ("terminal",))
    home = tmp_path / "home"
    assert hermes_api_tools._permission_blocks(home) == ("terminal",)
    update_record(home, lambda rows: rows.update(demo={"sha": SHA, "folder": "demo", "allowed": False}))
    assert hermes_api_tools._permission_blocks(home) == ("terminal", ENGINE_PLUGINS_ALL)
    update_record(home, lambda rows: rows["demo"].update(allowed=True))
    assert hermes_api_tools._permission_blocks(home) == ("terminal",)
    assert hermes_api_tools._permission_blocks() == ("terminal",)


def test_the_dialogs_say_full_access_and_what_permisos_cannot_limit():
    from core.install_confirmation import dialog_text, dialog_title

    request = PluginRequest(title="Demo", version="1.2.0", action="install", tier="official", tools=2, hooks=1,
                            origin="https://github.com/x/demo")
    text = dialog_text(request)
    assert dialog_title(request) == TITLE
    assert "plugin oficial del motor de IA «Demo» 1.2.0" in text
    assert "versión exacta que revisó el catálogo" in text and "No se descargan paquetes de Python" in text
    assert "Se instala desactivado" in text and "acceso completo" in text
    assert text.endswith("Si no lo pediste tú en Iris Store o en Habilidades de IA, pulsa «No».")
    assert "Origen: https://github.com/x/demo\n" in text
    enable = PluginRequest(title="Demo", version="1.2.0", action="enable", tools=2, hooks=1, middleware=1)
    text = dialog_text(enable)
    assert dialog_title(enable) == ENABLE_TITLE
    assert "acceso completo" in text and "(sus funciones automáticas) no se puede limitar" in text
    assert "declara 2 funciones automáticas" in text
    assert text.endswith("Si no lo pediste tú en Permisos, pulsa «No».")
    assert "Hermes" not in dialog_text(request) + text


def test_no_text_asks_to_install_git_any_more():
    texts = [*ERRORS.values(), *engine_plugins.PHASES.values(), *engine_plugins.UNAVAILABLE.values()]
    assert all(not GIT_WORD.search(text) and "git-scm" not in text for text in texts)
    from core.engine_plugin_source import SourceError  # every code the download can give is explained

    for code in ("download_failed", "too_big", "not_pinned_commit", "archive_invalid", "unsafe_archive",
                 "plugin_too_big", "missing_subdir", "source_unsupported", "invalid_source", "filesystem_error"):
        assert code in ERRORS, code
    assert SourceError("x").fallback is False


def test_the_worker_runs_without_a_console_window(tmp_path, monkeypatch):
    """Installing a plugin must not flash a black window: the worker (and the Git it may run) stays hidden."""
    from core import hermes_runtime

    seen: dict = {}

    class Process:
        stdout = iter(['IRIS_PLUGIN_RESULT={"ok": true}\n'])

        def wait(self):
            return 0

        def kill(self):
            pass

    def popen(args, **kwargs):
        seen.update(kwargs)
        return Process()

    monkeypatch.setattr(hermes_runtime, "hermes_python_prefix", lambda: ["python"])
    monkeypatch.setattr(hermes_runtime, "get_hermes_repo", lambda: tmp_path)
    monkeypatch.setattr(hermes_runtime, "hermes_subprocess_env", lambda: {})
    monkeypatch.setattr(engine_plugins.subprocess, "Popen", popen)
    assert engine_plugins.run_worker("install", "demo", SHA, lambda code: None) == {"ok": True}
    assert seen["creationflags"] == hermes_runtime.NO_WINDOW
    if hermes_runtime.os.name == "nt":
        assert seen["creationflags"] & 0x08000000, "CREATE_NO_WINDOW"
    assert seen["stdin"] is engine_plugins.subprocess.DEVNULL


def test_the_cards_of_habilidades_de_ia_get_what_their_button_needs():
    from core.engine_plugins import with_installer

    card = {"name": "demo", "sha": SHA, "available": True, "reason": "", "allowed": False, "installed": True}
    rows = [{"name": "demo", "kind": "plugin", "installed": False}, {"name": "otro", "kind": "plugin", "installed": False},
            {"name": "demo", "installed": True}]
    joined = with_installer(rows, [card])
    assert joined[0] == {"name": "demo", "kind": "plugin", "installed": True, "installer": {
        "sha": SHA, "available": True, "reason": "", "allowed": False, "managed": True}}
    assert joined[1:] == rows[1:], "a plugin outside the catalog and a server of the person stay as they are"
