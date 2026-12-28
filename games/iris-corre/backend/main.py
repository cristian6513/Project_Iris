"""Backend de Iris corre (SDK 2): solo guarda el récord local y el ajuste de sonido.

Estado en ``context.data_dir/corre.json``. Todas las acciones son de la ventana
(audience ``ui``). Solo biblioteca estándar.
"""
from __future__ import annotations

import json
import os
import pathlib
import tempfile

STATE_FILE = 'corre.json'
MAX_SCORE = 99_999_999
DEFAULT = {'v': 1, 'record': 0, 'partidas': 0, 'sonido': False}


def _path(context):
    return pathlib.Path(context.data_dir) / STATE_FILE


def _load(context):
    try:
        raw = json.loads(_path(context).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return dict(DEFAULT)
    if not isinstance(raw, dict):
        return dict(DEFAULT)
    st = dict(DEFAULT)
    rec, par = raw.get('record'), raw.get('partidas')
    if isinstance(rec, int) and not isinstance(rec, bool) and 0 <= rec <= MAX_SCORE:
        st['record'] = rec
    if isinstance(par, int) and not isinstance(par, bool) and 0 <= par <= MAX_SCORE:
        st['partidas'] = par
    if isinstance(raw.get('sonido'), bool):
        st['sonido'] = raw['sonido']
    return st


def _save(context, st):
    folder = pathlib.Path(context.data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix='.corre-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(st, fh)
        os.replace(tmp, folder / STATE_FILE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _public(st):
    return {'record': st['record'], 'partidas': st['partidas'], 'sonido': st['sonido']}


def _get_state(args, context):
    return _public(_load(context))


def _guardar_partida(args, context):
    puntos = args.get('puntos')
    if not isinstance(puntos, int) or isinstance(puntos, bool) or not 0 <= puntos <= MAX_SCORE:
        raise ValueError('puntos fuera de rango')
    st = _load(context)
    nuevo = puntos > st['record']
    if nuevo:
        st['record'] = puntos
    st['partidas'] = min(MAX_SCORE, st['partidas'] + 1)
    _save(context, st)
    return {**_public(st), 'nuevo_record': nuevo}


def _ajustes(args, context):
    sonido = args.get('sonido')
    if not isinstance(sonido, bool):
        raise ValueError('sonido debe ser booleano')
    st = _load(context)
    st['sonido'] = sonido
    _save(context, st)
    return _public(st)


# acción -> (argumentos declarados, función, escribe)
ACTIONS = {
    'get_state': ({}, _get_state, False),
    'guardar_partida': ({'puntos': 'integer'}, _guardar_partida, True),
    'ajustes': ({'sonido': 'boolean'}, _ajustes, True),
}


def handle(action, args, context):
    entry = ACTIONS.get(action)
    if entry is None:
        raise ValueError('acción desconocida')
    spec, fn, _writes = entry
    if not isinstance(args, dict) or set(args) != set(spec):
        raise ValueError('argumentos no válidos')
    return fn(args, context)
