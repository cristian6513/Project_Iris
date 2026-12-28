"""Lo que recibe Iris cuando una llamada suya lleva un argumento mal puesto.

IRIS solo le pasa el nombre de la excepción («ValueError»), así que la app se lo explica."""
import importlib.util
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def load():
    sys.path.insert(0, str(ROOT / 'backend'))
    spec = importlib.util.spec_from_file_location('backend_iris_args', ROOT / 'backend' / 'main.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IrisArguments(unittest.TestCase):
    CASES = (
        ('new_game', {'opponent': 'ia', 'side': 'blancas', 'difficulty': 2}, 'builtin, iris o humano'),
        ('new_game', {'opponent': 'iris', 'side': 'white', 'difficulty': 2}, 'blancas, negras o aleatorio'),
        ('move', {'uci': 'e2e4', 'comment': '', 'by': 'iris'}, 'by'),
    )

    def test_iris_reads_what_is_wrong(self):
        backend = load()
        with tempfile.TemporaryDirectory() as folder:
            iris = types.SimpleNamespace(caller='iris', data_dir=pathlib.Path(folder), app_id='prueba')
            for action, args, word in self.CASES:
                with self.subTest(action=action):
                    out = backend.handle(action, args, iris)
                    self.assertIs(out['ok'], False)
                    self.assertEqual(out['error'], 'argumentos')
                    self.assertIn(word, out['message'])

    def test_the_window_still_gets_the_error(self):
        backend = load()
        with tempfile.TemporaryDirectory() as folder:
            window = types.SimpleNamespace(caller='ui', data_dir=pathlib.Path(folder), app_id='prueba')
            action, args, _ = self.CASES[0]
            with self.assertRaises(ValueError):
                backend.handle(action, args, window)

    def test_iris_gets_her_legal_moves_and_who_plays(self):
        backend = load()
        with tempfile.TemporaryDirectory() as folder:
            iris, window = (types.SimpleNamespace(caller=who, data_dir=pathlib.Path(folder), app_id='prueba')
                            for who in ('iris', 'ui'))
            seen = backend.handle('get_state', {'include_legal': True}, iris)
            self.assertEqual(seen['opponent'], 'builtin')
            self.assertIn('NO es contra ti', seen['nota'])
            self.assertNotIn('pregúntale', seen['nota'])
            backend.handle('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 1}, iris)
            backend.handle('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'}, window)
            seen = backend.handle('get_state', {'include_legal': True}, iris)
            self.assertEqual(seen['side_to_play'], 'ia')
            self.assertEqual(len(seen['legal_uci'].split()), 20)
            self.assertIn('e7e5', seen['legal_uci'])
            self.assertNotIn('nota', seen)
            wrong = backend.handle('move', {'uci': 'e7e2', 'comment': '', 'by': 'ia'}, iris)
            self.assertEqual(wrong['error'], 'jugada_ilegal')
            self.assertEqual(len(wrong['legal_uci'].split()), 20)
            # A la ventana se le siguen ocultando: la persona no mueve las piezas de Iris.
            self.assertEqual(backend.handle('get_state', {'include_legal': True}, window)['legal_uci'], '')
            backend.handle('set_control', {'mode': 'humano'}, window)
            self.assertIn('tomó el control', backend.handle('get_state', {'include_legal': True}, iris)['nota'])


if __name__ == '__main__':
    unittest.main()
