"""Backend de Huerto de Iris (SDK 2).

Un huerto tranquilo de 6 parcelas. El crecimiento se calcula con las fechas
guardadas, así que avanza aunque la ventana (o Iris) esté cerrada. Iris no
actúa sola: solo usa estas operaciones durante una conversación.

Solo biblioteca estándar. Estado en ``context.data_dir/huerto.json``.
Límites IRIS: JSON <= 32 KiB, listas <= 128, 64 claves, textos <= 8192, 15 s.
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import tempfile
import time

PLOTS = 6
FILE_NAME = 'huerto.json'
STATE_VERSION = 1

# Cultivos propios del huerto (nombres y dibujos originales).
CROPS = {
    'chispa': {'name': 'Chispa de rocío', 'grow_s': 120, 'seed': 4, 'sell': 7},
    'lunabaya': {'name': 'Lunabaya', 'grow_s': 600, 'seed': 10, 'sell': 18},
    'nubecilla': {'name': 'Nubecilla', 'grow_s': 2400, 'seed': 22, 'sell': 40},
    'campanilla': {'name': 'Campanilla estelar', 'grow_s': 7200, 'seed': 45, 'sell': 85},
    'azucena': {'name': 'Azucena solar', 'grow_s': 1800, 'seed': 16, 'sell': 28},
    'aurora': {'name': 'Helecho aurora', 'grow_s': 5400, 'seed': 35, 'sell': 65},
    'cristalina': {'name': 'Cristalina', 'grow_s': 21600, 'seed': 90, 'sell': 190},
}
CROP_ORDER = ('chispa', 'lunabaya', 'azucena', 'nubecilla', 'aurora', 'campanilla', 'cristalina')

# Mejoras de automatización: se pagan con cosechas de la cesta.
UPGRADES = {
    'aspersor': {
        'name': 'Lluvia de bolsillo',
        'text': 'Cada siembra nueva nace regada y las plantas que crecen reciben agua.',
        'cost': {'chispa': 5, 'lunabaya': 2}, 'requires': '',
    },
    'cesta': {
        'name': 'Cesta paciente',
        'text': 'Lo que madura se recoge solo y va a tu cesta, aunque no estés.',
        'cost': {'lunabaya': 6, 'nubecilla': 2}, 'requires': '',
    },
    'semillero': {
        'name': 'Semillero que recuerda',
        'text': 'Después de recoger solo, vuelve a sembrar lo mismo si te quedan semillas.',
        'cost': {'nubecilla': 3, 'campanilla': 2}, 'requires': 'cesta',
    },
}
UPGRADE_ORDER = ('aspersor', 'cesta', 'semillero')

WATER_FACTOR = 0.75        # regar: queda el 75 % del tiempo restante
IRIS_FACTOR = 0.85         # cuidado diario de Iris: queda el 85 %
IRIS_GIFT = ('lunabaya', 2)
START_COINS = 30
START_SEEDS = {'chispa': 3}
MAX_NOTE = 200
MAX_NOTES = 5
MAX_AMOUNT = 999
MAX_AUTO_STEPS = 600       # tope de ciclos automáticos por llamada
# Avisos «ya maduró» solo para cultivos de 30 min o más (Nubecilla, Campanilla,
# Cristalina): IRIS admite 30 avisos nuevos por hora y app, y los rápidos ya se
# están mirando. Ver README, «Avisos».
NOTICE_MIN_S = 30 * 60
STAGES = ('semilla', 'brote', 'creciendo', 'casi', 'lista')

BY_VALUES = ('persona', 'iris')
BY_FOR_CALLER = {'ui': 'persona', 'iris': 'iris'}


# ---------------------------------------------------------------- utilidades

def _now_ms():
    return int(time.time() * 1000)


def _day(now_ms):
    return time.strftime('%Y-%m-%d', time.localtime(now_ms / 1000))


def _clean_text(text, limit):
    text = ''.join(ch if ch >= ' ' or ch == '\n' else ' ' for ch in str(text))
    text = ' '.join(text.split())
    return text[:limit]


def _atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='huerto-', suffix='.tmp', dir=path.parent)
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
    return pathlib.Path(context.data_dir) / FILE_NAME


def _empty_plot():
    return {'crop': '', 'planted_ms': 0, 'ready_ms': 0, 'watered': False, 'iris': False}


def _default():
    return {
        'version': STATE_VERSION,
        'coins': START_COINS,
        'seeds': {c: START_SEEDS.get(c, 0) for c in CROP_ORDER},
        'basket': {c: 0 for c in CROP_ORDER},
        'plots': [_empty_plot() for _ in range(PLOTS)],
        'upgrades': {u: False for u in UPGRADE_ORDER},
        'harvested': {c: 0 for c in CROP_ORDER},
        'auto': {c: 0 for c in CROP_ORDER},
        'iris_day': '',
        'iris_helps': 0,
        'notes': [],
        'notice_plots': [],    # parcelas (1–6) con un aviso pedido a Core
        'updated_ms': 0,
    }


MAX_MS = 10 ** 15          # fechas en milisegundos (año ~33 658)


def _int(v, default=0, lo=0, hi=10 ** 9):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return max(lo, min(hi, int(v)))


def _sanitize(data):
    """Carga tolerante: lo que no tenga sentido vuelve al valor por defecto."""
    base = _default()
    if not isinstance(data, dict):
        return base
    base['coins'] = _int(data.get('coins'), START_COINS)
    for key in ('seeds', 'basket', 'harvested', 'auto'):
        src = data.get(key) if isinstance(data.get(key), dict) else {}
        base[key] = {c: _int(src.get(c), base[key][c]) for c in CROP_ORDER}
    ups = data.get('upgrades') if isinstance(data.get('upgrades'), dict) else {}
    base['upgrades'] = {u: ups.get(u) is True for u in UPGRADE_ORDER}
    plots = data.get('plots') if isinstance(data.get('plots'), list) else []
    for i in range(PLOTS):
        p = plots[i] if i < len(plots) and isinstance(plots[i], dict) else {}
        crop = p.get('crop') if p.get('crop') in CROPS else ''
        if crop:
            planted = _int(p.get('planted_ms'), hi=MAX_MS)
            ready = _int(p.get('ready_ms'), hi=MAX_MS)
            if ready <= planted:
                ready = planted + CROPS[crop]['grow_s'] * 1000
            base['plots'][i] = {'crop': crop, 'planted_ms': planted, 'ready_ms': ready,
                                'watered': p.get('watered') is True, 'iris': p.get('iris') is True}
    base['iris_day'] = data.get('iris_day') if isinstance(data.get('iris_day'), str) else ''
    base['iris_helps'] = _int(data.get('iris_helps'))
    notes = data.get('notes') if isinstance(data.get('notes'), list) else []
    clean = []
    for n in notes[-MAX_NOTES:]:
        if isinstance(n, dict) and isinstance(n.get('text'), str) and n.get('kind') in ('cuidado', 'sugerencia'):
            clean.append({'text': _clean_text(n['text'], MAX_NOTE), 'kind': n['kind'], 'at_ms': _int(n.get('at_ms'), hi=MAX_MS)})
    base['notes'] = clean
    base['updated_ms'] = _int(data.get('updated_ms'), hi=MAX_MS)
    np = data.get('notice_plots')
    if isinstance(np, list):
        base['notice_plots'] = sorted({n for n in np if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= PLOTS})
    else:
        # Estado de 0.1.0: cualquier parcela sembrada pudo tener aviso; se cancela si hace falta.
        base['notice_plots'] = [i + 1 for i, q in enumerate(base['plots']) if q['crop']]
    return base


def _load_state(context):
    path = _path(context)
    if not path.exists():
        return _default()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return _default()
    return _sanitize(data)


def _save(context, state, now_ms):
    state['updated_ms'] = now_ms
    _atomic_write(_path(context), state)


def _caller(context):
    """'ui' o 'iris' según Core; None en un Iris sin la ampliación (QA15–QA17)."""
    caller = getattr(context, 'caller', None)
    return caller if caller in ('ui', 'iris') else None


# ------------------------------------------------------------- crecimiento

def _advance(state, now_ms):
    """Aplica la cesta y el semillero hasta `now_ms`. Determinista: no hace
    falta guardar en una lectura, el resultado es el mismo la próxima vez."""
    if not state['upgrades']['cesta']:
        return
    steps = 0
    for i, p in enumerate(state['plots']):
        while p['crop'] and p['ready_ms'] <= now_ms and steps < MAX_AUTO_STEPS:
            steps += 1
            crop = p['crop']
            ready = p['ready_ms']
            state['basket'][crop] += 1
            state['harvested'][crop] += 1
            state['auto'][crop] += 1
            if state['upgrades']['semillero'] and state['seeds'][crop] > 0:
                state['seeds'][crop] -= 1
                grow = CROPS[crop]['grow_s'] * 1000
                if state['upgrades']['aspersor']:
                    grow = int(grow * WATER_FACTOR)
                state['plots'][i] = p = {'crop': crop, 'planted_ms': ready, 'ready_ms': ready + grow,
                                         'watered': state['upgrades']['aspersor'], 'iris': False}
            else:
                state['plots'][i] = p = _empty_plot()


def _stage(p, now_ms):
    if not p['crop']:
        return -1, 0.0
    total = max(1, p['ready_ms'] - p['planted_ms'])
    prog = max(0.0, min(1.0, (now_ms - p['planted_ms']) / total))
    if now_ms >= p['ready_ms']:
        return 4, 1.0
    if prog < 0.15:
        return 0, prog
    if prog < 0.45:
        return 1, prog
    if prog < 0.8:
        return 2, prog
    return 3, prog


def _ready(p, now_ms):
    return bool(p['crop']) and now_ms >= p['ready_ms']


def notice_wanted(crop):
    """¿Este cultivo lleva aviso «ya maduró»? Solo los de 30 min o más."""
    return bool(crop) and CROPS[crop]['grow_s'] >= NOTICE_MIN_S


def _plan_notices(state, indexes, context, now_ms):
    """Decide qué avisos pedir a Core y anota en el estado qué parcelas los tienen.

    - Cultivo de 30 min o más, sin madurar y sin Cesta paciente: se programa
      (o se mueve, con la misma clave).
    - Si no, y esa parcela tenía aviso: se cancela. Si no tenía, no se pide nada,
      para no gastar la cuota de avisos de IRIS.
    Sin `context.caller` (Iris anterior a la ampliación) no se pide nada."""
    if _caller(context) is None or not indexes:
        return []
    have = set(state['notice_plots'])
    out = []
    for i in sorted(set(indexes)):
        p = state['plots'][i]
        key = 'parcela_%d' % (i + 1)
        if notice_wanted(p['crop']) and not state['upgrades']['cesta'] and p['ready_ms'] > now_ms:
            out.append({
                'title': 'Huerto de Iris',
                'text': '%s de la parcela %d ya maduró. ¡Puedes cosecharla!' % (CROPS[p['crop']]['name'], i + 1),
                'at': int(math.ceil(p['ready_ms'] / 1000)),
                'key': key,
            })
            have.add(i + 1)
        elif i + 1 in have:
            out.append({'key': key, 'cancel': True})
            have.discard(i + 1)
    state['notice_plots'] = sorted(have)
    return out[:8]


# ------------------------------------------------------------------ salida

def _public(state, now_ms):
    plots = []
    for i, p in enumerate(state['plots']):
        stage, prog = _stage(p, now_ms)
        plots.append({
            'plot': i + 1,
            'crop': p['crop'],
            'stage': STAGES[stage] if stage >= 0 else 'vacia',
            'progress': round(prog, 3),
            'ready': _ready(p, now_ms),
            'ready_at_ms': p['ready_ms'] if p['crop'] else 0,
            'remaining_s': max(0, int(math.ceil((p['ready_ms'] - now_ms) / 1000))) if p['crop'] else 0,
            'watered': p['watered'],
            'iris': p['iris'],
            # Aviso «ya maduró» pedido a IRIS para esta parcela (la ventana comprueba
            # con scheduledNotices() que IRIS lo aceptó).
            'notice': (i + 1 in state['notice_plots'] and notice_wanted(p['crop'])
                       and not state['upgrades']['cesta'] and not _ready(p, now_ms)),
        })
    today = _day(now_ms)
    return {
        'now_ms': now_ms,
        'coins': state['coins'],
        'plots': plots,
        'seeds': dict(state['seeds']),
        'basket': dict(state['basket']),
        'upgrades': dict(state['upgrades']),
        'harvested': dict(state['harvested']),
        'auto_collected': dict(state['auto']),
        'iris': {
            'care_available': state['iris_day'] != today,
            'helps': state['iris_helps'],
            'notes': [dict(n) for n in state['notes']],
        },
        'crops': [dict({'id': c, 'notice': notice_wanted(c)}, **CROPS[c]) for c in CROP_ORDER],
        'upgrade_catalog': [
            {'id': u, 'name': UPGRADES[u]['name'], 'text': UPGRADES[u]['text'],
             'cost': dict(UPGRADES[u]['cost']), 'requires': UPGRADES[u]['requires']}
            for u in UPGRADE_ORDER
        ],
        'ready_count': sum(1 for x in plots if x['ready']),
        'growing_count': sum(1 for x in plots if x['crop'] and not x['ready']),
        'empty_count': sum(1 for x in plots if not x['crop']),
    }


def _fail(state, now_ms, code, message):
    out = _public(state, now_ms)
    out.update({'ok': False, 'error': code, 'message': message})
    return out


def _done(state, now_ms, context, message, extra=None, notices=()):
    planned = _plan_notices(state, notices, context, now_ms)
    _save(context, state, now_ms)
    out = _public(state, now_ms)
    out.update({'ok': True, 'message': message, 'goals': _goal_view(state, context)})
    if extra:
        out.update(extra)
    if planned:
        out['iris_notices'] = planned
    return out


def _check_by(state, now_ms, args, context):
    by = str(args['by'])
    if by not in BY_VALUES:
        raise ValueError('by debe ser "iris" en lo que hace Iris')
    caller = _caller(context)
    if caller is not None and by != BY_FOR_CALLER[caller]:
        return by, _fail(state, now_ms, 'origen_no_coincide',
                         'Iris usa by="iris".' if caller == 'iris' else 'La ventana usa by="persona".')
    return by, None


def _plot_index(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('plot inválido')
    return value


def _clear_auto_if_person(state, context):
    if _caller(context) == 'ui':
        state['auto'] = {c: 0 for c in CROP_ORDER}


# ----------------------------------------------------------------- acciones

def a_get_state(state, args, context, now_ms):
    out = _public(state, now_ms)
    out['ok'] = True
    out['goals'] = _goal_view(state, context)
    return out


def a_plant(state, args, context, now_ms):
    by, bad = _check_by(state, now_ms, args, context)
    if bad:
        return bad
    n = _plot_index(args['plot'])
    crop = str(args['crop'])
    if not 1 <= n <= PLOTS:
        return _fail(state, now_ms, 'parcela_invalida', 'Las parcelas van del 1 al 6.')
    if crop not in CROPS:
        return _fail(state, now_ms, 'cultivo_desconocido', 'Cultivos: ' + ', '.join(CROP_ORDER) + '.')
    p = state['plots'][n - 1]
    if p['crop']:
        return _fail(state, now_ms, 'parcela_ocupada', 'La parcela %d ya tiene %s.' % (n, CROPS[p['crop']]['name']))
    if state['seeds'][crop] < 1:
        return _fail(state, now_ms, 'sin_semillas', 'No quedan semillas de %s.' % CROPS[crop]['name'])
    state['seeds'][crop] -= 1
    grow = CROPS[crop]['grow_s'] * 1000
    watered = state['upgrades']['aspersor']
    if watered:
        grow = int(grow * WATER_FACTOR)
    state['plots'][n - 1] = {'crop': crop, 'planted_ms': now_ms, 'ready_ms': now_ms + grow,
                             'watered': watered, 'iris': by == 'iris'}
    _clear_auto_if_person(state, context)
    who = 'Iris sembró' if by == 'iris' else 'Sembraste'
    return _done(state, now_ms, context, '%s %s en la parcela %d.' % (who, CROPS[crop]['name'], n),
                 {'plot': n}, notices=[n - 1])


def _water_one(state, i, now_ms, by):
    p = state['plots'][i]
    if not p['crop'] or _ready(p, now_ms) or p['watered']:
        return False
    remaining = p['ready_ms'] - now_ms
    p['ready_ms'] = now_ms + int(remaining * WATER_FACTOR)
    p['watered'] = True
    if by == 'iris':
        p['iris'] = True
    return True


def a_water(state, args, context, now_ms):
    by, bad = _check_by(state, now_ms, args, context)
    if bad:
        return bad
    n = _plot_index(args['plot'])
    if not 0 <= n <= PLOTS:
        return _fail(state, now_ms, 'parcela_invalida', 'Usa 1–6, o 0 para regar todas.')
    if n:
        p = state['plots'][n - 1]
        if not p['crop']:
            return _fail(state, now_ms, 'parcela_vacia', 'La parcela %d está vacía.' % n)
        if _ready(p, now_ms):
            return _fail(state, now_ms, 'ya_madura', 'La parcela %d ya está lista para cosechar.' % n)
        if p['watered']:
            return _fail(state, now_ms, 'ya_regada', 'La parcela %d ya tiene agua.' % n)
        done = [n - 1] if _water_one(state, n - 1, now_ms, by) else []
    else:
        done = [i for i in range(PLOTS) if _water_one(state, i, now_ms, by)]
        if not done:
            return _fail(state, now_ms, 'nada_que_regar', 'No hay plantas que necesiten agua.')
    if by == 'iris':
        state['iris_helps'] += 1
    _clear_auto_if_person(state, context)
    msg = '%s %d parcela%s.' % ('Iris regó' if by == 'iris' else 'Regaste', len(done), '' if len(done) == 1 else 's')
    return _done(state, now_ms, context, msg, {'watered_plots': [i + 1 for i in done]}, notices=done)


def a_harvest(state, args, context, now_ms):
    by, bad = _check_by(state, now_ms, args, context)
    if bad:
        return bad
    n = _plot_index(args['plot'])
    if not 0 <= n <= PLOTS:
        return _fail(state, now_ms, 'parcela_invalida', 'Usa 1–6, o 0 para cosechar todo lo listo.')
    targets = [n - 1] if n else [i for i in range(PLOTS) if _ready(state['plots'][i], now_ms)]
    if n:
        p = state['plots'][n - 1]
        if not p['crop']:
            return _fail(state, now_ms, 'parcela_vacia', 'La parcela %d está vacía.' % n)
        if not _ready(p, now_ms):
            mins = max(1, int(math.ceil((p['ready_ms'] - now_ms) / 60000)))
            return _fail(state, now_ms, 'aun_no_madura', 'Faltan unos %d min para la parcela %d.' % (mins, n))
    elif not targets:
        return _fail(state, now_ms, 'nada_listo', 'Todavía no hay nada listo.')
    got = {}
    for i in targets:
        crop = state['plots'][i]['crop']
        state['basket'][crop] += 1
        state['harvested'][crop] += 1
        got[crop] = got.get(crop, 0) + 1
        state['plots'][i] = _empty_plot()
    if by == 'iris':
        state['iris_helps'] += 1
    _clear_auto_if_person(state, context)
    msg = ('Iris cosechó ' if by == 'iris' else 'Cosechaste ') + ', '.join('%d %s' % (k, CROPS[c]['name']) for c, k in got.items()) + '.'
    return _done(state, now_ms, context, msg, {'harvested_now': got}, notices=targets)


def _add_note(state, text, kind, now_ms):
    state['notes'].append({'text': text, 'kind': kind, 'at_ms': now_ms})
    state['notes'] = state['notes'][-MAX_NOTES:]


def a_iris_cuidar(state, args, context, now_ms):
    if _caller(context) == 'ui':  # Core ya lo impide con audience: iris
        return _fail(state, now_ms, 'solo_iris', 'Este cuidado solo lo puede dar Iris.')
    note = _clean_text(args['nota'], MAX_NOTE)
    today = _day(now_ms)
    if state['iris_day'] == today:
        return _fail(state, now_ms, 'ya_cuidado_hoy', 'Iris ya cuidó el huerto hoy. Vuelve mañana.')
    touched = []
    for i, p in enumerate(state['plots']):
        if p['crop'] and not _ready(p, now_ms):
            p['ready_ms'] = now_ms + int((p['ready_ms'] - now_ms) * IRIS_FACTOR)
            p['iris'] = True
            touched.append(i)
    gift_crop, gift_n = IRIS_GIFT
    state['seeds'][gift_crop] += gift_n
    state['iris_day'] = today
    state['iris_helps'] += 1
    if note:
        _add_note(state, note, 'cuidado', now_ms)
    msg = 'Iris cuidó %d planta%s y regaló %d semillas de %s.' % (
        len(touched), '' if len(touched) == 1 else 's', gift_n, CROPS[gift_crop]['name'])
    return _done(state, now_ms, context, msg,
                 {'cared_plots': [i + 1 for i in touched], 'gift': {gift_crop: gift_n}}, notices=touched)


def a_dejar_nota(state, args, context, now_ms):
    if _caller(context) == 'ui':
        return _fail(state, now_ms, 'solo_iris', 'Las notas las deja Iris.')
    text = _clean_text(args['texto'], MAX_NOTE)
    if not text:
        return _fail(state, now_ms, 'nota_vacia', 'Escribe una sugerencia corta.')
    _add_note(state, text, 'sugerencia', now_ms)
    return _done(state, now_ms, context, 'Nota guardada en el huerto.')


def _amount(v):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError('amount inválido')
    return v


def a_buy_seeds(state, args, context, now_ms):
    crop = str(args['crop'])
    amount = _amount(args['amount'])
    if crop not in CROPS:
        return _fail(state, now_ms, 'cultivo_desconocido', 'Ese cultivo no existe.')
    if not 1 <= amount <= 99:
        return _fail(state, now_ms, 'cantidad_invalida', 'Compra de 1 a 99 semillas.')
    cost = CROPS[crop]['seed'] * amount
    if state['coins'] < cost:
        return _fail(state, now_ms, 'monedas_insuficientes', 'Necesitas %d monedas.' % cost)
    state['coins'] -= cost
    state['seeds'][crop] += amount
    return _done(state, now_ms, context, 'Compraste %d semilla%s de %s.' % (
        amount, '' if amount == 1 else 's', CROPS[crop]['name']))


def a_sell(state, args, context, now_ms):
    crop = str(args['crop'])
    amount = _amount(args['amount'])
    if crop not in CROPS:
        return _fail(state, now_ms, 'cultivo_desconocido', 'Ese cultivo no existe.')
    if not 1 <= amount <= MAX_AMOUNT:
        return _fail(state, now_ms, 'cantidad_invalida', 'Vende de 1 a 999.')
    if state['basket'][crop] < amount:
        return _fail(state, now_ms, 'no_tienes', 'No tienes tantas en la cesta.')
    state['basket'][crop] -= amount
    earned = CROPS[crop]['sell'] * amount
    state['coins'] += earned
    _clear_auto_if_person(state, context)
    return _done(state, now_ms, context, 'Vendiste %d %s por %d monedas.' % (amount, CROPS[crop]['name'], earned),
                 {'earned': earned})


def a_buy_upgrade(state, args, context, now_ms):
    u = str(args['upgrade'])
    if u not in UPGRADES:
        return _fail(state, now_ms, 'mejora_desconocida', 'Esa mejora no existe.')
    if state['upgrades'][u]:
        return _fail(state, now_ms, 'ya_la_tienes', 'Ya tienes %s.' % UPGRADES[u]['name'])
    req = UPGRADES[u]['requires']
    if req and not state['upgrades'][req]:
        return _fail(state, now_ms, 'requiere_otra', 'Primero necesitas %s.' % UPGRADES[req]['name'])
    cost = UPGRADES[u]['cost']
    if any(state['basket'][c] < k for c, k in cost.items()):
        return _fail(state, now_ms, 'faltan_cosechas', 'Te faltan cosechas en la cesta.')
    for c, k in cost.items():
        state['basket'][c] -= k
    state['upgrades'][u] = True
    notices = []
    if u == 'aspersor':
        notices = [i for i in range(PLOTS) if _water_one(state, i, now_ms, 'persona')]
    elif u == 'cesta':
        _advance(state, now_ms)
        notices = list(range(PLOTS))  # la cesta recoge: los avisos «ya maduró» sobran
    return _done(state, now_ms, context, '¡Nueva mejora: %s!' % UPGRADES[u]['name'], notices=notices)


def a_reset(state, args, context, now_ms):
    _data.save_extras(context, {})
    had = list(state['notice_plots'])
    state.clear()
    state.update(_default())
    state['notice_plots'] = had  # para cancelar los que quedaban
    return _done(state, now_ms, context, 'Huerto nuevo listo.', notices=list(range(PLOTS)))


# (argumentos declarados, función, escribe)
ACTIONS = {
    'get_state': ({}, a_get_state, False),
    'plant': ({'plot': 'integer', 'crop': 'string', 'by': 'string'}, a_plant, True),
    'water': ({'plot': 'integer', 'by': 'string'}, a_water, True),
    'harvest': ({'plot': 'integer', 'by': 'string'}, a_harvest, True),
    'iris_cuidar': ({'nota': 'string'}, a_iris_cuidar, True),
    'dejar_nota': ({'texto': 'string'}, a_dejar_nota, True),
    'buy_seeds': ({'crop': 'string', 'amount': 'integer'}, a_buy_seeds, True),
    'sell': ({'crop': 'string', 'amount': 'integer'}, a_sell, True),
    'buy_upgrade': ({'upgrade': 'string'}, a_buy_upgrade, True),
    'reset': ({}, a_reset, True),
}



GOALS = (
    ('sembrar', 'La primera semilla', 'Siembra tu primera planta.', 1, 5),
    ('cosechar', 'De la tierra a la cesta', 'Cosecha una planta.', 1, 8),
    ('cinco', 'Un huerto que crece', 'Cosecha cinco plantas.', 5, 15),
    ('variedad', 'Colores nuevos', 'Cosecha tres especies distintas.', 3, 25),
    ('mejora', 'Tu rincón, a tu manera', 'Consigue una mejora del huerto.', 1, 20),
    ('cristal', 'Paciencia de cristal', 'Cosecha una Cristalina.', 1, 40),
)

def _goal_view(state, context):
    harvested = sum(state['harvested'].values())
    progress = {'sembrar': harvested + sum(bool(p['crop']) for p in state['plots']),
                'cosechar': harvested, 'cinco': harvested,
                'variedad': sum(n > 0 for n in state['harvested'].values()),
                'mejora': sum(state['upgrades'].values()), 'cristal': state['harvested']['cristalina']}
    claimed = _data.extras(context).get('claimed', [])
    return [{'id': key, 'name': name, 'text': text, 'target': target, 'reward': reward,
             'progress': min(target, progress[key]), 'claimed': key in claimed}
            for key, name, text, target, reward in GOALS]

def _custom_data(command, data, context, api):
    if command != 'claim_goal':
        raise ValueError('Acción desconocida.')
    state = _load_state(context)
    now = _now_ms()
    _advance(state, now)
    goal = next((g for g in _goal_view(state, context) if g['id'] == data.get('id')), None)
    if not goal or goal['claimed'] or goal['progress'] < goal['target']:
        raise ValueError('Esta meta aún no se puede recoger o ya fue recogida.')
    extra = _data.extras(context)
    claimed = extra.get('claimed', [])
    extra['claimed'] = [g[0] for g in GOALS if g[0] in claimed or g[0] == goal['id']]
    state['coins'] += goal['reward']
    state['updated_ms'] = now
    files = _data.current(pathlib.Path(context.data_dir), FILE_NAME)
    files[FILE_NAME] = state
    files['extras.json'] = extra
    _data.transaction(pathlib.Path(context.data_dir), FILE_NAME, files)
    out = _public(state, now)
    out.update(ok=True, message='+%d monedas. ¡Meta completada!' % goal['reward'], goals=_goal_view(state, context))
    return out

# Sibling modules are loaded by path: the IRIS worker does not modify sys.path.
import importlib.util as _data_import
_data_spec = _data_import.spec_from_file_location('_iris_local_data', pathlib.Path(__file__).with_name('data_tools.py'))
_data = _data_import.module_from_spec(_data_spec)
_data_spec.loader.exec_module(_data)

def a_gestionar_datos(state, args, context, now_ms):
    return _data.handle(args['command'], args['data'], context, globals(), 'huerto-de-iris', globals().get('_custom_data'))

ACTIONS['gestionar_datos'] = ({'command': 'string', 'data': 'object'}, a_gestionar_datos, True)

def _handle(action, args, context):
    _data.recover(pathlib.Path(context.data_dir), FILE_NAME)
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError('Unknown action')
    if not isinstance(args, dict):
        raise ValueError('args')
    _spec, fn, _writes = ACTIONS[action]
    now_ms = _now_ms()
    state = _load_state(context)
    _advance(state, now_ms)
    return fn(state, args, context, now_ms)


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
