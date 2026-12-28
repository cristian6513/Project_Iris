"""Emulación de prueba de lo que Core comprueba antes de llamar al backend.

No es el código de Iris: reproduce las reglas publicadas en la guía SDK 2
(tipos declarados, todos obligatorios, desconocidos rechazados, nombres
[a-z][a-z0-9_]{0,47}, JSON finito <= 32768 bytes medidos como Iris, profundidad 8, 128 elementos por lista, 64 claves, textos 8192)
y, desde la ampliación del 28 de octubre, `audience` + `context.caller`
(caller=None imita un Iris QA15–QA17, que no envía origen)
para que las pruebas y el puente de la interfaz usen el backend real con los
mismos límites. Solo para pruebas; no se usa en la app.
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
    spec = importlib.util.spec_from_file_location('iris_chess_backend', APP / 'backend' / 'main.py')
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


class Core:
    """Invoca el backend como lo haría Core (de forma aproximada)."""

    AUDIENCES = {'all': {'ui', 'iris'}, 'ui': {'ui'}, 'iris': {'iris'}}

    def __init__(self, data_dir, caller=None):
        self.backend = load_backend()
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
        return json.loads(json.dumps(result))
