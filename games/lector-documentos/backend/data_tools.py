"""Local UI-only transfers. No network, pickle, eval, credentials or document handles."""
import base64
import json
import math
import os
from pathlib import Path
import re
import secrets
import tempfile
import time

MAX_BYTES = 8 * 1024 * 1024
CHUNK = 4096
SCHEMA = 'iris.app-backup/v1'


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def loads(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError('El archivo tiene claves repetidas.')
            result[k] = v
        return result
    value = json.loads(raw, object_pairs_hook=pairs,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Número no válido.')))
    def check(v, depth=0):
        if depth > 32:
            raise ValueError('El archivo tiene demasiados niveles.')
        if isinstance(v, dict):
            for item in v.values():
                check(item, depth + 1)
        elif isinstance(v, list):
            for item in v:
                check(item, depth + 1)
        elif isinstance(v, (int, float)) and (not math.isfinite(v) or abs(v) > 1e15):
            raise ValueError('Número fuera de rango.')
    check(value)
    return value


def atomic(path, raw):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.iris-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw if isinstance(raw, bytes) else raw.encode('utf-8'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def allowed(name, main):
    return name in (main, 'extras.json') or bool(re.fullmatch(r'textos/[A-Za-z0-9_-]{1,64}\.json', name))


def current(root, main):
    files = {}
    candidates = [root / main, root / 'extras.json']
    if (root / 'textos').exists():
        candidates += sorted((root / 'textos').glob('*.json'))
    for path in candidates:
        name = path.relative_to(root).as_posix()
        if allowed(name, main) and path.is_file():
            files[name] = loads(path.read_bytes())
    return files


def recover(root, main):
    root = Path(root)
    journal = root / '.iris-restore-journal.json'
    if not journal.exists():
        return
    old = loads(journal.read_bytes())
    _replace(root, main, old)
    journal.unlink()


def _replace(root, main, files):
    for name in files:
        if not allowed(name, main):
            raise ValueError('Ruta no permitida.')
    for name in current(root, main):
        if name not in files:
            (root / name).unlink(missing_ok=True)
    for name, value in files.items():
        atomic(root / name, dumps(value))


def transaction(root, main, files):
    """Rollback on exception and on next request after a process interruption."""
    root = Path(root)
    old = current(root, main)
    journal = root / '.iris-restore-journal.json'
    atomic(journal, dumps(old))
    try:
        _replace(root, main, files)
    except BaseException:
        _replace(root, main, old)
        raise
    else:
        journal.unlink()


def extras(context):
    p = Path(context.data_dir) / 'extras.json'
    try:
        value = loads(p.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save_extras(context, value):
    atomic(Path(context.data_dir) / 'extras.json', dumps(value))


def transfer_path(root, token):
    if not isinstance(token, str) or not re.fullmatch('[a-f0-9]{32}', token):
        raise ValueError('Transferencia no válida.')
    return root / '.iris-transfers' / token


def clean_transfers(root):
    folder = root / '.iris-transfers'
    folder.mkdir(parents=True, exist_ok=True)
    for p in folder.iterdir():
        if re.fullmatch('[a-f0-9]{32}', p.name) and p.is_file() and time.time() - p.stat().st_mtime > 3600:
            p.unlink(missing_ok=True)
    if len(list(folder.iterdir())) >= 12:
        raise ValueError('Hay varias transferencias abiertas. Ciérralas o espera una hora.')


def validate_backup(value, app_id, api):
    if not isinstance(value, dict) or value.get('schema') != SCHEMA or value.get('app') != app_id:
        raise ValueError('Esta copia pertenece a otra app o usa un formato desconocido.')
    files = value.get('files')
    if not isinstance(files, dict) or not 1 <= len(files) <= 64 or api['FILE_NAME'] not in files:
        raise ValueError('La copia no contiene el estado de la app.')
    for name, content in files.items():
        if not allowed(name, api['FILE_NAME']) or not isinstance(content, dict):
            raise ValueError('La copia contiene un archivo no permitido.')
    state = files[api['FILE_NAME']]
    required = ('coins', 'plots', 'seeds') if app_id == 'huerto-de-iris' else (
        ('tarjetas', 'rondas', 'racha') if app_id == 'aprende-con-iris' else ('recientes', 'ajustes', 'textos'))
    defaults = api['_default']()
    if any(k not in state or type(state[k]) is not type(defaults[k]) for k in required):
        raise ValueError('El estado de la copia está incompleto.')
    if state.get('version', 1) != 1:
        raise ValueError('La copia requiere otra versión de la app.')
    # Use the app's migration/default rules, never deserialize executable objects.
    files[api['FILE_NAME']] = api['_sanitize'](state)
    return files


def handle(command, data, context, api, app_id, custom=None):
    if getattr(context, 'caller', None) != 'ui':
        return {'ok': False, 'error': 'solo_ventana', 'message': 'Esta acción solo se puede hacer desde la ventana.'}
    root = Path(context.data_dir)
    root.mkdir(parents=True, exist_ok=True)
    try:
        if command == 'snapshot':
            clean_transfers(root)
            files = current(root, api['FILE_NAME'])
            files.setdefault(api['FILE_NAME'], api['_default']())
            value = {'schema': SCHEMA, 'app': app_id, 'version': '0.3.2',
                     'created': int(time.time()), 'files': files}
            raw = dumps(value).encode('utf-8')
            if len(raw) > MAX_BYTES:
                raise ValueError('La copia supera el límite de 8 MiB.')
            token = secrets.token_hex(16)
            atomic(transfer_path(root, token), raw)
            return {'ok': True, 'token': token, 'size': len(raw)}
        if command == 'begin':
            size = data.get('size')
            if type(size) is not int or not 0 < size <= MAX_BYTES:
                raise ValueError('Elige un JSON de hasta 8 MiB.')
            clean_transfers(root)
            token = secrets.token_hex(16)
            atomic(transfer_path(root, token), b'')
            return {'ok': True, 'token': token}
        if command in ('read', 'append', 'preview', 'restore', 'import_deck', 'discard'):
            path = transfer_path(root, data.get('token'))
            if command == 'discard':
                path.unlink(missing_ok=True)
                return {'ok': True}
            if not path.is_file():
                raise ValueError('La transferencia caducó. Vuelve a elegir el archivo.')
            if command == 'read':
                offset = data.get('offset')
                if type(offset) is not int or not 0 <= offset <= path.stat().st_size:
                    raise ValueError('Posición no válida.')
                with path.open('rb') as f:
                    f.seek(offset)
                    part = f.read(CHUNK)
                return {'ok': True, 'chunk': base64.b64encode(part).decode('ascii')}
            if command == 'append':
                part = data.get('chunk')
                if not isinstance(part, str) or len(part) > 6000:
                    raise ValueError('Parte demasiado grande.')
                raw = base64.b64decode(part, validate=True)
                if data.get('offset') != path.stat().st_size or len(raw) > CHUNK or path.stat().st_size + len(raw) > MAX_BYTES:
                    raise ValueError('Transferencia incompleta o demasiado grande.')
                with path.open('ab') as f:
                    f.write(raw)
                return {'ok': True}
            value = loads(path.read_bytes())
            if command == 'import_deck':
                if custom is None:
                    raise ValueError('Esta app no admite mazos.')
                result = custom(command, value, context, api)
                path.unlink(missing_ok=True)
                return result
            files = validate_backup(value, app_id, api)
            if command == 'preview':
                return {'ok': True, 'count': len(files), 'created': value.get('created', 0)}
            # An extra local recovery copy is deliberately excluded from future exports.
            atomic(root / '.iris-before-restore.json', dumps(current(root, api['FILE_NAME'])))
            out = {'ok': True, 'message': 'Copia restaurada. Ya puedes continuar.'}
            state = files[api['FILE_NAME']]
            if app_id == 'huerto-de-iris':
                state['notice_plots'] = list(range(1, 7))
                notices = api['_plan_notices'](state, range(6), context, api['_now_ms']())
                out['iris_notices'] = notices
            elif app_id == 'aprende-con-iris':
                state['aviso'] = {'at': -1, 'text': ''}
                out['iris_notices'] = api['_plan_notice'](state, api['_now_ms']())
            transaction(root, api['FILE_NAME'], files)
            path.unlink(missing_ok=True)
            return out
        if custom:
            return custom(command, data, context, api)
        raise ValueError('Acción de datos desconocida.')
    except (ValueError, OSError, TypeError, RecursionError, OverflowError) as e:
        return {'ok': False, 'message': str(e)[:180] or 'No se pudo leer la copia.'}
