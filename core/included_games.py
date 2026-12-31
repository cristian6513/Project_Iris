"""The games and readers that come with IRIS (2026-12-26): Iris Chess, Huerto de Iris, Iris corre,
Lector de documentos and Lector PDF. Below, «game» is any of them; ``READERS`` are the ones that
the desktop shows with the everyday apps and not under «Juegos».

They are the same packages anyone installs from Iris Store: same ID, same data folder, same way
in and out. Their sources are in ``games/<id>/``; an installed IRIS has the part that is installed
in ``share/iris-os/games/<id>/``. They need no connection.

Core installs them by itself, without the Windows dialog that every other app needs
(``core.install_confirmation``), only when both are true:

- the files come from IRIS' own folder: no request, app or setting names another one;
- their fingerprint is the one written here. One different byte and the game is not installed.

``IncludedGames.run`` is that way in. Core's start calls it (``core.agent``) and no route does: over
HTTP a game can only be prepared for review, and it is installed after «Instalar» in the dialog,
like any app.

A game this profile already had never comes back by itself (``AppPackageStore.had``): who removed
it decides, and Iris Store offers it again. The same or a newer version is left as it is; an older
one is updated and keeps its data.
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
import importlib.metadata
import json
import logging
import sqlite3
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from core.app_packages import (MAX_MANIFEST_BYTES, AppPackageStore, PackageError, PackageStoreError,
                               check_package, open_store, select_files)
from core.widget_catalog import APP_IDS, ICON_NAMES

logger = logging.getLogger('IRIS.included_games')

# Game → fingerprint of what is installed (`fingerprint` below). After changing games/<id>/, run
# `python -m core.included_games` and copy here what it prints.
GAMES: Mapping[str, str] = {
    'iris-chess': '6bf13a1c6ac2de2f3f1ca9ee182c963492a2269768a4ff31aac3395cdc0485c7',
    'huerto-de-iris': '05d05aae152157275436bed20828b64ec896808a3348bc0c9331ceeba3260317',
    'iris-corre': 'fdf914bdd1cbeee9c2748e27f442b938d597522a4902788317598976f455ad9c',
    'lector-documentos': '607e40765953111a4585aa03aae64774cd071608d8a21440081ff18156416ba6',
    'lector-pdf': 'd75ee3ba5565b5a42d3654818a84809dd11eb0f1c241b5476ca0dbcad75ac3c7',
}
# Included, but not games: they are listed with the everyday apps.
READERS = frozenset({'lector-documentos', 'lector-pdf'})
_PARTS = ('ui', 'backend', 'skill')


def games_folder() -> Path | None:
    """IRIS' own folder of games: the source checkout, or what the installer put beside Python."""
    def candidates():
        yield Path(__file__).resolve().parents[1] / 'games'
        yield Path(sys.prefix) / 'share' / 'iris-os' / 'games'
        try:
            yield Path(importlib.metadata.distribution('iris-os').locate_file('share/iris-os/games'))
        except importlib.metadata.PackageNotFoundError:
            pass
    return next((path for path in candidates() if any((path / app_id / 'app.json').is_file() for app_id in GAMES)), None)


def fingerprint(files: Mapping[str, bytes]) -> str:
    """One value for the names and bytes of everything a game installs."""
    lines = (f'{name}\0{hashlib.sha256(data).hexdigest()}\n' for name, data in sorted(files.items()))
    return hashlib.sha256(''.join(lines).encode('utf-8')).hexdigest()


def read_game(folder: Path) -> dict[str, bytes]:
    """The files of one game that are installed: its app.json, ui/, backend/ and skill/."""
    entries = [('app.json', folder / 'app.json')]
    for part in _PARTS:
        entries += [(path.relative_to(folder).as_posix(), path) for path in sorted((folder / part).rglob('*'))
                    if path.is_file() and '__pycache__' not in path.parts]

    def load(path: Path, limit: int) -> bytes:
        with path.open('rb') as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise PackageError(f'{path.name}: supera el tamaño permitido.')
        return data
    return select_files(entries, load)[0]


def game_package(app_id: str, folder: Path | None = None, *, pins: Mapping[str, str] = GAMES) -> dict:
    """A game ready to install, checked like any package and against its fingerprint."""
    folder = folder or games_folder()
    if app_id not in pins or folder is None:
        raise PackageError('Esa app no viene con esta copia de IRIS.', 'not_included')
    files = read_game(folder / app_id)
    if fingerprint(files) != pins[app_id]:
        raise PackageError('Los archivos de esa app están dañados. Vuelve a instalar IRIS encima para arreglarlos; '
                           'tus datos se conservan.', 'not_included')
    package = check_package(files, bundled_ids=APP_IDS, icon_names=ICON_NAMES)
    if package['manifest']['id'] != app_id:
        raise PackageError('La ficha de esa app no corresponde a su carpeta.', 'not_included')
    return {**package, 'source': 'iris'}


@functools.lru_cache(maxsize=len(GAMES) * 4)
def _card(path: Path) -> dict[str, str] | None:
    """What a list shows of a game: read once, because IRIS' own folder does not change while it runs."""
    try:
        with path.open('rb') as handle:
            manifest = json.loads(handle.read(MAX_MANIFEST_BYTES))
        card = {key: str(manifest[key]) for key in ('id', 'name', 'version', 'description', 'icon', 'accent')}
        return {**card, 'kind': 'app' if card['id'] in READERS else 'game'}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _version(value: str) -> tuple[tuple[int, ...], bool, str]:
    """To compare versions; `1.2.0-beta` (core.app_manifest.VERSION allows it) comes before `1.2.0`."""
    numbers, _, stage = value.partition('-')
    return tuple(int(part) for part in numbers.split('.')), not stage, stage


class IncludedGames:
    """Which games came with IRIS, what this profile did with them, and the silent installation."""

    def __init__(self, home: Callable[[], Path], extensions, *, folder: Callable[[], Path | None] = games_folder,
                 pins: Mapping[str, str] = GAMES):
        self.home, self.extensions, self.folder, self.pins = home, extensions, folder, pins
        self.working = False  # from Core's start until this start's installation ends
        self.engine_wait_s = 120.0  # on the very first start the AI engine is still creating its profile

    def cards(self) -> list[dict[str, str]]:
        folder = self.folder()
        cards = [_card(folder / app_id / 'app.json') for app_id in self.pins] if folder else []
        return [card for card in cards if card and card['id'] in self.pins]

    def package(self, app_id: str) -> dict:
        return game_package(app_id, self.folder(), pins=self.pins)

    def _store(self) -> AppPackageStore | None:
        return open_store(Path(self.home()))

    def pending(self) -> dict[str, str | None]:
        """Games to install (None) or to update (the installation they replace), in order."""
        cards = self.cards()
        store = self._store()
        rows = {row['id']: row for row in store.list()} if store else {}
        had = store.had() if store else set()
        found: dict[str, str | None] = {}
        for card in cards:
            row = rows.get(card['id'])
            if row is None:
                if card['id'] not in had:
                    found[card['id']] = None
            elif _version(row['version']) < _version(card['version']):
                found[card['id']] = row['installation']
        return found

    def listing(self, store: AppPackageStore | None, installed: Iterable[str]) -> dict[str, Any]:
        """For the desktop and the Store: the games of this IRIS and how each one is in this profile."""
        rows, had = set(installed), store.had() if store else set()
        games = []
        for card in self.cards():
            state = ('installed' if card['id'] in rows else 'removed' if card['id'] in had
                     else 'coming' if self.working else 'missing')
            games.append({**card, 'state': state})
        return {'working': self.working, 'games': games}

    async def _engine_profile(self) -> bool:
        end = time.monotonic() + self.engine_wait_s
        while not Path(self.extensions.hermes_home()).is_dir():
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(2)
        return True

    async def run(self, ready: Callable[[], Any] | None = None, changed: Callable[[], Any] | None = None) -> list[str]:
        """Install what is pending, one game at a time, after ``ready`` (the room is on screen).
        ``changed`` tells the desktop at the end, so it shows them without a reload.

        A game that fails is logged and left for the next start; it stops neither the others nor
        anything else of IRIS. Returns the games installed or updated.
        """
        done: list[str] = []
        self.working, told = True, None
        try:
            if not await asyncio.to_thread(self.pending):
                return done
            told = changed
            if ready is not None:
                await ready()
            if not await self._engine_profile():
                return done  # the games' guides go in the AI engine's profile: the next start tries again
            for app_id, expected in (await asyncio.to_thread(self.pending)).items():
                try:
                    package = await asyncio.to_thread(self.package, app_id)
                    await self.extensions.install(package, expected=expected)
                    done.append(app_id)
                except (PackageError, PackageStoreError, OSError, sqlite3.Error, ValueError) as exc:
                    detail = (exc.strerror or '') if isinstance(exc, OSError) else exc
                    logger.warning('No se pudo poner la app incluida «%s»: %s: %s', app_id, type(exc).__name__, detail)
            if done:
                logger.info('Apps incluidas puestas o actualizadas: %s', ', '.join(done))
        finally:
            self.working = False
        if told is not None:
            await told()
        return done


def main() -> int:
    """Print the fingerprints of games/, to copy them into GAMES."""
    folder = games_folder()
    if folder is None:
        print('Falta la carpeta games/ con las apps que vienen con IRIS.', file=sys.stderr)
        return 1
    for app_id in GAMES:
        print(f"    '{app_id}': '{fingerprint(read_game(folder / app_id))}',")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
