"""Quién puede llamar a cada operación (audience + context.caller)."""
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from helpers import DOC, make_core, q  # noqa: E402
from core_emulator import CoreRejected, manifest  # noqa: E402

ARGS = {
    'gestionar_datos': {'command': 'snapshot', 'data': {}},
    'get_state': {},
    'abrir_documento': {'doc': DOC, 'nombre': 'a.docx', 'formato': 'docx', 'tipo': 'texto', 'secciones': 3,
                        'tamano': 10},
    'guardar_progreso': {'doc': DOC, 'posicion': 1, 'hoja': '', 'zoom': 1},
    'olvidar_documento': {'doc': DOC},
    'subir_texto': {'doc': DOC, 'nombre': 'a.docx', 'formato': 'docx', 'detalle': '', 'parte': 0, 'total': 1,
                    'etiqueta': 'Parte 1', 'texto': 'x', 'recortado': False},
    'leer_texto': {'doc': '', 'parte': 0},
    'nuevo_pedido': {'pedido': 'p1', 'tipo': 'resumen', 'doc': DOC, 'detalle': '', 'donde': ''},
    'guardar_respuesta': {'pedido': 'p1', 'tipo': 'resumen', 'texto': 'r'},
    'guardar_quiz': {'pedido': 'p1', 'tema': 't', 'preguntas': [q(1)]},
    'ver_pedido': {'pedido': 'p1'},
    'borrar_pedido': {'pedido': 'p1'},
    'ajustes': {'cambios': {}},
}
IRIS_OPS = {'leer_texto', 'guardar_respuesta', 'guardar_quiz'}


class AudienceTests(unittest.TestCase):
    def ops(self):
        return {op['action']: op['audience'] for op in manifest()['extension']['operations']}

    def test_manifest_audiences(self):
        ops = self.ops()
        self.assertEqual(set(ops), set(ARGS))
        self.assertEqual({k for k, v in ops.items() if v == 'all'}, {'get_state'})
        self.assertEqual({k for k, v in ops.items() if v == 'iris'}, IRIS_OPS)
        self.assertLessEqual(len(ops), 16)

    def test_core_rejects_wrong_caller(self):
        for action, aud in self.ops().items():
            for caller in ('ui', 'iris'):
                core = make_core(caller=caller)
                if aud in ('all', caller):
                    core.call(action, ARGS[action])
                else:
                    with self.assertRaises(CoreRejected, msg=(action, caller)):
                        core.call(action, ARGS[action])

    def test_backend_checks_caller_too(self):
        """Si un Core no aplicara audience, el backend también se niega."""
        core = make_core(caller=None)
        b = core.backend
        ctx = types.SimpleNamespace(data_dir=core.data_dir, caller='ui')
        for action in IRIS_OPS:
            self.assertEqual(b.handle(action, ARGS[action], ctx).get('error'), 'solo_iris', action)
        ctx.caller = 'iris'
        for action, aud in self.ops().items():
            if aud == 'ui':
                self.assertEqual(b.handle(action, ARGS[action], ctx).get('error'), 'solo_ventana', action)

    def test_no_caller_legacy_core(self):
        core = make_core(caller=None)
        for action in ARGS:
            if action == 'gestionar_datos':
                continue  # New data controls require a caller-aware SDK.
            res = core.call(action, ARGS[action])
            self.assertNotIn(res.get('error'), ('solo_iris', 'solo_ventana'), action)


if __name__ == '__main__':
    unittest.main()
