"""Backend de Iris Chess (SDK 2).

Ajedrez completo en biblioteca estándar: reglas, rival integrado y estado
persistente en ``context.data_dir``. La ventana 3D y Hermes (vía skill) juegan
contra el mismo tablero. Sin red y sin dependencias.

Límites IRIS: listas ≤128 elementos, JSON ≤32 KiB, llamada ≤15 s.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import random
import sys
import tempfile
import time

_HERE = pathlib.Path(__file__).resolve().parent


def _load(name):
    path = _HERE / (name + '.py')
    spec = importlib.util.spec_from_file_location('iris_chess_' + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_chess = _load('chess')
sys.modules['chess'] = _chess
_ai = _load('ai')
Board = _chess.Board
START_FEN = _chess.START_FEN
choose_move = _ai.choose_move

STYLES_PIECES = ('iris', 'cristal', 'neon', 'facetas')
STYLES_BOARD = ('tema', 'madera', 'noche')
OPPONENTS = ('humano', 'iris', 'builtin')
SIDES = ('blancas', 'negras', 'aleatorio')
MAX_COMMENT = 280
# Cola de historial detallada en la respuesta (comentarios); el total va en ply + moves_san.
HISTORY_TAIL = 40
MAX_LIST = 128


def _now_ms():
    return int(time.time() * 1000)


def _atomic_write(path: pathlib.Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='chess-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=True, separators=(',', ':'))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            try:
                os.unlink(name)
            except OSError:
                pass


def _path(context):
    return pathlib.Path(context.data_dir) / 'estado.json'


def _default():
    return {
        'fen': START_FEN,
        'start_fen': START_FEN,
        'history': [],
        'pos_keys': [],
        'tags': {
            'Event': 'Iris Chess', 'Site': 'IRIS OS', 'Date': '????.??.??',
            'Round': '-', 'White': 'Persona', 'Black': 'Iris', 'Result': '*',
        },
        'opponent': 'builtin',
        'human_side': 'blancas',
        'difficulty': 3,
        'control': 'humano',
        'style_pieces': 'iris',
        'style_board': 'tema',
        'last_comment': '',
        'updated_ms': 0,
        # Identidad de la partida: sube con cada new_game y cada restart.
        'game_id': 1,
        # Reinicios con los mismos ajustes desde el último new_game.
        'restarts': 0,
        'restarted_ms': 0,
        'restarted_by': '',
        # Color que se rindió ('blancas' / 'negras'), o '' si nadie.
        'resigned': '',
    }


def _load_state(context) -> dict:
    path = _path(context)
    if not path.exists():
        return _default()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return _default()
    base = _default()
    base.update({k: data[k] for k in base if k in data})
    if not base.get('pos_keys') and base.get('history'):
        # Migración: reconstruir claves una vez.
        b = _board_from_history(base)
        base['pos_keys'] = list(b.fens)
        base['fen'] = b.fen()
    elif not base.get('pos_keys'):
        b = Board(base.get('fen') or START_FEN)
        base['pos_keys'] = list(b.fens)
    return base


def _save(context, state: dict):
    state['updated_ms'] = _now_ms()
    _atomic_write(_path(context), state)


def _board_from_history(state) -> Board:
    """Reconstruye rejugando (undo / migración / PGN)."""
    b = Board(state.get('start_fen') or START_FEN)
    b.tags = dict(state.get('tags') or b.tags)
    for h in state.get('history') or []:
        b.push_uci(h['uci'], h.get('comment') or '')
    return b


def _board_live(state) -> Board:
    """Posición actual desde FEN + claves de repetición (barato)."""
    b = Board(state.get('fen') or START_FEN)
    b.tags = dict(state.get('tags') or {})
    keys = state.get('pos_keys')
    if keys:
        b.fens = list(keys)
    b.history = [
        {'uci': h['uci'], 'san': h.get('san') or h['uci'], 'comment': h.get('comment') or '', 'by': h.get('by') or ''}
        for h in (state.get('history') or [])
    ]
    b.start_fen = state.get('start_fen') or START_FEN
    return b


def _status(state, b: Board) -> dict:
    """Estado de la partida contando con que alguien se haya rendido."""
    st = b.status()
    loser = state.get('resigned')
    if loser in ('blancas', 'negras') and not st['over']:
        result = '0-1' if loser == 'blancas' else '1-0'
        b.tags['Result'] = result
        st = {**st, 'over': True, 'result': result, 'reason': 'rendicion'}
    return st


def _side_to_play(state) -> str:
    b = _board_live(state)
    turn = 'blancas' if b.turn == 'w' else 'negras'
    human = state['human_side']
    if state['opponent'] == 'humano':
        return 'humano'
    if state['opponent'] == 'iris':
        if state['control'] == 'humano':
            return 'humano'
        return 'humano' if turn == human else 'ia'
    return 'humano' if turn == human else 'builtin'


def _moves_san_string(history) -> str:
    """Una sola cadena SAN numerada (no lista) para no romper el tope de 128."""
    parts = []
    for i, h in enumerate(history or []):
        san = h.get('san') or h.get('uci') or ''
        if i % 2 == 0:
            parts.append('%d.' % (i // 2 + 1))
        parts.append(san)
    return ' '.join(parts)


def _clip_list(items, limit=MAX_LIST):
    if len(items) > limit:
        return items[:limit]
    return items


def _public(state, include_legal=True):
    b = _board_live(state)
    st = _status(state, b)
    hist = state.get('history') or []
    ply = len(hist)
    moves_san = _moves_san_string(hist)
    if len(moves_san) > 8000:
        moves_san = moves_san[-8000:]

    # Cola corta de jugadas con comentarios (≤ HISTORY_TAIL ≪ 128).
    tail_src = hist[-HISTORY_TAIL:] if hist else []
    history_tail = _clip_list([
        {
            'uci': h['uci'],
            'san': h.get('san') or h['uci'],
            'comment': (h.get('comment') or '')[:MAX_COMMENT],
            'by': h.get('by') or '',
        }
        for h in tail_src
    ])

    legal_uci = ''
    legal_count = 0
    who = _side_to_play(state)
    if include_legal and not st['over']:
        legal = b.legal_moves(san=False)
        legal_count = len(legal)
        # No ofrecer legales de Iris: la persona no mueve sus piezas sin «Tomar el control».
        if state['opponent'] == 'iris' and state['control'] == 'ia' and who == 'ia':
            legal_uci = ''
        else:
            legal_uci = ' '.join(m['uci'] for m in legal)

    out = {
        'fen': b.fen(),
        'turn': b.turn,
        'status': {
            'over': st['over'],
            'result': st['result'],
            'reason': st['reason'],
            'check': st['check'],
            'to_move': st['to_move'],
            'legal_count': st['legal_count'],
        },
        # Listas acotadas; legales e historial largo van en cadenas.
        'legal_uci': legal_uci,
        'legal_count': legal_count,
        'history_tail': history_tail,
        'moves_san': moves_san,
        'ply': ply,
        'opponent': state['opponent'],
        'human_side': state['human_side'],
        'difficulty': state['difficulty'],
        'control': state['control'],
        'side_to_play': who,
        'style_pieces': state['style_pieces'],
        'style_board': state['style_board'],
        'last_comment': (state.get('last_comment') or '')[:MAX_COMMENT],
        'game_id': int(state.get('game_id') or 1),
        'restarts': int(state.get('restarts') or 0),
        'restarted_ms': int(state.get('restarted_ms') or 0),
        'restarted_by': str(state.get('restarted_by') or ''),
        'resigned': str(state.get('resigned') or ''),
        'check': st['check'],
        'ascii': b.ascii(),
        'tags': {
            'White': b.tags.get('White', ''),
            'Black': b.tags.get('Black', ''),
            'Result': b.tags.get('Result', '*'),
        },
    }
    # Compatibilidad suave: legal/history vacíos (nunca >128).
    out['legal'] = []
    out['history'] = history_tail
    return _fit(out)


def _fit(out):
    # Recortar cola si el JSON supera ~32 KiB (comentarios con muchos emojis).
    limit = 32000
    raw = json.dumps(out, ensure_ascii=True).encode('utf-8')  # medida de Core
    while len(raw) > limit and out['history_tail']:
        # Primero vaciar comentarios; luego soltar entradas viejas.
        trimmed = False
        for h in out['history_tail']:
            if h.get('comment'):
                h['comment'] = ''
                trimmed = True
                break
        if not trimmed:
            out['history_tail'].pop(0)
        out['history'] = out['history_tail']
        raw = json.dumps(out, ensure_ascii=True).encode('utf-8')  # medida de Core
    if len(raw) > limit and out.get('ascii'):
        out['ascii'] = ''
        raw = json.dumps(out, ensure_ascii=True).encode('utf-8')  # medida de Core
    if len(raw) > limit and len(out.get('moves_san') or '') > 500:
        out['moves_san'] = out['moves_san'][-500:]
    return out


def _sync_from_board(state, b: Board):
    state['history'] = [
        {
            'uci': h['uci'], 'san': h.get('san') or h['uci'],
            'comment': h.get('comment') or '', 'by': h.get('by') or '',
        }
        for h in b.history
    ]
    state['fen'] = b.fen()
    state['tags'] = dict(b.tags)
    state['pos_keys'] = list(b.fens)


def _apply_move(state, uci, comment, by):
    b = _board_live(state)
    if _status(state, b)['over']:
        return None, 'partida_terminada'
    try:
        entry = b.push_uci(uci, comment)
    except ValueError:
        return None, 'jugada_ilegal'
    entry['by'] = by
    # Asegurar by en history del board
    if b.history:
        b.history[-1]['by'] = by
        b.history[-1]['comment'] = (comment or '')[:MAX_COMMENT]
    _sync_from_board(state, b)
    if comment:
        state['last_comment'] = comment[:MAX_COMMENT]
    return entry, None


def _maybe_builtin(state):
    if state['opponent'] != 'builtin':
        return None
    if _side_to_play(state) != 'builtin':
        return None
    b = _board_live(state)
    if _status(state, b)['over']:
        return None
    choice = choose_move(b, state['difficulty'])
    if not choice:
        return None
    entry, err = _apply_move(state, choice['uci'], '', 'builtin')
    if err:
        return None
    entry['san'] = choice.get('san') or entry.get('san')
    if state['history']:
        state['history'][-1]['san'] = entry['san']
    return entry


def a_get_state(state, args, context):
    include_legal = bool(args['include_legal'])
    return _public(state, include_legal=include_legal)


def _player_names(opponent, human_side):
    rival = 'Iris' if opponent == 'iris' else ('Rival' if opponent == 'builtin' else 'Persona')
    if opponent == 'humano':
        return 'Blancas', 'Negras'
    white = 'Persona' if human_side == 'blancas' else rival
    black = 'Persona' if human_side == 'negras' else rival
    return white, black


def _start(state, context, opponent, human_side, difficulty, keep=None):
    """Partida nueva desde la posición inicial. `keep`: claves que se conservan."""
    kept = {k: state[k] for k in (keep or ()) if k in state}
    game_id = int(state.get('game_id') or 0) + 1
    state.clear()
    state.update(_default())
    state.update(kept)
    state['game_id'] = game_id
    state['opponent'] = opponent
    state['human_side'] = human_side
    state['difficulty'] = difficulty
    state['control'] = 'ia' if opponent == 'iris' else 'humano'
    state['tags']['White'], state['tags']['Black'] = _player_names(opponent, human_side)
    b0 = Board(START_FEN)
    state['pos_keys'] = list(b0.fens)
    state['fen'] = b0.fen()
    # Si el rival integrado abre (persona con negras), juega ya y se guarda.
    reply = _maybe_builtin(state)
    _save(context, state)
    out = _public(state)
    if reply:
        out['engine_move'] = {'uci': reply['uci'], 'san': reply['san']}
    return out


def a_new_game(state, args, context):
    opponent = args['opponent']
    side = args['side']
    difficulty = int(args['difficulty'])
    if opponent not in OPPONENTS:
        raise ValueError('opponent debe ser builtin, iris o humano')
    if side not in SIDES:
        raise ValueError('side debe ser blancas, negras o aleatorio')
    if not 1 <= difficulty <= 5:
        raise ValueError('difficulty va de 1 a 5')
    human_side = side
    if side == 'aleatorio':
        human_side = 'blancas' if random.random() < 0.5 else 'negras'
    return _start(state, context, opponent, human_side, difficulty)


def a_restart(state, args, context):
    """«Reiniciar partida» de la ventana: mismos rival, color, nivel y estilos."""
    opponent = state.get('opponent') if state.get('opponent') in OPPONENTS else 'builtin'
    human_side = state.get('human_side') if state.get('human_side') in ('blancas', 'negras') else 'blancas'
    try:
        difficulty = min(5, max(1, int(state.get('difficulty') or 3)))
    except (TypeError, ValueError):
        difficulty = 3
    restarts = int(state.get('restarts') or 0) + 1
    out_state = state
    _start(out_state, context, opponent, human_side, difficulty,
           keep=('style_pieces', 'style_board'))
    out_state['restarts'] = restarts
    out_state['restarted_ms'] = _now_ms()
    out_state['restarted_by'] = _caller(context) or 'ui'
    _save(context, out_state)
    out = _public(out_state)
    if out_state.get('history'):
        last = out_state['history'][-1]
        out['engine_move'] = {'uci': last['uci'], 'san': last.get('san') or last['uci']}
    out['restarted'] = True
    return out


def _caller(context):
    """Origen que asigna Core: 'ui' (ventana/widget) o 'iris'. None en un Iris
    sin la ampliación del 28 de octubre (QA15–QA17), que no lo envía."""
    caller = getattr(context, 'caller', None)
    return caller if caller in ('ui', 'iris') else None


# Con origen conocido, `by` debe coincidir con quien llama de verdad: Iris no
# puede jugar como persona (saltándose el control) ni la ventana como Iris.
BY_FOR_CALLER = {'iris': 'ia', 'ui': 'humano'}


def a_move(state, args, context):
    uci = str(args['uci']).strip().lower()
    comment = str(args['comment'])[:MAX_COMMENT]
    by = str(args['by'])
    if by not in ('humano', 'ia', 'builtin'):
        raise ValueError('by debe ser "ia" en las jugadas de Iris')
    caller = _caller(context)
    if caller is not None and by != BY_FOR_CALLER[caller]:
        return {
            'ok': False, 'error': 'origen_no_coincide',
            'message': ('Las jugadas de Iris van con by="ia".' if caller == 'iris'
                        else 'La ventana solo juega por la persona (by="humano").'),
            **_public(state, include_legal=True),
        }
    who = _side_to_play(state)
    if by == 'ia' and state['control'] != 'ia':
        return {
            'ok': False, 'error': 'humano_jugando',
            'message': 'La persona tiene el control.',
            **_public(state, include_legal=True),
        }
    if by == 'ia' and who != 'ia':
        return {
            'ok': False, 'error': 'no_es_turno_ia',
            'message': 'No le toca a Iris.',
            **_public(state, include_legal=True),
        }
    # Con control=ia, la persona no puede mover las piezas de Iris (solo «Tomar el control»).
    if by == 'humano' and state['opponent'] == 'iris' and state['control'] == 'ia' and who == 'ia':
        return {
            'ok': False, 'error': 'turno_iris',
            'message': 'Es el turno de Iris. Pulsa «Tomar el control» si quieres mover tú.',
            **_public(state, include_legal=True),
        }
    # Jugada humana en su propio turno mantiene control=ia; otros casos → humano.
    if by == 'humano' and not (state['opponent'] == 'iris' and state['control'] == 'ia'):
        state['control'] = 'humano'

    entry, err = _apply_move(state, uci, comment, by)
    if err:
        return {'ok': False, 'error': err, 'message': 'No se pudo jugar esa jugada.', **_public(state)}

    # Guardar YA la jugada humana (si el motor se pasa de 15 s no se pierde).
    _save(context, state)

    engine_move = _maybe_builtin(state)
    if engine_move:
        _save(context, state)

    out = _public(state)
    out['ok'] = True
    out['played'] = {
        'uci': entry['uci'], 'san': entry.get('san') or entry['uci'],
        'comment': entry.get('comment') or '', 'by': by,
    }
    if engine_move:
        out['engine_move'] = {'uci': engine_move['uci'], 'san': engine_move.get('san') or engine_move['uci']}
    return out


def a_resign(state, args, context):
    """«Me rindo» de la ventana: pierde la persona. Entre dos personas, quien tiene el turno."""
    if not state['history']:
        return {'ok': False, 'error': 'sin_empezar', 'message': 'La partida no ha empezado.', **_public(state)}
    b = _board_live(state)
    if _status(state, b)['over']:
        return {'ok': False, 'error': 'partida_terminada', 'message': 'La partida ya terminó.', **_public(state)}
    turn = 'blancas' if b.turn == 'w' else 'negras'
    state['resigned'] = turn if state['opponent'] == 'humano' else state['human_side']
    _save(context, state)
    return {'ok': True, **_public(state)}


def a_undo(state, args, context):
    plies = int(args['plies'])
    if not 1 <= plies <= 4:
        raise ValueError('plies fuera de rango')
    if state.get('resigned'):
        # Lo último que pasó fue rendirse: se deshace eso y no una jugada.
        state['resigned'] = ''
        _save(context, state)
        return {'ok': True, **_public(state)}
    if len(state['history']) < 1:
        return {'ok': False, 'error': 'nada_que_deshacer', 'message': 'No hay jugadas.', **_public(state)}

    # Deshacer al menos `plies`, y si el rival es máquina seguir hasta turno humano.
    take = min(plies, len(state['history']))
    state['history'] = state['history'][:-take]
    state['control'] = 'humano'
    state['last_comment'] = ''

    def _rebuild():
        b = _board_from_history(state)
        _sync_from_board(state, b)

    _rebuild()

    if state['opponent'] in ('builtin', 'iris'):
        # Hasta 4 plies: volver al turno de la persona.
        guard = 0
        while guard < 4 and state['history']:
            who = _side_to_play(state)
            if who in ('humano',):
                break
            if state['opponent'] == 'iris' and who == 'ia':
                # Tras deshacer no queremos dejar el turno de Iris sin control.
                break
            if who == 'builtin':
                state['history'] = state['history'][:-1]
                _rebuild()
                guard += 1
                continue
            break

    # Si juegas negras y el tablero quedó vacío, el rival debe abrir de nuevo.
    if state['opponent'] == 'builtin' and _side_to_play(state) == 'builtin':
        _maybe_builtin(state)

    _save(context, state)
    return {'ok': True, **_public(state)}


def a_set_control(state, args, context):
    mode = args['mode']
    if mode not in ('humano', 'ia'):
        raise ValueError('mode inválido')
    state['control'] = mode
    _save(context, state)
    return {'ok': True, 'control': mode, **_public(state)}


def a_set_style(state, args, context):
    pieces = args['pieces']
    board = args['board']
    if pieces not in STYLES_PIECES:
        raise ValueError('pieces inválido')
    if board not in STYLES_BOARD:
        raise ValueError('board inválido')
    state['style_pieces'] = pieces
    state['style_board'] = board
    _save(context, state)
    return {'ok': True, 'style_pieces': pieces, 'style_board': board}


def a_export_pgn(state, args, context):
    b = _board_from_history(state)
    st = _status(state, b)  # fija tags['Result'] (1-0 / 0-1 / 1/2-1/2 / *)
    pgn = b.pgn()
    if len(pgn) > 8000:
        pgn = pgn[:8000]
    return {'pgn': pgn, 'result': st['result'], 'ply': len(state['history'])}


def a_hint(state, args, context):
    b = _board_live(state)
    if _status(state, b)['over']:
        return {'ok': False, 'error': 'partida_terminada', 'message': 'La partida ya terminó.'}
    choice = choose_move(b, max(1, min(3, int(state['difficulty']))), budget_s=1.5)
    if not choice:
        return {'ok': False, 'error': 'sin_jugadas', 'message': 'No hay jugadas.'}
    return {'ok': True, 'uci': choice['uci'], 'san': choice['san'], 'score': choice['score']}


ACTIONS = {
    'get_state': ({'include_legal': 'boolean'}, a_get_state, False),
    'move': ({'uci': 'string', 'comment': 'string', 'by': 'string'}, a_move, True),
    'new_game': ({'opponent': 'string', 'side': 'string', 'difficulty': 'integer'}, a_new_game, True),
    'restart': ({}, a_restart, True),
    'resign': ({}, a_resign, True),
    'undo': ({'plies': 'integer'}, a_undo, True),
    'set_control': ({'mode': 'string'}, a_set_control, True),
    'set_style': ({'pieces': 'string', 'board': 'string'}, a_set_style, True),
    'export_pgn': ({}, a_export_pgn, False),
    'hint': ({}, a_hint, False),
}


def _handle(action, args, context):
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError('Unknown action')
    _spec, fn, _writes = ACTIONS[action]
    state = _load_state(context)
    out = fn(state, args, context)
    return _for_iris(out, state, args) if _caller(context) == 'iris' else out


def _for_iris(out, state, args):
    """Lo que solo necesita Iris: sus jugadas legales cuando le toca (a la ventana se le
    ocultan para que la persona no mueva sus piezas) y contra quién es la partida."""
    if not isinstance(out, dict) or 'side_to_play' not in out:
        return out
    if out['side_to_play'] == 'ia' and not out['status']['over'] and args.get('include_legal', True):
        out['legal_uci'] = ' '.join(m['uci'] for m in _board_live(state).legal_moves(san=False))
    if state['opponent'] != 'iris':
        rival = 'el rival del juego' if state['opponent'] == 'builtin' else 'otra persona'
        out['nota'] = ('Esta partida NO es contra ti: la persona juega contra %s. Para jugar tú hace falta '
                       'new_game con opponent "iris"%s.' % (rival, '' if out['ply'] == 0 else
                                                           ' (borra esta partida: pregúntale antes)'))
    elif state['control'] == 'humano':
        out['nota'] = 'La persona tomó el control de tus piezas. Solo ella puede devolvértelo, con «Dejar jugar a Iris».'
    return _fit(out)


def handle(action, args, context):
    """A Iris una excepción le llega como «ValueError» a secas, sin el motivo: se lo
    devuelvo en palabras para que corrija la llamada. La ventana sigue recibiendo el error."""
    try:
        return _handle(action, args, context)
    except ValueError as err:
        if getattr(context, 'caller', None) != 'iris':
            raise
        return {'ok': False, 'error': 'argumentos',
                'message': ('%s: %s. Revisa esa acción en la guía de la app.' % (action, err))[:400]}
