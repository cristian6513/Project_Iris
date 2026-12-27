"""Emulación de prueba de lo que Core comprueba antes de llamar al backend.

No es el código de Iris: reproduce las reglas publicadas en la guía SDK 2
(tipos declarados, todos obligatorios, desconocidos rechazados, nombres
[a-z][a-z0-9_]{0,47}, JSON finito <= 32768 bytes medidos como Iris, profundidad 8, 128 elementos por lista, 64 claves, textos 8192)
y, desde la ampliación del 28 de octubre, `audience` + `context.caller`
(caller=None imita un Iris QA15–QA17, que no envía origen)
para que las pruebas y el puente de la interfaz usen el backend real con los
mismos límites. Además imita cómo Core trata `iris_notices` (los quita del
resultado, máx. 8 por resultado y 32 pendientes por app) y permite fijar el
reloj del backend. Solo para pruebas; no se usa en la app.
"""
import importlib.util
import json
import math
import re
import pathlib
import types

APP = pathlib.Path(__file__).resolve().parents[1]
MAX_BYTES = 32 * 1024
MAX_DEPTH = 8
MAX_LIST = 128
MAX_KEYS = 64
MAX_TEXT = 8192
NAME_RE = re.compile(r'^[a-z][a-z0-9_]{0,47}$')  # acciones y argumentos


class CoreRejected(Exception):
    """Core rechazaría la petición o el resultado (no llega a la app)."""


def manifest():
    return json.loads((APP / 'app.json').read_text(encoding='utf-8'))


def load_backend():
    spec = importlib.util.spec_from_file_location('iris_corre_backend', APP / 'backend' / 'main.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_json(value, depth=1):
    if depth > MAX_DEPTH:
        raise CoreRejected('too deep')
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CoreRejected('not finite')
        return
    if isinstance(value, str):
        if len(value) > MAX_TEXT:
            raise CoreRejected('text too long')
        return
    if isinstance(value, list):
        if len(value) > MAX_LIST:
            raise CoreRejected('list too long')
        for item in value:
            check_json(item, depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > MAX_KEYS:
            raise CoreRejected('too many keys')
        for key, item in value.items():
            if not isinstance(key, str):
                raise CoreRejected('bad key')
            check_json(item, depth + 1)
        return
    raise CoreRejected('not JSON')


def wire_size(value):
    """Regla de Iris (core/app_extension_contract.py): ensure_ascii=True,
    allow_nan=False, separadores por defecto, bytes del resultado."""
    try:
        return len(json.dumps(value, ensure_ascii=True, allow_nan=False).encode('utf-8'))
    except ValueError as exc:
        raise CoreRejected('not finite') from exc


def check_size(value):
    if wire_size(value) > MAX_BYTES:
        raise CoreRejected('too large')


TYPES = {
    'string': lambda v: isinstance(v, str),
    'integer': lambda v: isinstance(v, int) and not isinstance(v, bool),
    'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    'boolean': lambda v: isinstance(v, bool),
    'object': lambda v: isinstance(v, dict),
    'array': lambda v: isinstance(v, list),
}


MAX_NOTICES_PER_RESULT = 8
MAX_PENDING_NOTICES = 32
NEW_NOTICES_PER_HOUR = 30   # cuota de IRIS: avisos nuevos por app y hora


class Core:
    """Invoca el backend como lo haría Core (de forma aproximada)."""

    AUDIENCES = {'all': {'ui', 'iris'}, 'ui': {'ui'}, 'iris': {'iris'}}

    def __init__(self, data_dir, caller=None):
        self.backend = load_backend()
        self.clock_ms = None          # None = reloj real (+ shift_ms)
        self.shift_ms = 0             # salto acumulado sobre el reloj real
        self.notices = {}             # key -> {'title', 'text', 'at'} (segundos)
        self.notice_log = []          # ('scheduled'|'cancelled'|'rejected'|'quota', key)
        self.notice_quota = NEW_NOTICES_PER_HOUR
        self._new_notice_s = []       # cuándo se aceptó cada aviso nuevo (segundos)
        import time
        self._real_now = getattr(self.backend, '_now_ms', lambda: int(time.time() * 1000))
        if hasattr(self.backend, '_now_ms'):
            self.backend._now_ms = self.now_ms
        self.data_dir = pathlib.Path(data_dir)
        self.caller = caller
        self.context = types.SimpleNamespace(data_dir=self.data_dir)
        self.ops = {op['action']: op for op in manifest()['extension']['operations']}
        for name, op in self.ops.items():
            if not NAME_RE.match(name) or not all(NAME_RE.match(a) for a in op['arguments']):
                raise CoreRejected('app.json no es válido: nombre de acción o argumento')

    def call(self, action, args, caller=None):
        caller = caller or self.caller
        op = self.ops.get(action)
        if op is None:
            raise CoreRejected('undeclared action')
        audience = op.get('audience', 'all')
        if audience not in self.AUDIENCES:
            raise CoreRejected('app.json no es válido: audience')
        if caller is not None and caller not in self.AUDIENCES[audience]:
            # Core rechaza antes de ejecutar el backend.
            raise CoreRejected('audience')
        if not isinstance(args, dict):
            raise CoreRejected('args must be an object')
        declared = op['arguments']
        if set(args) != set(declared):
            raise CoreRejected('missing or unknown argument')
        for name, kind in declared.items():
            if not TYPES[kind](args[name]):
                raise CoreRejected('wrong type for ' + name)
        check_json(args)
        check_size(args)
        # Ida y vuelta por JSON, como el protocolo real.
        args = json.loads(json.dumps(args))
        context = types.SimpleNamespace(data_dir=self.data_dir)
        if caller is not None:
            context.caller = caller
        result = self.backend.handle(action, args, context)
        if not isinstance(result, dict):
            raise CoreRejected('result must be an object')
        check_json(result)
        check_size(result)
        result = json.loads(json.dumps(result))
        self._apply_notices(result.pop('iris_notices', None))
        return result

    def now_ms(self):
        return self.clock_ms if self.clock_ms is not None else self._real_now() + self.shift_ms

    def set_clock(self, ms):
        self.clock_ms = None if ms is None else int(ms)

    def advance(self, seconds):
        # Con reloj fijo se mueve el reloj; con reloj real se salta hacia delante
        # y el tiempo sigue corriendo (lo usa la prueba de humo).
        if self.clock_ms is not None:
            self.clock_ms = int(self.clock_ms + seconds * 1000)
        else:
            self.shift_ms += int(seconds * 1000)

    def due_notices(self):
        """Avisos cuya hora ya pasó (Core los entregaría aunque la ventana esté cerrada)."""
        now_s = self.now_ms() / 1000
        return {k: v for k, v in self.notices.items() if v['at'] <= now_s}

    def _apply_notices(self, notices):
        if notices is None:
            return
        if not isinstance(notices, list) or len(notices) > MAX_NOTICES_PER_RESULT:
            self.notice_log.append(('rejected', '*'))
            return
        for n in notices:
            key = n.get('key') if isinstance(n, dict) else None
            if not isinstance(key, str) or not key:
                self.notice_log.append(('rejected', key))
                continue
            if n.get('cancel') is True:
                self.notices.pop(key, None)
                self.notice_log.append(('cancelled', key))
                continue
            ok = (isinstance(n.get('title'), str) and n['title'] and isinstance(n.get('text'), str)
                  and isinstance(n.get('at'), int) and not isinstance(n.get('at'), bool) and n['at'] >= 0)
            now_s = self.now_ms() / 1000
            future = {k for k, v in self.notices.items() if v['at'] > now_s}
            if not ok or (key not in future and len(future) >= MAX_PENDING_NOTICES):
                self.notice_log.append(('rejected', key))
                continue
            if key not in future:
                # Reprogramar un aviso futuro con su clave no cuenta; uno nuevo sí.
                self._new_notice_s = [t for t in self._new_notice_s if t > now_s - 3600]
                if len(self._new_notice_s) >= self.notice_quota:
                    self.notice_log.append(('quota', key))
                    continue
                self._new_notice_s.append(now_s)
            self.notices[key] = {'title': n['title'], 'text': n['text'], 'at': n['at']}
            self.notice_log.append(('scheduled', key))
