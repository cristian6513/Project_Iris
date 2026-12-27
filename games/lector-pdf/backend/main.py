"""Backend de Lector PDF (SDK 2).

El PDF nunca pasa por aquí: se abre, se dibuja y se guarda en la ventana
(PDF.js y pdf-lib). Python solo guarda datos pequeños en ``context.data_dir``:

* ``lector.json``: documentos recientes (nombre, páginas, última página),
  ajustes, la firma guardada y los pedidos a Iris con sus respuestas.
* ``textos/<doc>.json``: el texto extraído de un PDF, en partes, para que Iris
  lo lea con ``leer_texto`` cuando le piden un resumen o un quiz. Se guardan
  como mucho 3 documentos y se borran con «Olvidar».

Solo biblioteca estándar. Límites IRIS: JSON <= 32 KiB, listas <= 128,
64 claves, textos <= 8192, 15 s por operación.
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import re
import tempfile
import time

FILE_NAME = 'lector.json'
TEXT_DIR = 'textos'
STATE_VERSION = 1

MAX_RECENT = 12
MAX_NAME = 120
MAX_TEXT_DOCS = 3
MAX_PARTS = 24              # partes de texto por documento (≈ 190 000 caracteres)
MAX_PART_CHARS = 8000
MAX_PART_BYTES = 15000      # medido como Core (ensure_ascii)
READ_BUDGET = 28000         # bytes de texto por llamada a leer_texto
MAX_PEDIDOS = 20
MAX_RESPUESTA = 6000
MAX_SELECCION = 2000
MAX_PREGUNTAS = 20
MAX_ENUNCIADO = 200
MAX_OPCION = 80
MAX_EXPLICACION = 300
MAX_TEMA = 80
MAX_FIRMA_BYTES = 9000
MAX_RESPUESTA_BYTES = 20000   # JSON ensure_ascii: cabe en ver_pedido (32 KiB)
MAX_QUIZ_BYTES = 24000
SAFE_BYTES = 30000
TIPOS_PEDIDO = ('resumen', 'explicacion', 'quiz')
DOC_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
PEDIDO_RE = re.compile(r'^[A-Za-z0-9_-]{0,40}$')
COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
DEFAULT_AJUSTES = {'invertir': False, 'ajuste': 'ancho', 'color': '#ffd23f', 'miniaturas': True}
AJUSTES_KEYS = {'invertir': bool, 'ajuste': str, 'color': str, 'miniaturas': bool}
AJUSTES_AJUSTE = ('ancho', 'pagina', 'libre')


def _now_ms():
    return int(time.time() * 1000)


def wire_size(value):
    return len(json.dumps(value, ensure_ascii=True, allow_nan=False).encode('utf-8'))


def _atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='lector-', suffix='.tmp', dir=path.parent)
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


def _int(v, default=0, lo=0, hi=10 ** 15):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return max(lo, min(hi, int(v)))


def _num(v, default, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return max(lo, min(hi, float(v)))


def _str(v, limit):
    if not isinstance(v, str):
        return ''
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', v).strip()
    return s[:limit]


def _name(v):
    """Solo el nombre del archivo (nunca una ruta)."""
    s = _str(v, 400).replace('\\', '/').split('/')[-1].strip()
    return s[:MAX_NAME] or 'documento.pdf'


def _fit(s, max_bytes):
    """Recorta s hasta que su JSON (ensure_ascii) ocupe <= max_bytes."""
    if wire_size(s) <= max_bytes:
        return s
    lo, hi = 0, len(s)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if wire_size(s[:mid]) <= max_bytes:
            lo = mid
        else:
            hi = mid - 1
    return s[:lo]


def _doc_id(v):
    return v if isinstance(v, str) and DOC_RE.match(v) else None


def _caller(context):
    caller = getattr(context, 'caller', None)
    return caller if caller in ('ui', 'iris') else None


def _path(context):
    return pathlib.Path(context.data_dir) / FILE_NAME


def _text_path(context, doc):
    return pathlib.Path(context.data_dir) / TEXT_DIR / ('%s.json' % doc)


# ------------------------------------------------------------------- estado

def _default():
    return {'version': STATE_VERSION, 'seq': 0, 'recientes': [], 'ajustes': dict(DEFAULT_AJUSTES),
            'firma': None, 'pedidos': [], 'textos': [], 'updated_ms': 0}


def _clean_firma(f):
    """Firma dibujada (trazos en coordenadas 0..1000) o escrita (texto)."""
    if not isinstance(f, dict):
        return None
    tipo = f.get('tipo')
    if tipo == 'texto':
        texto = _str(f.get('texto'), 60)
        if not texto:
            return None
        return {'tipo': 'texto', 'texto': texto, 'estilo': _str(f.get('estilo'), 20) or 'cursiva'}
    if tipo != 'dibujo' or not isinstance(f.get('trazos'), list):
        return None
    trazos = []
    for t in f['trazos'][:60]:
        if not isinstance(t, list):
            continue
        pts = [_int(v, 0, 0, 1000) for v in t[:128]]  # listas <= 128 elementos
        if len(pts) >= 4:
            trazos.append(pts[: len(pts) // 2 * 2])
    if not trazos:
        return None
    out = {'tipo': 'dibujo', 'trazos': trazos, 'ancho': _int(f.get('ancho'), 1000, 1, 1000),
           'alto': _int(f.get('alto'), 400, 1, 1000)}
    return out if wire_size(out) <= MAX_FIRMA_BYTES else None


def _clean_recent(r):
    if not isinstance(r, dict) or not _doc_id(r.get('doc')):
        return None
    return {
        'doc': r['doc'], 'nombre': _name(r.get('nombre')), 'titulo': _str(r.get('titulo'), MAX_NAME),
        'paginas': _int(r.get('paginas'), 0, 0, 100000), 'tamano': _int(r.get('tamano'), 0, 0, 10 ** 12),
        'pagina': _int(r.get('pagina'), 1, 1, 100000), 'zoom': _num(r.get('zoom'), 1.0, 0.25, 5.0),
        'abierto_ms': _int(r.get('abierto_ms'), 0),
    }


def _clean_question(q):
    """Pregunta de opción múltiple (mismo formato que Aprende con Iris)."""
    if not isinstance(q, dict):
        return None
    enun = _str(_pick(q, ('enunciado', 'pregunta', 'question', 'texto')), 1000)
    opciones = _pick(q, ('opciones', 'options', 'respuestas', 'choices'))
    correcta = _pick(q, ('correcta', 'correct', 'answer', 'respuesta_correcta', 'correct_index'))
    expl = _str(_pick(q, ('explicacion', 'explicación', 'explanation', 'porque')), 2000)
    if not enun or not isinstance(opciones, list):
        return None
    opciones = [re.sub(r'^\s*(?:[A-Da-d1-4][).:-])\s+', '', _str(o, 400)) for o in opciones]
    opciones = [o for o in opciones if o]
    if not 2 <= len(opciones) <= 4 or len(set(o.lower() for o in opciones)) != len(opciones):
        return None
    if isinstance(correcta, str):
        c = correcta.strip()
        if len(c) == 1 and c.upper() in 'ABCD':
            correcta = 'ABCD'.index(c.upper())
        elif c.isdigit():
            correcta = int(c)
        else:
            low = [o.lower() for o in opciones]
            correcta = low.index(c.lower()) if c.lower() in low else None
    if isinstance(correcta, bool) or not isinstance(correcta, int) or not 0 <= correcta < len(opciones):
        return None
    if len(enun) > MAX_ENUNCIADO or any(len(o) > MAX_OPCION for o in opciones):
        return None
    return {'enunciado': enun, 'opciones': opciones, 'correcta': correcta,
            'explicacion': expl[:MAX_EXPLICACION]}


def _pick(item, names):
    for n in names:
        if n in item:
            return item[n]
    return None


def _clean_pedido(p):
    if not isinstance(p, dict) or not isinstance(p.get('id'), str) or not PEDIDO_RE.match(p['id']) or not p['id']:
        return None
    if p.get('tipo') not in TIPOS_PEDIDO:
        return None
    out = {
        'id': p['id'], 'tipo': p['tipo'], 'doc': _doc_id(p.get('doc')) or '', 'nombre': _str(p.get('nombre'), MAX_NAME),
        'estado': 'listo' if p.get('estado') == 'listo' else 'esperando',
        'creado_ms': _int(p.get('creado_ms'), 0), 'listo_ms': _int(p.get('listo_ms'), 0),
        'detalle': _str(p.get('detalle'), MAX_SELECCION), 'pagina': _int(p.get('pagina'), 0, 0, 100000),
        'texto': _str(p.get('texto'), MAX_RESPUESTA), 'tema': _str(p.get('tema'), MAX_TEMA), 'preguntas': [],
    }
    if isinstance(p.get('preguntas'), list):
        out['preguntas'] = [q for q in (_clean_question(q) for q in p['preguntas'][:MAX_PREGUNTAS]) if q]
    return out


def _sanitize(raw):
    state = _default()
    if not isinstance(raw, dict):
        return state
    state['seq'] = _int(raw.get('seq'), 0)
    state['updated_ms'] = _int(raw.get('updated_ms'), 0)
    rec = [r for r in (_clean_recent(r) for r in raw.get('recientes') or [] if isinstance(raw.get('recientes'), list)) if r]
    seen = set()
    for r in rec:
        if r['doc'] not in seen:
            seen.add(r['doc'])
            state['recientes'].append(r)
    state['recientes'] = state['recientes'][:MAX_RECENT]
    aj = raw.get('ajustes')
    if isinstance(aj, dict):
        state['ajustes'] = _clean_ajustes(aj, dict(DEFAULT_AJUSTES))[0]
    state['firma'] = _clean_firma(raw.get('firma'))
    peds = raw.get('pedidos') if isinstance(raw.get('pedidos'), list) else []
    state['pedidos'] = [p for p in (_clean_pedido(p) for p in peds) if p][:MAX_PEDIDOS]
    textos = raw.get('textos') if isinstance(raw.get('textos'), list) else []
    for t in textos:
        if isinstance(t, dict) and _doc_id(t.get('doc')):
            state['textos'].append({'doc': t['doc'], 'nombre': _str(t.get('nombre'), MAX_NAME),
                                    'paginas': _int(t.get('paginas'), 0, 0, 100000),
                                    'partes': _int(t.get('partes'), 0, 0, MAX_PARTS),
                                    'total': _int(t.get('total'), 0, 0, MAX_PARTS),
                                    'hasta': _int(t.get('hasta'), 0, 0, 100000),
                                    'recortado': t.get('recortado') is True,
                                    'updated_ms': _int(t.get('updated_ms'), 0)})
    state['textos'] = state['textos'][:MAX_TEXT_DOCS]
    return state


def _clean_ajustes(cambios, base):
    out, bad = dict(base), []
    for k, v in cambios.items():
        kind = AJUSTES_KEYS.get(k)
        if kind is None or isinstance(v, bool) != (kind is bool) or not isinstance(v, kind):
            bad.append(k)
            continue
        if k == 'ajuste' and v not in AJUSTES_AJUSTE:
            bad.append(k)
            continue
        if k == 'color' and not COLOR_RE.match(v):
            bad.append(k)
            continue
        out[k] = v
    return out, bad


def _load_state(context):
    try:
        raw = json.loads(_path(context).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raw = None
    return _sanitize(raw)


def _save(state, context, now_ms):
    state['updated_ms'] = now_ms
    _atomic_write(_path(context), state)


def _load_text(context, doc):
    try:
        raw = json.loads(_text_path(context, doc).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get('partes'), list):
        return None
    return raw


def _drop_text(context, doc):
    try:
        _text_path(context, doc).unlink()
    except OSError:
        pass


# ------------------------------------------------------------------- vistas

def _pedido_meta(p):
    out = {'id': p['id'], 'tipo': p['tipo'], 'estado': p['estado'], 'nombre': p['nombre'][:40], 'doc': p['doc'],
           'creado_ms': p['creado_ms'], 'listo_ms': p['listo_ms']}
    if p['tipo'] == 'quiz':
        out['preguntas'] = len(p['preguntas'])
    return out


def _public_state(state, context):
    caller = _caller(context)
    out = {
        'ok': True,
        'recientes': [dict(r, nombre=r['nombre'][:80], titulo=r['titulo'][:40]) for r in state['recientes']],
        'ajustes': state['ajustes'],
        'tiene_firma': state['firma'] is not None,
        'pedidos': [_pedido_meta(p) for p in state['pedidos']],
        'textos': [{'doc': t['doc'], 'nombre': t['nombre'][:80], 'paginas': t['paginas'], 'hasta': t['hasta'],
                    'partes': t['partes'], 'completo': t['partes'] == t['total'] and t['total'] > 0,
                    'recortado': t['recortado']} for t in state['textos']],
    }
    if caller != 'iris':
        out['firma'] = state['firma']
    else:
        pend = [p for p in state['pedidos'] if p['estado'] == 'esperando']
        out['para_iris'] = (
            'Los PDF solo se abren en la ventana. Para resumir o preguntar sobre un PDF usa leer_texto con su doc '
            '(lista textos). Guarda resúmenes y explicaciones con guardar_respuesta y los quiz con guardar_quiz, '
            'copiando el pedido. Pedidos pendientes: %d.' % len(pend))
    while len(out['pedidos']) > 4 and wire_size(out) > SAFE_BYTES:
        out['pedidos'].pop()
    return out


def _fail(code, message, **extra):
    out = {'ok': False, 'error': code, 'message': message}
    out.update(extra)
    return out


def _only_iris(context):
    return _caller(context) == 'ui'


def _only_ui(context):
    return _caller(context) == 'iris'


# ------------------------------------------------------------------ acciones

def a_get_state(state, args, context, now_ms):
    return _public_state(state, context)


def a_abrir_documento(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'Solo la ventana de Lector PDF registra documentos abiertos.')
    doc = _doc_id(args['doc'])
    if not doc:
        return _fail('doc', 'Identificador de documento no válido.')
    prev = next((r for r in state['recientes'] if r['doc'] == doc), None)
    entry = _clean_recent({
        'doc': doc, 'nombre': args['nombre'], 'titulo': args['titulo'], 'paginas': args['paginas'],
        'tamano': args['tamano'], 'pagina': prev['pagina'] if prev else 1, 'zoom': prev['zoom'] if prev else 1.0,
        'abierto_ms': now_ms,
    })
    if entry['pagina'] > max(1, entry['paginas']):
        entry['pagina'] = 1
    state['recientes'] = [entry] + [r for r in state['recientes'] if r['doc'] != doc]
    state['recientes'] = state['recientes'][:MAX_RECENT]
    _save(state, context, now_ms)
    out = _public_state(state, context)
    out['documento'] = entry
    return out


def a_guardar_progreso(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'Solo la ventana guarda por dónde vas.')
    doc = _doc_id(args['doc'])
    entry = next((r for r in state['recientes'] if r['doc'] == doc), None) if doc else None
    if not entry:
        return _fail('doc', 'Ese documento no está en recientes.')
    entry['pagina'] = _int(args['pagina'], 1, 1, max(1, entry['paginas'] or 100000))
    entry['zoom'] = _num(args['zoom'], entry['zoom'], 0.25, 5.0)
    entry['abierto_ms'] = now_ms
    _save(state, context, now_ms)
    return {'ok': True, 'pagina': entry['pagina'], 'zoom': entry['zoom']}


def a_olvidar_documento(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'Solo la ventana puede olvidar documentos.')
    doc = args['doc']
    if doc == '':
        docs = {r['doc'] for r in state['recientes']} | {t['doc'] for t in state['textos']}
    else:
        if not _doc_id(doc):
            return _fail('doc', 'Identificador de documento no válido.')
        docs = {doc}
    state['recientes'] = [r for r in state['recientes'] if r['doc'] not in docs]
    for t in state['textos']:
        if t['doc'] in docs:
            _drop_text(context, t['doc'])
    state['textos'] = [t for t in state['textos'] if t['doc'] not in docs]
    _save(state, context, now_ms)
    out = _public_state(state, context)
    out['message'] = 'Olvidado.' if doc else 'Lista de recientes vacía.'
    return out


def a_subir_texto(state, args, context, now_ms):
    """La ventana sube el texto del PDF por partes (parte 0 empieza de nuevo)."""
    if _only_ui(context):
        return _fail('solo_ventana', 'El texto del PDF lo sube la ventana.')
    doc = _doc_id(args['doc'])
    if not doc:
        return _fail('doc', 'Identificador de documento no válido.')
    parte = _int(args['parte'], -1, -1, 10 ** 6)
    total = _int(args['total'], 0, 0, 10 ** 6)
    texto = args['texto'] if isinstance(args['texto'], str) else ''
    if total < 1 or total > MAX_PARTS:
        return _fail('total', 'Se admiten de 1 a %d partes por documento.' % MAX_PARTS, max_partes=MAX_PARTS)
    if not 0 <= parte < total:
        return _fail('parte', 'Número de parte fuera de rango.')
    if len(texto) > MAX_PART_CHARS or wire_size(texto) > MAX_PART_BYTES:
        return _fail('grande', 'Parte demasiado grande (máx. %d caracteres).' % MAX_PART_CHARS)
    record = None if parte == 0 else _load_text(context, doc)
    if parte > 0 and (not record or len(record['partes']) != parte or record.get('total') != total):
        return _fail('orden', 'Las partes deben llegar en orden empezando por la 0.', esperada=0)
    if parte == 0:
        record = {'doc': doc, 'nombre': _name(args['nombre']), 'total': total, 'partes': []}
    desde = _int(args['desde'], 1, 1, 100000)
    hasta = _int(args['hasta'], desde, desde, 100000)
    record['partes'].append({'desde': desde, 'hasta': hasta, 'texto': texto})
    _atomic_write(_text_path(context, doc), record)
    meta = {'doc': doc, 'nombre': record['nombre'], 'paginas': _int(args['paginas'], 0, 0, 100000),
            'partes': len(record['partes']), 'total': total, 'hasta': hasta,
            'recortado': args['recortado'] is True, 'updated_ms': now_ms}
    others = [t for t in state['textos'] if t['doc'] != doc]
    for old in others[MAX_TEXT_DOCS - 1:]:
        _drop_text(context, old['doc'])
    state['textos'] = [meta] + others[:MAX_TEXT_DOCS - 1]
    _save(state, context, now_ms)
    return {'ok': True, 'doc': doc, 'partes': meta['partes'], 'total': total, 'completo': meta['partes'] == total}


def a_leer_texto(state, args, context, now_ms):
    """Iris lee el texto de un PDF desde la parte indicada (varias si caben)."""
    if _only_iris(context):
        return _fail('solo_iris', 'leer_texto es para Iris; la ventana ya tiene el PDF.')
    doc = args['doc'] if isinstance(args['doc'], str) else ''
    if doc == '' and state['textos']:
        doc = state['textos'][0]['doc']
    meta = next((t for t in state['textos'] if t['doc'] == doc), None)
    record = _load_text(context, doc) if meta and _doc_id(doc) else None
    if not record:
        return _fail('sin_texto', 'No tengo el texto de ese PDF. Pide a la persona que abra el PDF en Lector PDF '
                     'y pulse «Resúmelo» o «Hazme un quiz».', textos=[t['doc'] for t in state['textos']])
    parts = record['partes']
    start = _int(args['parte'], 0, 0, len(parts))
    out, used = [], 0
    for i in range(start, len(parts)):
        size = wire_size(parts[i]['texto']) + 80
        if out and used + size > READ_BUDGET:
            break
        out.append({'parte': i, 'paginas': '%d-%d' % (parts[i]['desde'], parts[i]['hasta']), 'texto': parts[i]['texto']})
        used += size
    nxt = start + len(out)
    return {
        'ok': True, 'doc': doc, 'nombre': record['nombre'], 'paginas': meta['paginas'], 'total_partes': len(parts),
        'partes': out, 'siguiente': nxt if nxt < len(parts) else -1,
        'completo': meta['partes'] == meta['total'], 'recortado': meta['recortado'],
        'message': ('Hay más: llama otra vez con parte=%d.' % nxt) if nxt < len(parts) else 'Es todo el texto disponible.',
    }


def _find_pedido(state, pid):
    return next((p for p in state['pedidos'] if p['id'] == pid), None) if pid else None


def _new_pedido(state, pid, tipo, now_ms, **fields):
    if not pid:
        state['seq'] += 1
        pid = 'chat%d' % state['seq']
    p = _clean_pedido(dict({'id': pid, 'tipo': tipo, 'creado_ms': now_ms}, **fields))
    state['pedidos'] = [p] + [x for x in state['pedidos'] if x['id'] != pid]
    del state['pedidos'][MAX_PEDIDOS:]
    return p


def a_nuevo_pedido(state, args, context, now_ms):
    """La ventana anota lo que pidió a Iris (tras enviarlo) para esperar la respuesta."""
    if _only_ui(context):
        return _fail('solo_ventana', 'Los pedidos los crea la ventana.')
    pid = args['pedido'] if isinstance(args['pedido'], str) else ''
    if not pid or not PEDIDO_RE.match(pid):
        return _fail('pedido', 'Identificador de pedido no válido.')
    if args['tipo'] not in TIPOS_PEDIDO:
        return _fail('tipo', 'Tipo de pedido no válido.')
    prev = _find_pedido(state, pid)
    if prev and prev['estado'] == 'listo':
        return {'ok': True, 'pedido': _pedido_meta(prev)}  # Iris fue más rápida que la ventana
    doc = _doc_id(args['doc']) or ''
    nombre = next((r['nombre'] for r in state['recientes'] if r['doc'] == doc), '')
    p = _new_pedido(state, pid, args['tipo'], now_ms, doc=doc, nombre=nombre,
                    detalle=_str(args['detalle'], MAX_SELECCION), pagina=args['pagina'])
    _save(state, context, now_ms)
    return {'ok': True, 'pedido': _pedido_meta(p)}


def _store_result(state, context, now_ms, pid, tipo, **fields):
    if pid and not PEDIDO_RE.match(pid):
        return None
    p = _find_pedido(state, pid)
    if not p or p['tipo'] != tipo:
        doc = state['textos'][0]['doc'] if state['textos'] else ''
        nombre = state['textos'][0]['nombre'] if state['textos'] else ''
        p = _new_pedido(state, pid, tipo, now_ms, doc=doc, nombre=nombre)
    p.update(fields)
    p['estado'] = 'listo'
    p['listo_ms'] = now_ms
    _save(state, context, now_ms)
    return p


def a_guardar_respuesta(state, args, context, now_ms):
    """Iris guarda un resumen o una explicación para que aparezca en la ventana."""
    if _only_iris(context):
        return _fail('solo_iris', 'Las respuestas las guarda Iris.')
    tipo = args['tipo'] if args['tipo'] in ('resumen', 'explicacion') else None
    if not tipo:
        return _fail('tipo', 'tipo debe ser "resumen" o "explicacion".')
    texto = _str(args['texto'], MAX_RESPUESTA + 1)
    if not texto:
        return _fail('vacio', 'El texto está vacío.')
    recortado = len(texto) > MAX_RESPUESTA
    pid = args['pedido'] if isinstance(args['pedido'], str) else ''
    texto = texto[:MAX_RESPUESTA]
    fitted = _fit(texto, MAX_RESPUESTA_BYTES)
    recortado = recortado or len(fitted) < len(texto)
    p = _store_result(state, context, now_ms, pid, tipo, texto=fitted)
    if not p:
        return _fail('pedido', 'Identificador de pedido no válido: copia el de los datos o usa "".')
    msg = 'Guardado; ya se ve en Lector PDF.' + (' Lo recorté a %d caracteres.' % len(p['texto']) if recortado else '')
    return {'ok': True, 'pedido': p['id'], 'message': msg}


def a_guardar_quiz(state, args, context, now_ms):
    """Iris guarda preguntas de opción múltiple sobre el PDF."""
    if _only_iris(context):
        return _fail('solo_iris', 'Los quiz los guarda Iris.')
    raw = args['preguntas'] if isinstance(args['preguntas'], list) else []
    good, bad = [], 0
    for q in raw[:MAX_PREGUNTAS * 2]:
        c = _clean_question(q)
        if c and len(good) < MAX_PREGUNTAS and all(g['enunciado'].lower() != c['enunciado'].lower() for g in good):
            good.append(c)
        else:
            bad += 1
    while len(good) > 1 and wire_size(good) > MAX_QUIZ_BYTES:
        good.pop()
        bad += 1
    if not good:
        return _fail('sin_preguntas', 'Ninguna pregunta válida. Formato: {enunciado, opciones (2 a 4), correcta '
                     '(índice desde 0), explicacion}. Enunciado <= %d y opciones <= %d caracteres.'
                     % (MAX_ENUNCIADO, MAX_OPCION))
    pid = args['pedido'] if isinstance(args['pedido'], str) else ''
    p = _store_result(state, context, now_ms, pid, 'quiz', preguntas=good, tema=_str(args['tema'], MAX_TEMA))
    if not p:
        return _fail('pedido', 'Identificador de pedido no válido: copia el de los datos o usa "".')
    return {'ok': True, 'pedido': p['id'], 'guardadas': len(good), 'descartadas': bad,
            'message': 'Guardé %d preguntas%s.' % (len(good), ' (descarté %d mal formadas)' % bad if bad else '')}


def a_ver_pedido(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'La ventana muestra las respuestas; usa get_state para ver los pedidos.')
    p = _find_pedido(state, args['pedido'] if isinstance(args['pedido'], str) else '')
    if not p:
        return _fail('no_existe', 'Ese pedido ya no existe.')
    out = dict(p)
    out['detalle'] = p['detalle'][:300]
    return {'ok': True, 'pedido': out}


def a_borrar_pedido(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'Solo la ventana borra respuestas.')
    pid = args['pedido']
    before = len(state['pedidos'])
    state['pedidos'] = [p for p in state['pedidos'] if pid not in ('', p['id'])] if isinstance(pid, str) else state['pedidos']
    _save(state, context, now_ms)
    out = _public_state(state, context)
    out['borrados'] = before - len(state['pedidos'])
    return out


def a_guardar_firma(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'La firma solo se guarda desde la ventana.')
    firma = args['firma']
    if firma == {}:
        state['firma'] = None
        _save(state, context, now_ms)
        return {'ok': True, 'firma': None, 'message': 'Firma borrada.'}
    clean = _clean_firma(firma)
    if not clean:
        return _fail('firma', 'Firma no válida o demasiado grande.')
    state['firma'] = clean
    _save(state, context, now_ms)
    return {'ok': True, 'firma': clean, 'message': 'Firma guardada en este equipo.'}


def a_ajustes(state, args, context, now_ms):
    if _only_ui(context):
        return _fail('solo_ventana', 'Los ajustes se cambian en la ventana.')
    cambios = args['cambios'] if isinstance(args['cambios'], dict) else {}
    state['ajustes'], bad = _clean_ajustes(cambios, state['ajustes'])
    _save(state, context, now_ms)
    out = {'ok': not bad, 'ajustes': state['ajustes']}
    if bad:
        out.update({'error': 'ajustes', 'message': 'Ajustes no válidos: %s' % ', '.join(sorted(bad))})
    return out


ACTIONS = {
    'get_state': ({}, a_get_state, False),
    'abrir_documento': ({'doc': 'string', 'nombre': 'string', 'titulo': 'string', 'paginas': 'integer',
                         'tamano': 'integer'}, a_abrir_documento, True),
    'guardar_progreso': ({'doc': 'string', 'pagina': 'integer', 'zoom': 'number'}, a_guardar_progreso, True),
    'olvidar_documento': ({'doc': 'string'}, a_olvidar_documento, True),
    'subir_texto': ({'doc': 'string', 'nombre': 'string', 'paginas': 'integer', 'parte': 'integer',
                     'total': 'integer', 'desde': 'integer', 'hasta': 'integer', 'texto': 'string',
                     'recortado': 'boolean'}, a_subir_texto, True),
    'leer_texto': ({'doc': 'string', 'parte': 'integer'}, a_leer_texto, False),
    'nuevo_pedido': ({'pedido': 'string', 'tipo': 'string', 'doc': 'string', 'detalle': 'string',
                      'pagina': 'integer'}, a_nuevo_pedido, True),
    'guardar_respuesta': ({'pedido': 'string', 'tipo': 'string', 'texto': 'string'}, a_guardar_respuesta, True),
    'guardar_quiz': ({'pedido': 'string', 'tema': 'string', 'preguntas': 'array'}, a_guardar_quiz, True),
    'ver_pedido': ({'pedido': 'string'}, a_ver_pedido, False),
    'borrar_pedido': ({'pedido': 'string'}, a_borrar_pedido, True),
    'guardar_firma': ({'firma': 'object'}, a_guardar_firma, True),
    'ajustes': ({'cambios': 'object'}, a_ajustes, True),
}



def _custom_data(command, data, context, api):
    if command not in ('get_bookmarks', 'set_bookmark', 'remove_bookmark'):
        raise ValueError('Acción desconocida.')
    doc = data.get('doc')
    if not isinstance(doc, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', doc):
        raise ValueError('Documento no válido.')
    extra = _data.extras(context)
    maps = extra.get('bookmarks', {})
    if not isinstance(maps, dict):
        maps = {}
    items = maps.get(doc, [])
    if not isinstance(items, list):
        items = []
    if command != 'get_bookmarks':
        key = data.get('key')
        if not isinstance(key, str) or not re.fullmatch(r'[0-9]{1,4}:[0-9]{1,7}', key):
            raise ValueError('Página no válida.')
        items = [item for item in items if isinstance(item, dict) and item.get('key') != key]
        if command == 'set_bookmark':
            if len(items) >= 100:
                raise ValueError('Máximo 100 marcadores por PDF.')
            label = data.get('label')
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80:
                raise ValueError('El nombre debe tener de 1 a 80 caracteres.')
            items.append({'key': key, 'label': label.strip()})
        if doc not in maps and len(maps) >= 100:
            raise ValueError('Máximo 100 PDF con marcadores. Elimina los que ya no uses.')
        maps[doc] = items
        extra['bookmarks'] = maps
        _data.save_extras(context, extra)
    return {'ok': True, 'items': items}

# Sibling modules are loaded by path: the IRIS worker does not modify sys.path.
import importlib.util as _data_import
_data_spec = _data_import.spec_from_file_location('_iris_local_data', pathlib.Path(__file__).with_name('data_tools.py'))
_data = _data_import.module_from_spec(_data_spec)
_data_spec.loader.exec_module(_data)

def a_gestionar_datos(state, args, context, now_ms):
    return _data.handle(args['command'], args['data'], context, globals(), 'lector-pdf', globals().get('_custom_data'))

ACTIONS['gestionar_datos'] = ({'command': 'string', 'data': 'object'}, a_gestionar_datos, True)

def handle(action, args, context):
    _data.recover(pathlib.Path(context.data_dir), FILE_NAME)
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError('Unknown action')
    if not isinstance(args, dict):
        raise ValueError('args')
    _spec, fn, _writes = ACTIONS[action]
    now_ms = _now_ms()
    state = _load_state(context)
    return fn(state, args, context, now_ms)
