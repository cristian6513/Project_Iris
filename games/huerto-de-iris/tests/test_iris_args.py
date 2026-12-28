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
        ('plant', {'plot': 1, 'crop': 'chispa', 'by': 'ia'}, 'by debe ser'),
        ('water', {'plot': 1, 'by': 'yo'}, 'by debe ser'),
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


if __name__ == '__main__':
    unittest.main()
