"""F17: install IRIS OS apps from a file — the first, simple Iris Store.

A package is the folder of an app (`app.json` + `ui/`), as a .zip or as the files of a folder.
Core checks it with the same rules as the build (scripts/build_app_catalog.mjs) and keeps its
files inside a profile SQLite store, never as loose files: nothing is extracted to disk, no
archive path becomes a file path, and uninstalling deletes rows, not folders.

Trust model chosen by the user for this phase (2026-10-20): an installed app runs like the
bundled ones, with the same access as Iris. Iris says so before installing and lists what its
code appears to do (`scan_risks`, a heuristic, not a guarantee). Installed apps bring no Python
service, no Hermes skill and request no capability: only interface and widgets.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import stat
import threading
import time
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from core.app_manifest import validate_app_manifest
from core.app_extension_files import component_files
from core.calendar_api import _PrivateRoute
from core.profile_paths import ProfilePathError
from core.profile_sqlite import ProfileSqliteStore, StoreSpec, profile_store_path
from core.request_security import is_loopback_host, is_trusted_local_origin

logger = logging.getLogger('IRIS.app_packages')

MAX_REQUEST_BYTES = 6 * 1024 * 1024        # the .zip, or the folder sent as JSON (base64)
MAX_ENTRIES = 400                          # every entry of the archive, kept or not
MAX_MANIFEST_BYTES = 16 * 1024             # as the build
MAX_UI_FILE_BYTES = 512 * 1024             # as the build
MAX_UI_BYTES = 2 * 1024 * 1024             # as the build
MAX_PACKAGES = 32
UI_EXTENSIONS = {'js': 'text/javascript', 'css': 'text/css', 'svg': 'image/svg+xml',
                 'png': 'image/png', 'webp': 'image/webp', 'json': 'application/json'}
UI_SEGMENT = re.compile(r'[a-z0-9][a-z0-9_.-]{0,63}')
INSTALLATION = re.compile(r'ins_[0-9a-f]{32}')
TOKEN = re.compile(r'[A-Za-z0-9_-]{32,64}')
CREATE_APP = re.compile(r'^export (?:async )?function createApp\(', re.M)
CREATE_WIDGET = re.compile(r'^export (?:async )?function createWidget\(', re.M)
# Everything besides app.json and ui/ (README, tests, licence) ships with the package but is
# not installed; the Store lists it. A service runs inside Core and a skill inside Hermes: both need a maintainer's review (F09).
REVIEW_ONLY = {'backend': 'un servicio de Python (backend/)', 'skill': 'una skill para Iris (skill/)'}
RESERVED_IDS = frozenset({'store', 'chat', 'desktop', 'apps', 'iris', 'hermes', 'core', 'face', 'system'})


class PackageError(ValueError):
    def __init__(self, message: str, code: str = 'invalid_package'):
        super().__init__(message)
        self.code = code


class PackageStoreError(RuntimeError):
    pass


# ---------------------------------------------------------------- reading a package

def _entry_name(raw: str) -> list[str]:
    if not isinstance(raw, str) or not raw or len(raw) > 240 or '\\' in raw or ':' in raw \
            or any(ord(char) < 32 or ord(char) == 127 for char in raw) or raw.startswith('/'):
        raise PackageError('El paquete contiene un nombre de archivo no válido.')
    parts = raw.rstrip('/').split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise PackageError('El paquete contiene rutas no válidas («..» o carpetas vacías).')
    return parts


def read_zip(data: bytes) -> tuple[dict[str, bytes], list[str]]:
    """Files of a .zip as {posix path: bytes}, bounded before anything is decompressed."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        raise PackageError('El archivo no es un .zip válido.') from None
    if len(infos) > MAX_ENTRIES:
        raise PackageError(f'El paquete tiene más de {MAX_ENTRIES} archivos.')
    entries = []
    for info in infos:
        parts = _entry_name(info.filename)
        if info.is_dir():
            continue
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise PackageError('El paquete contiene enlaces; no se admiten.')
        if info.flag_bits & 0x1:
            raise PackageError('El paquete está cifrado con contraseña.')
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise PackageError('El .zip usa una compresión no admitida. Usa la compresión normal (Deflate).')
        entries.append(('/'.join(parts), info))
    return select_files(entries, lambda info, limit: _read_member(archive, info, limit))


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:
        raise PackageError(f'{info.filename}: supera el tamaño permitido.')
    try:
        with archive.open(info) as handle:
            data = handle.read(limit + 1)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError, RuntimeError, NotImplementedError):
        raise PackageError(f'{info.filename}: no se pudo leer del .zip.') from None
    if len(data) > limit or len(data) != info.file_size:
        raise PackageError(f'{info.filename}: su tamaño no coincide con el declarado.')
    return data


def read_folder(payload) -> tuple[dict[str, bytes], list[str]]:
    """The files of a folder chosen in the Store, sent as JSON {files: [{path, data}]} (base64)."""
    files = payload.get('files') if isinstance(payload, dict) else None
    if not isinstance(files, list) or not files:
        raise PackageError('La carpeta está vacía.')
    if len(files) > MAX_ENTRIES:
        raise PackageError(f'La carpeta tiene más de {MAX_ENTRIES} archivos.')
    entries = []
    for item in files:
        if not isinstance(item, dict) or set(item) != {'path', 'data'} or not isinstance(item['data'], str):
            raise PackageError('La carpeta no se envió en el formato esperado.')
        entries.append(('/'.join(_entry_name(item['path'])), item['data']))

    def decode(data: str, limit: int) -> bytes:
        if len(data) > (limit * 4 // 3) + 8:
            raise PackageError('Un archivo de la carpeta supera el tamaño permitido.')
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise PackageError('La carpeta no se envió en el formato esperado.') from None
        if len(raw) > limit:
            raise PackageError('Un archivo de la carpeta supera el tamaño permitido.')
        return raw
    return select_files(entries, decode)


def select_files(entries, load: Callable) -> tuple[dict[str, bytes], list[str]]:
    """Strip one wrapping folder (enfoque/app.json), then load only app.json and ui/ files."""
    # System leftovers of macOS zips and hidden folders (.git, .DS_Store) are not part of an app.
    entries = [(name, source) for name, source in entries
               if not any(part.startswith('.') or part == '__MACOSX' for part in name.split('/'))]
    names = [name for name, _ in entries]
    if len({name.casefold() for name in names}) != len(names):
        raise PackageError('El paquete repite un archivo (quizá con otra mayúscula).')
    roots = {name.split('/', 1)[0] for name in names}
    if 'app.json' not in names and len(roots) == 1 and all('/' in name for name in names):
        prefix = next(iter(roots)) + '/'
        entries = [(name[len(prefix):], source) for name, source in entries]
    files: dict[str, bytes] = {}
    ignored: list[str] = []
    total = 0
    component_total = 0
    for name, source in entries:
        top = name.split('/', 1)[0]
        if name == 'app.json':
            files[name] = load(source, MAX_MANIFEST_BYTES)
        elif top in REVIEW_ONLY:
            data = load(source, 256 * 1024)
            component_total += len(data)
            if component_total > 1024 * 1024:
                raise PackageError('Python y la skill superan 1 MiB.')
            files[name] = data
        elif name.startswith('ui/'):
            data = load(source, MAX_UI_FILE_BYTES)
            total += len(data)
            if total > MAX_UI_BYTES:
                raise PackageError(f'La interfaz supera {MAX_UI_BYTES // 1024 // 1024} MB en total.')
            files[name] = data
        else:
            ignored.append(name)
    if any(name.startswith(('backend/', 'skill/')) for name in files):
        try:
            manifest = json.loads(files.get('app.json', b'{}'))
        except (ValueError, UnicodeError):
            manifest = {}
        if not isinstance(manifest, dict) or manifest.get('sdkVersion') != 2 or not manifest.get('extension'):
            raise PackageError('Esta app trae un servicio de Python o una skill para Iris sin el contrato '
                               '«extension» del SDK 2. Actualiza la ficha; no se activan servicios revisados desde la Store.', 'needs_review')
    return files, sorted(ignored)


# ---------------------------------------------------------------- checking a package

SIGNALS = (
    ('network', 'Se conecta a internet o a otros servicios',
     re.compile(r'\bfetch\s*\(|XMLHttpRequest|\bWebSocket\s*\(|\bEventSource\s*\(|sendBeacon|\bimport\s*\(\s*[\'"`]https?:|from\s+[\'"]https?:')),
    ('iris', 'Llama a funciones internas de Iris (correo, chat, ajustes…)',
     re.compile(r'[\'"`]/api/|[\'"`]/ws\b|127\.0\.0\.1|localhost:|new\s+WebSocket')),
    ('links', 'Contiene direcciones de internet', re.compile(r'https?://(?!www\.w3\.org/)')),
    ('dynamic', 'Ejecuta código creado en el momento',
     re.compile(r'\beval\s*\(|\bnew\s+Function\s*\(|\bFunction\s*\(\s*[\'"`]|set(?:Timeout|Interval)\s*\(\s*[\'"`]|\bimport\s*\(\s*(?![\'"`]\.{1,2}/)')),
    ('html', 'Inserta HTML sin filtrar',
     re.compile(r'\.innerHTML\s*[+]?=|\.outerHTML\s*=|insertAdjacentHTML|document\.write')),
    ('storage', 'Guarda datos en el navegador', re.compile(r'localStorage|sessionStorage|indexedDB|document\.cookie')),
    ('navigation', 'Abre ventanas o páginas', re.compile(r'window\.open\s*\(|\blocation\s*=|location\.(?:href\s*=|assign|replace)')),
)
LONG_LINE = 1500
CSS_REMOTE = re.compile(r'(?i)url\(\s*\\?[\'"]?\s*(?:https?:)?//|@import\s')
BLOB = re.compile(r'[A-Za-z0-9+/=]{400,}|(?:\\x[0-9a-fA-F]{2}){40,}')


def scan_risks(files: dict[str, bytes], *, css_modules: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """What the code appears to do, by plain text search. A hint for the person, not a verdict."""
    found: dict[str, set] = {}
    for path, data in files.items():
        if path.startswith('__extension__/backend/'):
            found.setdefault('python', set()).add(path.removeprefix('__extension__/'))
        if path.startswith('__extension__/skill/'):
            found.setdefault('skill', set()).add(path.removeprefix('__extension__/'))
        if path in css_modules:
            # Only CSS converted by Core gets this treatment; a supplied .css.js is executable JS.
            text = data.decode('utf-8', 'replace')
            if CSS_REMOTE.search(text):
                found.setdefault('network', set()).add(path)
            if re.search(r'https?://(?!www\.w3\.org/)', text):
                found.setdefault('links', set()).add(path)
            continue
        if not path.endswith(('.js', '.svg')):
            continue
        text = data.decode('utf-8', 'replace')
        for code, _, pattern in SIGNALS:
            if pattern.search(text):
                found.setdefault(code, set()).add(path)
        if path.endswith('.js') and (any(len(line) > LONG_LINE for line in text.splitlines()) or BLOB.search(text)):
            found.setdefault('obfuscated', set()).add(path)
    labels = {code: label for code, label, _ in SIGNALS} | {'obfuscated': 'Tiene código comprimido o difícil de revisar',
        'python': 'Ejecuta código Python local con tus permisos', 'skill': 'Añade instrucciones de uso para Iris'}
    order = ['python', 'skill'] + [code for code, _, _ in SIGNALS] + ['obfuscated']
    return [{'code': code, 'label': labels[code], 'files': sorted(found[code])} for code in order if code in found]


def check_package(files: dict[str, bytes], ignored=(), *, bundled_ids, icon_names) -> dict:
    """Validate like the build does; return the manifest, the files to serve and a summary."""
    ignored = list(ignored)
    if 'app.json' not in files:
        raise PackageError('Falta app.json: elige la carpeta de la app o un .zip que la contenga.')
    try:
        raw = json.loads(files['app.json'].decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackageError(f'app.json no es un JSON válido ({exc.__class__.__name__}).') from None
    result = validate_app_manifest(raw, icon_names=icon_names)
    if not result['ok']:
        raise PackageError('app.json no es válido: ' + '; '.join(result['errors'][:6]))
    manifest = result['manifest']
    app_id = manifest['id']
    if app_id in bundled_ids or app_id in RESERVED_IDS:
        raise PackageError(f'El id «{app_id}» pertenece a una app incluida con Iris. Cambia el id de la app.', 'reserved_id')
    if 'entry' not in manifest['ui']:
        raise PackageError('Una app de la Store trae su interfaz en ui/ («ui.entry»), no un módulo de Iris.')
    if manifest['presentation'] != 'window':
        raise PackageError('Una app de la Store se abre en ventana («presentation»: «window»).')
    if manifest['requestedCapabilities'] or manifest['services']:
        raise PackageError('Esta versión de la Store instala apps sin permisos ni servicios.', 'needs_review')

    styles = {manifest['ui'].get('style')} | {widget.get('style') for widget in manifest.get('widgets', [])}
    try:
        outputs: dict[str, bytes] = component_files(files, manifest)
    except ValueError as exc:
        raise PackageError(str(exc)) from None
    css_modules: set[str] = set()
    for path, data in sorted(files.items()):
        if path == 'app.json' or path.startswith(('backend/', 'skill/')):
            continue
        rel = path[len('ui/'):]
        segments = rel.split('/')
        extension = rel.rsplit('.', 1)[-1] if '.' in rel else ''
        if len(segments) > 3 or not all(UI_SEGMENT.fullmatch(segment) for segment in segments):
            raise PackageError(f'ui/{rel}: nombres en minúsculas, sin espacios, hasta dos subcarpetas.')
        if extension not in UI_EXTENSIONS:
            raise PackageError(f'ui/{rel}: solo se instalan archivos .js, .css, .svg, .png, .webp y .json.')
        if extension in ('js', 'css', 'svg', 'json'):
            try:
                text = data.decode('utf-8')
            except UnicodeDecodeError:
                raise PackageError(f'ui/{rel}: no es texto UTF-8.') from None
        if extension == 'css':
            if rel not in styles:
                raise PackageError(f'ui/{rel}: una app tiene una sola hoja de estilos, la de ui.style (y las de sus widgets).')
            # As the build: the stylesheet becomes a module that exports its text.
            key, data = f'{rel}.js', f'export default {json.dumps(text)};\n'.encode()
            css_modules.add(key)
        else:
            key = rel
        if key in outputs:
            raise PackageError(f'ui/{rel}: se publicaría como {key}, igual que otro archivo.')
        outputs[key] = data

    def module(name: str, pattern, what: str) -> None:
        source = outputs.get(name)
        if source is None or not pattern.search(source.decode('utf-8')):
            raise PackageError(f'ui/{name}: falta el módulo o no exporta {what}.')
    module(manifest['ui']['entry'], CREATE_APP, 'createApp()')
    if manifest['ui'].get('style') and f"{manifest['ui']['style']}.js" not in outputs:
        raise PackageError(f"ui/{manifest['ui']['style']}: falta la hoja de estilos (ui.style).")
    for widget in manifest.get('widgets', []):
        module(widget['entry'], CREATE_WIDGET, 'createWidget()')
        if widget.get('style') and f"{widget['style']}.js" not in outputs:
            raise PackageError(f"ui/{widget['style']}: falta el estilo del widget.")

    digest = hashlib.sha256(json.dumps([manifest, sorted((path, hashlib.sha256(data).hexdigest())
                                                         for path, data in outputs.items())]).encode()).hexdigest()
    return {'manifest': manifest, 'files': outputs, 'digest': digest, 'ignored': ignored,
            'size': sum(len(data) for data in outputs.values()), 'risks': scan_risks(outputs, css_modules=css_modules)}


# ---------------------------------------------------------------- the store

PACKAGE_SPEC = StoreSpec(
    folder=('apps', 'app-packages'), filename='packages.sqlite3', lock_name='packages.lock',
    noun='almacén de apps instaladas', schema=(
        'CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)',
        'CREATE TABLE IF NOT EXISTS packages (app_id TEXT PRIMARY KEY, installation TEXT NOT NULL UNIQUE, '
        'version TEXT NOT NULL, manifest TEXT NOT NULL, digest TEXT NOT NULL, size INTEGER NOT NULL, '
        'installed_at TEXT NOT NULL, source TEXT NOT NULL)',
        'CREATE TABLE IF NOT EXISTS files (installation TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, '
        'content BLOB NOT NULL, PRIMARY KEY (installation, path))',
        'CREATE TABLE IF NOT EXISTS extension_changes (app_id TEXT PRIMARY KEY, payload TEXT NOT NULL)'),
    schema_version=2, store_name='iris.app-packages/v1', path_error=PackageStoreError,
    version_error=PackageStoreError, busy_error=PackageStoreError)


class AppPackageStore(ProfileSqliteStore):
    SPEC = PACKAGE_SPEC
    # The database files this process already opened whole (schema and version written): path →
    # (file identity, store_id). Every request opens the store, and that first opening writes.
    _prepared: dict[str, tuple[tuple[int, int], str]] = {}

    @property
    def _key(self) -> str:
        return os.path.normcase(str(self.path))

    def _open(self) -> None:
        identity, known = self._boundary(), self._prepared.get(self._key)
        if known is not None and identity == known[0]:
            self._store_id = known[1]  # each connection still proves it reached this store
            return
        super()._open()
        prepared = self._boundary()
        if prepared is not None and self._store_id is not None:
            self._prepared[self._key] = (prepared, self._store_id)

    def _connect(self) -> sqlite3.Connection:
        try:
            return super()._connect()
        except PackageStoreError:
            self._prepared.pop(self._key, None)  # another store may be there now: the next opening is whole
            raise

    def signature(self) -> tuple[int, int, int] | None:
        """Changes with every write, whoever makes it (each one ends in the database file)."""
        try:
            info = os.stat(self.path)
        except OSError:
            return None
        return info.st_ino, info.st_mtime_ns, info.st_size

    @staticmethod
    def _row(row) -> dict:
        return {'id': row[0], 'installation': row[1], 'version': row[2], 'manifest': json.loads(row[3]),
                'digest': row[4], 'size': row[5], 'installed_at': row[6], 'source': row[7]}

    def list(self) -> list[dict]:
        with self._read() as conn:
            return [self._row(row) for row in conn.execute(
                'SELECT app_id,installation,version,manifest,digest,size,installed_at,source FROM packages ORDER BY app_id')]

    def get(self, app_id: str):
        with self._read() as conn:
            row = conn.execute('SELECT app_id,installation,version,manifest,digest,size,installed_at,source '
                               'FROM packages WHERE app_id=?', (app_id,)).fetchone()
            return self._row(row) if row else None

    def interface(self, installation: str) -> dict[str, bytes | None]:
        """Every interface file of one installed app, None for one whose bytes are not the installed
        ones; empty when that installation is gone."""
        with self._read() as conn:
            rows = conn.execute('SELECT f.path, f.sha256, f.content FROM files f JOIN packages p ON p.installation=f.installation '
                                "WHERE f.installation=? AND substr(f.path, 1, 2) <> '__'", (installation,)).fetchall()
        return {path: data if hashlib.sha256(data := bytes(content)).hexdigest() == digest else None
                for path, digest, content in rows}

    def overview(self) -> tuple[list[dict], list[dict], dict[str, str]]:
        """(changes left halfway, installed apps, app → engine profile of its skill), in one read."""
        with self._read() as conn:
            changes = [json.loads(row[0]) for row in conn.execute('SELECT payload FROM extension_changes')]
            rows = [self._row(row) for row in conn.execute(
                'SELECT app_id,installation,version,manifest,digest,size,installed_at,source FROM packages ORDER BY app_id')]
            homes = {key.removeprefix('skill-home:'): value for key, value in conn.execute('SELECT key, value FROM meta')
                     if key.startswith('skill-home:')}
        return changes, rows, homes

    def install(self, package: dict, *, expected: str | None, installation: str | None = None, skill_home: str | None = None) -> dict:
        """One transaction: the new version replaces the old one entirely, or nothing changes."""
        manifest = package['manifest']
        installation = installation or 'ins_' + secrets.token_hex(16)
        if not INSTALLATION.fullmatch(installation):
            raise PackageError('Identidad de instalación no válida.')
        with self._transaction() as conn:
            row = conn.execute('SELECT installation FROM packages WHERE app_id=?', (manifest['id'],)).fetchone()
            if (row[0] if row else None) != expected:
                raise PackageError('La app cambió mientras la revisabas. Vuelve a elegir el archivo.', 'changed')
            if not row and conn.execute('SELECT count(*) FROM packages').fetchone()[0] >= MAX_PACKAGES:
                raise PackageError(f'Ya hay {MAX_PACKAGES} apps instaladas. Desinstala alguna antes.')
            if row:
                conn.execute('DELETE FROM files WHERE installation=?', (row[0],))
                conn.execute('DELETE FROM packages WHERE app_id=?', (manifest['id'],))
            conn.execute('INSERT INTO packages VALUES (?,?,?,?,?,?,?,?)', (
                manifest['id'], installation, manifest['version'], json.dumps(manifest, ensure_ascii=False),
                package['digest'], package['size'], datetime.now(timezone.utc).isoformat(timespec='seconds'),
                package.get('source', 'archivo')))
            conn.executemany('INSERT INTO files VALUES (?,?,?,?)', [
                (installation, path, hashlib.sha256(data).hexdigest(), data) for path, data in package['files'].items()])
            conn.execute('DELETE FROM meta WHERE key=?', ('skill-home:' + manifest['id'],))
            if skill_home is not None:
                conn.execute('INSERT INTO meta VALUES (?,?)', ('skill-home:' + manifest['id'], skill_home))
            conn.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('had:' + manifest['id'], '1'))
        return self.get(manifest['id'])

    def uninstall(self, app_id: str):
        with self._transaction() as conn:
            row = conn.execute('SELECT installation, version FROM packages WHERE app_id=?', (app_id,)).fetchone()
            if not row:
                return None
            conn.execute('DELETE FROM files WHERE installation=?', (row[0],))
            conn.execute('DELETE FROM packages WHERE app_id=?', (app_id,))
            conn.execute('DELETE FROM meta WHERE key IN (?,?)', ('skill-home:' + app_id, 'start:' + app_id))
            conn.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('had:' + app_id, '1'))
            return {'id': app_id, 'version': row[1]}

    def starts(self) -> set[str]:
        """Apps the person switched on to start with IRIS. An update keeps the choice; an uninstall forgets it."""
        with self._read() as conn:
            return {key.partition(':')[2] for key, in conn.execute('SELECT key FROM meta') if key.startswith('start:')}

    def set_start(self, app_id: str, on: bool) -> None:
        with self._transaction() as conn:
            if on:
                conn.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('start:' + app_id, '1'))
            else:
                conn.execute('DELETE FROM meta WHERE key=?', ('start:' + app_id,))

    def had(self) -> set[str]:
        """Apps this profile has or had: IRIS never installs one of them again by itself.

        Written with every install and uninstall, in the same transaction, so a cut between both
        never forgets that the person removed an app. IRIS 0.9.15 and older wrote no mark, but the
        owner of the data they kept (``data-owner:``) says the same."""
        with self._read() as conn:
            return {key.partition(':')[2] for key, in conn.execute('SELECT key FROM meta')
                    if key.startswith(('had:', 'data-owner:'))}

    def components(self, row: dict) -> dict[str, bytes]:
        with self._read() as conn:
            entries = conn.execute('SELECT path,sha256,content FROM files WHERE installation=? AND path LIKE ?',
                                   (row['installation'], '__extension__/%')).fetchall()
        files = {}
        for name, digest, raw in entries:
            if not name.startswith('__extension__/'):
                continue
            data = bytes(raw)
            if hashlib.sha256(data).hexdigest() != digest:
                raise PackageStoreError('Un componente de la app instalada cambió.')
            files[name] = data
        return files

    def skill_home(self, app_id: str):
        with self._read() as conn:
            row = conn.execute('SELECT value FROM meta WHERE key=?', ('skill-home:' + app_id,)).fetchone()
        return row[0] if row else None

    def changes(self):
        with self._read() as conn:
            return [json.loads(row[0]) for row in conn.execute('SELECT payload FROM extension_changes')]

    def journal(self, app_id: str, payload: dict | None):
        with self._transaction() as conn:
            if payload is None:
                conn.execute('DELETE FROM extension_changes WHERE app_id=?', (app_id,))
            else:
                conn.execute('INSERT INTO extension_changes VALUES (?,?)', (app_id, json.dumps(payload)))


def file_url(installation: str, path: str) -> str:
    return f'/api/app-packages/files/{installation}/{path}'


def public_entry(row: dict) -> dict:
    """What Face needs to register an installed app: its checked manifest and module URLs."""
    manifest, installation = row['manifest'], row['installation']
    ui = manifest['ui']
    return {'id': row['id'], 'version': row['version'], 'installed_at': row['installed_at'], 'size': row['size'],
            'manifest': manifest, 'entry': file_url(installation, ui['entry']),
            **({'included': True} if row.get('source') == 'iris' else {}),
            **({'style': file_url(installation, ui['style'] + '.js')} if ui.get('style') else {}),
            'widgets': {widget['id']: {'entry': file_url(installation, widget['entry']),
                                       **({'style': file_url(installation, widget['style'] + '.js')} if widget.get('style') else {})}
                        for widget in manifest.get('widgets', [])}}


def open_store(home: Path, *, create: bool = False):
    root = Path(home)
    try:
        path = profile_store_path(PACKAGE_SPEC, root)
    except ProfilePathError as exc:
        raise PackageStoreError('La carpeta de apps instaladas no es una carpeta normal del perfil.') from exc
    return AppPackageStore(path, root=root) if create or path.exists() else None


def installed_catalog(home: Path) -> tuple[dict, set]:
    """Widgets and app IDs of installed apps, for the desktop's own checks (desktop_widgets)."""
    store = open_store(home)
    if store is None:
        return {}, set()
    rows = store.list()
    widgets = {widget['id']: {'name': widget['name'], 'app': row['id'], 'size': widget['size'],
                              'configVersion': widget['configVersion']}
               for row in rows for widget in row['manifest'].get('widgets', [])}
    return widgets, {row['id'] for row in rows}


# ---------------------------------------------------------------- HTTP

class _Served:
    """Interface files of the apps in use, in memory (2026-12-26).

    A window of 30 files asked the store 30 times, each one a locked opening of the database (75-150 ms).
    An installation's files never change under its ID, so they are read and checked once, and again
    when the database file changes: an update or an uninstall leaves the old address without files.
    """
    MAX_BYTES = 24 * 1024 * 1024

    def __init__(self):
        self.items: OrderedDict[str, tuple[tuple, dict[str, bytes | None]]] = OrderedDict()
        self.lock = threading.Lock()  # one read for the files a window asks for together

    def file(self, store: AppPackageStore, installation: str, path: str) -> bytes | None:
        with self.lock:
            state = (str(store.path), store.signature())
            held = self.items.get(installation)
            if held is None or held[0] != state or state[1] is None:
                self.items.pop(installation, None)
                files = store.interface(installation)
                if not files:
                    return None
                held = self.items[installation] = (state, files)
                while len(self.items) > 1 and sum(len(data or b'') for _, kept in self.items.values() for data in kept.values()) > self.MAX_BYTES:
                    self.items.popitem(last=False)
            self.items.move_to_end(installation)
            files = held[1]
        if path in files and files[path] is None:
            raise PackageStoreError('Un archivo de la app instalada cambió.')
        return files.get(path)


def _cause(exc: BaseException) -> str:
    """For the log: what failed, without the paths an OSError carries."""
    detail = (exc.strerror or '') if isinstance(exc, OSError) else str(exc)
    return f'{type(exc).__name__}: {detail}' if detail else type(exc).__name__


class _Staging:
    """Checked packages waiting for the person's yes; memory only, a few minutes, a few at once."""
    TTL = 15 * 60

    def __init__(self, clock=time.monotonic):
        self.clock, self.items, self.lock = clock, {}, threading.Lock()

    def put(self, package: dict) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = self.clock()
            self.items = {key: value for key, value in self.items.items() if value[0] > now}
            while len(self.items) >= 4:
                self.items.pop(next(iter(self.items)))
            self.items[token] = (now + self.TTL, package)
        return token

    def peek(self, token: str):
        with self.lock:
            entry = self.items.get(token)
        return entry[1] if entry and entry[0] > self.clock() else None

    def take(self, token: str):
        with self.lock:
            entry = self.items.pop(token, None)
        return entry[1] if entry and entry[0] > self.clock() else None


# What Core says when the Windows confirmation (core.install_confirmation) gives no yes.
_NOT_CONFIRMED = {
    'no': ('No se instaló: elegiste «No» en la ventana de Windows.', 'not_confirmed'),
    'timeout': ('No se instaló: nadie respondió a la ventana de Windows en 2 minutos.', 'not_confirmed'),
    'busy': ('Ya hay una ventana de Windows de IRIS esperando tu respuesta.', 'confirmation_busy'),
    'unavailable': ('No se instaló: este equipo no puede mostrar la ventana de Windows que confirma '
                    'la instalación.', 'confirmation_unavailable'),
}
_NOT_ERASED = {
    'no': ('No se desinstaló: elegiste «No» en la ventana de Windows.', 'not_confirmed'),
    'timeout': ('No se desinstaló: nadie respondió a la ventana de Windows en 2 minutos.', 'not_confirmed'),
    'busy': _NOT_CONFIRMED['busy'],
    'unavailable': ('No se desinstaló: este equipo no puede mostrar la ventana de Windows que confirma el borrado. '
                    'Puedes desinstalarla conservando sus datos.', 'confirmation_unavailable'),
}


def create_app_packages_router(home: Callable[[], Path], *, bundled_ids, icon_names,
                               forget_app: Callable[[Path, str], bool] | None = None, clock=time.monotonic,
                               extensions=None, confirmation=None, included=None):
    if extensions is None:
        from core.app_extensions import AppExtensions
        extensions = AppExtensions(home)
    if confirmation is None:
        # Audit H07: an app in Iris' page can press any button Iris draws, so the yes that
        # installs comes from a Windows dialog, outside the page.
        from core.install_confirmation import InstallConfirmation
        confirmation = InstallConfirmation()
    staging, served = _Staging(clock), _Served()

    def local(request: Request):
        if not request.client or not is_loopback_host(request.client.host):
            raise HTTPException(403, 'Las apps solo se instalan desde este equipo.')
        origin = request.headers.get('origin')
        if request.method != 'GET' and (not origin or not is_trusted_local_origin(
                origin, request.url.hostname, request_scheme=request.url.scheme, request_port=request.url.port)):
            raise HTTPException(403, 'Abre Iris Store en la ventana local de Iris.')

    router = APIRouter(prefix='/api/app-packages', dependencies=[Depends(local)], route_class=_PrivateRoute)

    def refuse(exc: PackageError, status: int = 422):
        return JSONResponse({'error': {'code': exc.code, 'message': str(exc)}}, status_code=status)

    def unavailable(exc: BaseException, doing: str):
        logger.warning('Almacén de apps: %s. %s', doing, _cause(exc))
        return JSONResponse({'error': {'code': 'store_unavailable',
                                       'message': 'No pude completar la operación del almacén. Vuelve a consultar las apps instaladas antes de reintentar.'}}, status_code=503)

    def summary(package: dict, current: dict | None) -> dict:
        manifest = package['manifest']
        return {'id': manifest['id'], 'name': manifest['name'], 'version': manifest['version'],
                'description': manifest['description'], 'icon': manifest['icon'], 'accent': manifest['accent'],
                'widgets': [{'id': widget['id'], 'name': widget['name']} for widget in manifest.get('widgets', [])],
                'size': package['size'], 'files': len(package['files']), 'ignored': package['ignored'],
                'risks': package['risks'], 'current': {'version': current['version']} if current else None,
                **({'extension': {'python': manifest['extension'].get('python'),
                                   'skill': 'iris-app-' + manifest['id'] if manifest['extension']['skill'] else None,
                                   'operations': [{'action': op['action'], 'label': op['label'], 'effect': op['effect'],
                                                   'audience': op.get('audience', 'all')}
                                                  for op in manifest['extension']['operations']],
                                   'dependencies': 'Biblioteca estándar; no hay descargas ni instalaciones adicionales.'}}
                   if manifest.get('extension') else {})}

    @router.get('')
    async def listing():
        try:
            await extensions.reconcile()
            store = open_store(home())
            rows = store.list() if store else []
            return {'apps': [public_entry(row) for row in rows],
                    **({'included': included.listing(store, [row['id'] for row in rows])} if included is not None else {})}
        except (PackageStoreError, OSError, sqlite3.Error, ValueError) as exc:
            return unavailable(exc, 'no se pudo leer la lista')

    @router.post('/inspect')
    async def inspect(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                return refuse(PackageError(f'El paquete supera {MAX_REQUEST_BYTES // 1024 // 1024} MB.'), 413)
            body.extend(chunk)
        kind = request.headers.get('content-type', '').split(';')[0].strip().lower()
        try:
            if kind == 'application/json':
                try:
                    payload = json.loads(bytes(body).decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise PackageError('La carpeta no se envió en el formato esperado.') from None
                files, ignored = read_folder(payload)
            elif kind in ('application/zip', 'application/x-zip-compressed', 'application/octet-stream'):
                files, ignored = read_zip(bytes(body))
            else:
                raise PackageError('Elige un archivo .zip o la carpeta de la app.')
            package = check_package(files, bundled_ids=bundled_ids, icon_names=icon_names, ignored=ignored)
            return reviewed(package)
        except PackageError as exc:
            return refuse(exc)
        except (PackageStoreError, OSError, sqlite3.Error) as exc:
            return unavailable(exc, 'no se pudo revisar un paquete')

    def reviewed(package: dict) -> dict:
        """The answer of a review: Core keeps the checked package until the person says yes."""
        store = open_store(home())
        current = store.get(package['manifest']['id']) if store else None
        package['expected'] = current['installation'] if current else None
        package['profile'] = str(Path(home()).resolve())
        return {'token': staging.put(package), 'app': summary(package, current)}

    @router.post('/inspect/{app_id}')
    def inspect_included(app_id: str):
        """Prepare a game that came with IRIS, to have it again. As with a file, only «Instalar» in
        the Windows dialog installs it: any app in Iris' page can send this request."""
        if included is None:
            raise HTTPException(404, 'Esta copia de IRIS no trae apps incluidas.')
        try:
            return reviewed(included.package(app_id))
        except PackageError as exc:
            return refuse(exc, 404 if exc.code == 'not_included' else 422)
        except (PackageStoreError, OSError, sqlite3.Error) as exc:
            return unavailable(exc, 'no se pudo preparar una app incluida')

    @router.post('/install')
    async def install(request: Request):
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            body = None
        token = body.get('token') if isinstance(body, dict) else None
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            return refuse(PackageError('Vuelve a elegir el archivo de la app.', 'expired'))
        expired = PackageError('La revisión caducó. Vuelve a elegir el archivo de la app.', 'expired')
        package = staging.peek(token)
        if package is None:
            return refuse(expired, 409)
        changed = PackageError('El perfil cambió. Vuelve a revisar la app en el perfil actual.', 'changed')
        if package['profile'] != str(Path(home()).resolve()):
            staging.take(token)
            return refuse(changed, 409)
        manifest, extension = package['manifest'], package['manifest'].get('extension') or {}
        # The text of the Windows dialog comes from the package Core checked. The request only
        # says whether the app is open in Iris, which adds a sentence written by Core.
        from core.install_confirmation import InstallRequest
        answer = await confirmation.ask(InstallRequest(
            name=manifest['name'], version=manifest['version'], update=package['expected'] is not None,
            python=bool(extension.get('python')), skill=bool(extension.get('skill')),
            app_open=isinstance(body, dict) and body.get('open') is True, included=package.get('source') == 'iris'))
        if answer != 'yes':
            message, code = _NOT_CONFIRMED.get(answer, _NOT_CONFIRMED['unavailable'])
            return refuse(PackageError(message, code), 409)
        package = staging.take(token)  # once: a second request for the same review finds nothing
        if package is None:
            return refuse(expired, 409)
        if package['profile'] != str(Path(home()).resolve()):
            return refuse(changed, 409)
        try:
            row = await extensions.install(package, expected=package['expected'])
        except PackageError as exc:
            return refuse(exc, 409)
        except (PackageStoreError, OSError, sqlite3.Error) as exc:
            return unavailable(exc, 'no se pudo instalar')
        warnings = row.pop('warnings', [])
        return {'installed': public_entry(row), **({'warnings': warnings} if warnings else {})}

    @router.delete('/{app_id}')
    async def uninstall(app_id: str, request: Request, keep_data: bool = True):
        if not re.fullmatch(r'[a-z][a-z0-9-]{1,31}', app_id):
            raise HTTPException(404, 'Esa app no está instalada desde la Store.')
        try:
            store = open_store(home())
            expected = request.headers.get('x-iris-app-installation')
            if expected is not None and not INSTALLATION.fullmatch(expected):
                return refuse(PackageError('Identidad de instalación no válida.'))
            row = store.get(app_id) if store and not keep_data else None
            if not keep_data and row is None:
                raise HTTPException(404, 'Esa app no está instalada desde la Store.')
            if row is not None and expected in (None, row['installation']):
                # Any app can send this request (audit 2026-12-20): erasing data needs the person.
                from core.install_confirmation import UninstallRequest
                answer = await confirmation.ask(UninstallRequest(name=row['manifest']['name'], version=row['version']))
                if answer != 'yes':
                    message, code = _NOT_ERASED.get(answer, _NOT_ERASED['unavailable'])
                    return refuse(PackageError(message, code), 409)
                expected = row['installation']  # only the app that the dialog named
            removed = await extensions.uninstall(app_id, keep_data=keep_data, expected=expected) if store else None
        except PackageError as exc:
            return refuse(exc, 409)
        except (PackageStoreError, OSError, sqlite3.Error) as exc:
            return unavailable(exc, 'no se pudo desinstalar')
        if removed is None:
            raise HTTPException(404, 'Esa app no está instalada desde la Store.')
        cleaned = True
        if forget_app is not None:
            try:
                cleaned = forget_app(Path(home()), app_id)
            except Exception:  # the app is gone; a leftover widget stays removable as «no disponible»
                cleaned = False
        warnings = removed.pop('warnings', [])
        return {'removed': removed, 'desktop_cleaned': cleaned, **({'warnings': warnings} if warnings else {})}

    @router.get('/starts')
    async def starts():
        try:
            return {'apps': await extensions.starts()}
        except (PackageStoreError, OSError, sqlite3.Error, ValueError) as exc:
            return unavailable(exc, 'no se pudo leer qué apps empiezan con IRIS')

    @router.put('/{app_id}/start')
    async def start_with_iris(app_id: str, request: Request):
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            body = None
        if not isinstance(body, dict) or set(body) != {'on'} or not isinstance(body['on'], bool):
            return refuse(PackageError('Elige si la app empieza con IRIS.'))
        try:
            changed = await extensions.set_start(app_id, body['on'])
        except (PackageStoreError, OSError, sqlite3.Error, ValueError) as exc:
            return unavailable(exc, 'no se pudo guardar si la app empieza con IRIS')
        if not changed:
            raise HTTPException(404, 'Esa app no está instalada o no ofrece empezar con IRIS.')
        return {'app': app_id, 'on': body['on']}

    @router.post('/{app_id}/call/{action}')
    async def call(app_id: str, action: str, request: Request):
        # Human UI calls use the same declared operations and validation. Hermes
        # goes through /api/app-actions and its Capability Center confirmations.
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 32768:
                return refuse(PackageError('Los argumentos superan 32 KiB.'), 413)
            body.extend(chunk)
        try:
            args = json.loads(body)
            installation = request.headers.get('x-iris-app-installation', '')
            if not INSTALLATION.fullmatch(installation):
                raise PackageError('Vuelve a abrir la app para usar sus funciones locales.')
            answer = await extensions.call(app_id, action, args, caller='ui', installation=installation)
            return answer
        except RecursionError:
            return refuse(PackageError('Los argumentos tienen demasiados niveles.'))
        except (ValueError, PackageError) as exc:
            return refuse(PackageError(str(exc)))

    @router.get('/files/{installation}/{path:path}')
    def content(installation: str, path: str):
        segments = path.split('/')
        extension = path.rsplit('.', 1)[-1] if '.' in path else ''
        if (not INSTALLATION.fullmatch(installation) or len(segments) > 3 or extension not in UI_EXTENSIONS
                or not all(UI_SEGMENT.fullmatch(segment) for segment in segments)):
            raise HTTPException(404, 'Archivo no disponible.')
        data = None
        for last in (False, True):
            try:
                store = open_store(home())
                data = served.file(store, installation, path) if store else None
                break
            except (PackageStoreError, OSError, sqlite3.Error) as exc:
                # An app cannot ask again for its own main.js: one passing failure must not leave
                # its window empty.
                if last:
                    return unavailable(exc, f'no se pudo servir {path}')
                logger.info('Almacén de apps: segundo intento para %s. %s', path, _cause(exc))
                time.sleep(0.05)
        if data is None:
            raise HTTPException(404, 'Archivo no disponible.')
        headers = {'X-Content-Type-Options': 'nosniff'}
        if extension == 'svg':
            headers['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        return Response(data, media_type=UI_EXTENSIONS[extension], headers=headers)

    return router
