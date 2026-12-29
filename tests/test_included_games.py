"""The games and readers that come with IRIS: same packages as the Store's, installed alone once, never against the person."""
import asyncio
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from core import included_games
from core.app_extensions import AppExtensions
from core.app_packages import PackageError, check_package, create_app_packages_router, open_store
from core.app_references import reference_files
from core.included_games import GAMES, READERS, IncludedGames, fingerprint, game_package, games_folder, read_game
from core.install_confirmation import InstallConfirmation, InstallRequest, dialog_text
from core.widget_catalog import APP_IDS, ICON_NAMES

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / 'games'


def installed_files(app_id):
    return {f'games/{app_id}/{name}' for name in read_game(SOURCES / app_id)} | {
        path.relative_to(ROOT).as_posix() for path in (SOURCES / app_id).iterdir() if re.match('LICENSE|LICENCIAS|NOTICE', path.name)}


class Profile:
    """A throwaway profile with the real store and extensions, and the games of ``folder``."""

    def __init__(self, base, folder=SOURCES, pins=GAMES, *, engine=True):
        self.home, self.hermes = base / 'iris', base / 'hermes'
        if engine:
            self.hermes.mkdir(parents=True, exist_ok=True)
        self.extensions = AppExtensions(lambda: self.home, hermes_home=lambda: self.hermes)
        self.games = IncludedGames(lambda: self.home, self.extensions, folder=lambda: folder, pins=pins)

    def start(self, **options):
        """One start of IRIS: what it installs or updates."""
        async def scenario():
            try:
                return await self.games.run(**options)
            finally:
                await self.extensions.close()
        return asyncio.run(scenario())

    def uninstall(self, app_id, **options):
        async def scenario():
            try:
                return await self.extensions.uninstall(app_id, **options)
            finally:
                await self.extensions.close()
        return asyncio.run(scenario())

    def call(self, app_id, action, args):
        async def scenario():
            try:
                return await self.extensions.call(app_id, action, args, caller='ui')
            finally:
                await self.extensions.close()
        return asyncio.run(scenario())

    @property
    def rows(self):
        store = open_store(self.home)
        return {row['id']: row for row in store.list()} if store else {}

    @property
    def versions(self):
        return {app_id: row['version'] for app_id, row in self.rows.items()}

    @property
    def states(self):
        return {game['id']: game['state'] for game in self.games.listing(open_store(self.home), self.rows)['games']}


def other_version(base, app_id, version):
    """A copy of the games where one has another version, and its pins."""
    folder = base / f'games-{version}'
    for name in GAMES:
        for path, data in read_game(SOURCES / name).items():
            target = folder / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    manifest = json.loads((folder / app_id / 'app.json').read_text('utf-8'))
    manifest['version'] = version
    (folder / app_id / 'app.json').write_text(json.dumps(manifest, ensure_ascii=False), 'utf-8')
    return folder, {name: fingerprint(read_game(folder / name)) for name in GAMES}


SHIPPED = {app_id: json.loads((SOURCES / app_id / 'app.json').read_text('utf-8'))['version'] for app_id in GAMES}


# --- What travels with IRIS -----------------------------------------------------------------------

@pytest.mark.parametrize('app_id', GAMES)
def test_the_sources_are_the_reviewed_ones_and_pass_the_rules_of_the_store(app_id):
    package = game_package(app_id)
    assert games_folder() == SOURCES
    assert package['manifest']['id'] == app_id and app_id not in APP_IDS
    assert package['source'] == 'iris'
    for name, data in read_game(SOURCES / app_id).items():
        if not name.endswith(('.png', '.webp')):
            assert b'\r' not in data, f'{name}: the same bytes on every PC'
            assert name.startswith('backend/') or b'Hermes' not in data, f'{name}: people read «IRIS» or «motor de IA»'


def test_every_file_of_a_game_is_declared_wherever_it_must_travel():
    from scripts.runtime_layout import _GAME_FILES
    expected = set().union(*map(installed_files, GAMES))
    declared = tomllib.loads((ROOT / 'pyproject.toml').read_text('utf-8'))['tool']['setuptools']['data-files']
    wheel = {name: folder for folder, names in declared.items() for name in names if name.startswith('games/')}
    assert set(wheel) == expected, 'pyproject.toml'
    assert all(folder == 'share/iris-os/' + name.rsplit('/', 1)[0] for name, folder in wheel.items())
    manifest = (ROOT / 'MANIFEST.in').read_text('utf-8')
    assert {line.split()[1] for line in manifest.splitlines() if line.startswith('include games/')} == expected, 'MANIFEST.in'
    assert _GAME_FILES == {'iris-os/' + name for name in expected}, 'scripts/runtime_layout.py'
    assert 'games' in json.loads((ROOT / 'tools/repositories/exports.json').read_text('utf-8'))['main_roots']


def test_the_public_copy_of_the_repository_keeps_the_games_byte_for_byte():
    from scripts.export_repositories import private_name, rewrite_markdown, scan_secrets
    names = {path.relative_to(ROOT).as_posix() for path in SOURCES.rglob('*') if path.is_file() and '__pycache__' not in path.parts}
    for name in set().union(*map(installed_files, GAMES)):
        data = (ROOT / name).read_bytes()
        assert not private_name(name) and not scan_secrets(name, data)
        if name.endswith('.md'):
            assert rewrite_markdown(data, name, names, component='main')[0] == data


def archive_of_games(change=None):
    files = {'core/included_games.py': (ROOT / 'core/included_games.py').read_bytes()}
    for app_id in GAMES:
        for name in installed_files(app_id):
            files['iris_os-1.data/data/share/iris-os/' + name] = (ROOT / name).read_bytes()
    if change:
        change(files)
    return files


def test_a_package_with_other_games_than_its_code_expects_is_never_published():
    from scripts.verify_distribution import DistributionError, _verify_games
    prefix = 'iris_os-1.data/data/share/iris-os/games/iris-chess/'

    def verify(files):
        _verify_games(list(files), files.__getitem__, '')
    verify(archive_of_games())
    _verify_games(['core/agent.py'], {}.__getitem__, '')  # an archive without games nor their code
    for change in (lambda files: files.update({prefix + 'ui/main.js': b'// other'}),
                   lambda files: files.pop(prefix + 'skill/SKILL.md'),
                   lambda files: files.update({prefix + 'ui/extra.js': b''}),
                   lambda files: files.update({prefix.replace('iris-chess', 'otro') + 'app.json': b'{}'}),
                   lambda files: files.pop('core/included_games.py'),
                   lambda files: [files.pop(name) for name in list(files) if '/iris-corre/' in name]):
        with pytest.raises(DistributionError):
            verify(archive_of_games(change))


# --- One start of IRIS ----------------------------------------------------------------------------

def test_a_new_profile_gets_the_games_and_the_readers_once(tmp_path):
    profile = Profile(tmp_path)
    assert profile.start() == list(GAMES)
    assert profile.versions == SHIPPED
    assert {row['source'] for row in profile.rows.values()} == {'iris'}
    assert (profile.hermes / 'skills/iris-app-iris-chess/SKILL.md').is_file()
    assert profile.states == dict.fromkeys(GAMES, 'installed')
    listing = profile.games.listing(open_store(profile.home), profile.rows)['games']
    assert {game['id'] for game in listing if game['kind'] == 'app'} == READERS, 'the desktop lists them with the everyday apps'
    before = {app_id: row['installation'] for app_id, row in profile.rows.items()}
    assert profile.start() == []
    assert {app_id: row['installation'] for app_id, row in profile.rows.items()} == before


@pytest.mark.parametrize('keep_data', [True, False])
def test_an_uninstalled_game_never_comes_back_alone_not_even_with_a_new_version(tmp_path, keep_data):
    profile = Profile(tmp_path)
    profile.start()
    profile.call('iris-chess', 'get_state', {'include_legal': False})
    profile.uninstall('iris-chess', keep_data=keep_data)
    assert profile.start() == []
    assert 'iris-chess' not in profile.versions and profile.states['iris-chess'] == 'removed'
    folder, pins = other_version(tmp_path, 'iris-chess', '9.0.0')
    later = Profile(tmp_path, folder, pins)
    assert later.start() == [] and 'iris-chess' not in later.versions


def test_a_game_uninstalled_before_iris_wrote_that_down_stays_away_too(tmp_path):
    """IRIS 0.9.15 kept no mark, but the data it left says the person had the game and removed it."""
    profile = Profile(tmp_path)
    profile.start()
    profile.call('huerto-de-iris', 'get_state', {})
    profile.uninstall('huerto-de-iris')
    with open_store(profile.home)._transaction() as conn:
        conn.execute("DELETE FROM meta WHERE key LIKE 'had:%'")
    assert profile.start() == [] and 'huerto-de-iris' not in profile.versions


def test_an_older_game_is_updated_with_its_data_and_an_equal_or_newer_one_is_left_alone(tmp_path):
    old, old_pins = other_version(tmp_path, 'iris-chess', '0.1.0')
    new, new_pins = other_version(tmp_path, 'iris-corre', '9.0.0')
    profile = Profile(tmp_path, old, {'iris-chess': old_pins['iris-chess']})
    profile.start()
    Profile(tmp_path, new, {'iris-corre': new_pins['iris-corre']}).start()
    assert profile.versions == {'iris-chess': '0.1.0', 'iris-corre': '9.0.0'}
    data = profile.home / 'apps/app-packages/data/iris-chess'
    profile.call('iris-chess', 'get_state', {'include_legal': False})
    (data / 'mi-partida.json').write_text('1. e4 e5', 'utf-8')
    after = Profile(tmp_path)
    assert after.start() == [app_id for app_id in GAMES if app_id != 'iris-corre']
    assert after.versions == {**SHIPPED, 'iris-corre': '9.0.0'}
    assert (data / 'mi-partida.json').read_text('utf-8') == '1. e4 e5'


@pytest.mark.parametrize('older, newer', [
    ('0.4.9', '0.4.10'), ('0.4.1-beta.2', '0.4.1'), ('0.4.1', '0.4.2-beta.1'), ('0.4.1-beta.1', '0.4.1-beta.2')])
def test_versions_are_compared_as_people_read_them(older, newer):
    assert included_games._version(older) < included_games._version(newer)


def test_a_trial_version_of_one_game_does_not_stop_the_others(tmp_path):
    folder, pins = other_version(tmp_path, 'iris-chess', '9.0.0-beta.1')
    profile = Profile(tmp_path, folder, {'iris-chess': pins['iris-chess']})
    profile.start()
    after = Profile(tmp_path)
    assert after.start() == [app_id for app_id in GAMES if app_id != 'iris-chess'] and after.versions['iris-chess'] == '9.0.0-beta.1'


def test_a_broken_game_is_not_installed_and_does_not_stop_the_others(tmp_path, caplog):
    folder, _ = other_version(tmp_path, 'iris-corre', SHIPPED['iris-corre'])
    for app_id in GAMES:  # the same bytes as the sources…
        (folder / app_id / 'app.json').write_bytes((SOURCES / app_id / 'app.json').read_bytes())
    with (folder / 'iris-chess/ui/main.js').open('ab') as handle:  # …except one
        handle.write(b'\n')
    profile = Profile(tmp_path, folder)
    assert profile.start() == [app_id for app_id in GAMES if app_id != 'iris-chess']
    assert 'iris-chess' in caplog.text and 'PackageError' in caplog.text
    assert profile.states['iris-chess'] == 'missing', 'the Store offers it'
    shutil.rmtree(folder / 'huerto-de-iris')
    included_games._card.cache_clear()  # as in another start of IRIS
    assert 'huerto-de-iris' not in {card['id'] for card in Profile(tmp_path / 'other', folder).games.cards()}


def test_without_the_folder_or_the_profile_of_the_engine_nothing_happens(tmp_path):
    empty = Profile(tmp_path / 'a')
    empty.games.folder = lambda: None
    assert empty.start() == [] and not empty.home.exists()
    alone = Profile(tmp_path / 'b', engine=False)
    alone.games.engine_wait_s = 0
    assert alone.start() == [] and not alone.hermes.exists(), 'IRIS never creates the profile of the engine'


def test_it_waits_for_iris_to_be_on_screen_only_when_there_is_something_to_do(tmp_path):
    profile, seen = Profile(tmp_path), []

    async def ready():
        seen.append((profile.games.working, dict(profile.versions), set(profile.states.values())))
    assert profile.start(ready=ready) == list(GAMES)
    assert seen == [(True, {}, {'coming'})]
    assert not profile.games.working
    assert profile.start(ready=ready) == [] and len(seen) == 1


def test_core_waits_for_the_first_image_of_iris_or_goes_on_without_a_window(monkeypatch):
    from core import websocket_server as server
    order = []

    async def run(ready, changed):
        await ready()
        order.append('games')

    async def scenario(shown):
        monkeypatch.setattr(server, '_room_shown', asyncio.Event())
        task = asyncio.create_task(server.run_included_games())
        await asyncio.sleep(0.05)
        order.append('waiting')
        if shown:
            await server._handle_face_message(SimpleNamespace(client=SimpleNamespace(host='127.0.0.1')), {'type': 'room_shown', 'payload': {}})
        await asyncio.wait_for(task, 5)
    monkeypatch.setattr(server._included_games, 'run', run)
    monkeypatch.setattr(server, 'GAMES_AFTER_ROOM_S', 0)
    asyncio.run(scenario(True))
    assert order == ['waiting', 'games']
    monkeypatch.setattr(server, 'GAMES_WITHOUT_ROOM_S', 0.2)
    asyncio.run(scenario(False))
    assert order == ['waiting', 'games'] * 2


# --- Nobody else can use the silent way ------------------------------------------------------------

def client(profile, answers):
    app = FastAPI()
    asked = []

    def show(_title, text, _stop):
        asked.append(text)
        return answers.pop(0)
    app.include_router(create_app_packages_router(
        lambda: profile.home, bundled_ids=APP_IDS, icon_names=ICON_NAMES, extensions=profile.extensions,
        confirmation=InstallConfirmation(show), included=profile.games))
    return TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 12345),
                      headers={'Origin': 'http://127.0.0.1'}), asked


def test_over_http_a_game_is_only_installed_after_the_windows_dialog(tmp_path):
    profile = Profile(tmp_path)
    profile.start()
    profile.uninstall('iris-corre')
    api, asked = client(profile, [False, True])
    listing = api.get('/api/app-packages').json()
    assert {app['id']: app['included'] for app in listing['apps']} == {app_id: True for app_id in GAMES if app_id != 'iris-corre'}
    states = {game['id']: game['state'] for game in listing['included']['games']}
    assert states == {**dict.fromkeys(GAMES, 'installed'), 'iris-corre': 'removed'}

    review = api.post('/api/app-packages/inspect/iris-corre')
    assert review.status_code == 200 and 'iris-corre' not in profile.versions, 'preparing installs nothing'
    body = {'token': review.json()['token']}
    assert api.post('/api/app-packages/install', json=body).status_code == 409, '«Cancelar»'
    assert 'iris-corre' not in profile.versions
    assert api.post('/api/app-packages/install', json=body).status_code == 200, '«Instalar»'
    assert profile.versions == SHIPPED
    assert len(asked) == 2 and 'viene con IRIS' in asked[0] and 'en las que confíes' not in asked[0]


def test_a_request_cannot_name_another_package_nor_say_that_its_app_comes_with_iris(tmp_path):
    from tests.test_app_packages import files, make_zip
    profile = Profile(tmp_path)
    api, asked = client(profile, [True])
    for name in ('otra-app', 'store', 'iris-chess2'):
        assert api.post(f'/api/app-packages/inspect/{name}').status_code == 404
    review = api.post('/api/app-packages/inspect', content=make_zip(files()), headers={'Content-Type': 'application/zip'}).json()
    installed = api.post('/api/app-packages/install', json={'token': review['token'], 'source': 'iris', 'included': True}).json()
    assert 'included' not in installed['installed']
    assert 'en las que confíes' in asked[0]
    assert [row['source'] for row in profile.rows.values()] == ['archivo']


def test_no_route_reaches_the_silent_installation():
    """`IncludedGames.run` has one caller: Core's start."""
    callers = [path.name for path in (ROOT / 'core').glob('*.py') if '_included_games.run(' in path.read_text('utf-8')]
    assert callers == ['websocket_server.py']
    source = (ROOT / 'core/websocket_server.py').read_text('utf-8')
    assert source.count('_included_games.run(') == 1
    start = source.index('async def run_included_games')
    assert start < source.index('_included_games.run(') < source.index('\nasync def ', start + 1)
    users = [path.name for path in (ROOT / 'core').glob('*.py') if 'run_included_games' in path.read_text('utf-8')]
    assert sorted(users) == ['agent.py', 'websocket_server.py']


def test_a_wrong_name_or_fingerprint_is_refused_before_the_package_exists(tmp_path):
    with pytest.raises(PackageError):
        game_package('../core')
    with pytest.raises(PackageError):
        game_package('iris-chess', pins={'iris-chess': '0' * 64})
    folder, pins = other_version(tmp_path, 'iris-chess', '1.0.0')
    shutil.copytree(folder / 'iris-chess', folder / 'otro')
    with pytest.raises(PackageError, match='no corresponde'):
        game_package('otro', folder, pins={'otro': pins['iris-chess']})


# --- What Iris and the person read ------------------------------------------------------------------

def test_iris_reads_that_the_games_come_with_iris_and_other_apps_are_still_third_party(tmp_path):
    profile = Profile(tmp_path)
    profile.start()
    rows = list(profile.rows.values())
    rows[0] = {**copy.deepcopy(rows[0]), 'source': 'archivo'}
    files = reference_files(installed_rows=rows, operations=[])
    mine, theirs = files['references/apps/iris-chess.md'], files['references/apps/huerto-de-iris.md']
    assert 'App que viene con IRIS' in mine and 'terceros' not in mine
    assert 'App de terceros' in theirs and 'viene con IRIS' not in theirs
    index = files['SKILL.md']
    assert index.index('## Otras que vienen con IRIS') < index.index('`iris-chess`') < index.index('(terceros)') < index.index('`huerto-de-iris`')


def test_the_dialog_of_any_other_app_did_not_change():
    text = dialog_text(InstallRequest(name='Demo', version='1.0.0', update=False, python=False, skill=False))
    assert 'Instala solo apps de personas en las que confíes.' in text and 'viene con IRIS' not in text


def test_the_command_prints_the_fingerprints_to_copy(capsys):
    assert included_games.main() == 0
    assert capsys.readouterr().out.splitlines() == [f"    '{app_id}': '{pin}'," for app_id, pin in GAMES.items()]


# --- Each game's own tests ----------------------------------------------------------------------------

def own_tests(app_id, command):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(('IRIS_', 'HERMES'))}
    env.update(PYTHON=sys.executable, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run(command, cwd=SOURCES / app_id, env=env, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=900, stdin=subprocess.DEVNULL)
    assert result.returncode == 0, (result.stdout + result.stderr)[-4000:]


@pytest.mark.parametrize('app_id', GAMES)
def test_its_own_python_tests_pass(app_id):
    own_tests(app_id, [sys.executable, '-B', '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'])


@pytest.mark.skipif(shutil.which('node') is None, reason='needs Node.js')
@pytest.mark.parametrize('app_id', GAMES)
def test_its_own_javascript_tests_pass(app_id):
    names = sorted(path.relative_to(SOURCES / app_id).as_posix() for path in (SOURCES / app_id / 'tests/js').glob('*.test.mjs'))
    assert names
    own_tests(app_id, [shutil.which('node'), '--test', *names])


def test_the_versions_of_the_notes_are_the_ones_of_the_games():
    notes = (SOURCES / 'README.md').read_text('utf-8')
    assert dict(re.findall(r'\[`([a-z-]+)/`\][^|]*\|[^|]*\| ([0-9.]+) \|', notes)) == SHIPPED


def test_check_package_is_the_same_reader_the_store_uses():
    package = game_package('iris-corre')
    again = check_package(read_game(SOURCES / 'iris-corre'), bundled_ids=APP_IDS, icon_names=ICON_NAMES)
    assert again['digest'] == package['digest']
