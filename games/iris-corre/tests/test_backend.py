"""Pruebas del backend de Iris corre con la emulación de Core (reglas de la guía SDK 2)."""
import json
import pathlib
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from core_emulator import Core, CoreRejected  # noqa: E402


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='iris-corre-test-')
        self.core = Core(self.tmp, caller='ui')

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def test_estado_inicial(self):
        self.assertEqual(self.core.call('get_state', {}), {'record': 0, 'partidas': 0, 'sonido': False})

    def test_record_solo_sube(self):
        r = self.core.call('guardar_partida', {'puntos': 120})
        self.assertTrue(r['nuevo_record'])
        r = self.core.call('guardar_partida', {'puntos': 80})
        self.assertFalse(r['nuevo_record'])
        self.assertEqual(r['record'], 120)
        self.assertEqual(r['partidas'], 2)
        # Persistencia: otro Core sobre la misma carpeta.
        self.assertEqual(Core(self.tmp, caller='ui').call('get_state', {})['record'], 120)

    def test_puntos_invalidos(self):
        for bad in (-1, 10 ** 9):
            with self.assertRaises(ValueError):
                self.core.call('guardar_partida', {'puntos': bad})
        with self.assertRaises(CoreRejected):
            self.core.call('guardar_partida', {'puntos': 'diez'})
        with self.assertRaises(CoreRejected):
            self.core.call('guardar_partida', {'puntos': 1, 'extra': 2})

    def test_sonido(self):
        self.assertTrue(self.core.call('ajustes', {'sonido': True})['sonido'])
        self.assertTrue(self.core.call('get_state', {})['sonido'])

    def test_archivo_corrupto_no_rompe(self):
        p = pathlib.Path(self.tmp) / 'corre.json'
        for raw in ('{roto', '[]', json.dumps({'record': -5, 'partidas': True, 'sonido': 'si'}), '\ufeff{}'):
            p.write_text(raw, encoding='utf-8')
            self.assertEqual(self.core.call('get_state', {})['record'], 0)
        p.write_text(json.dumps({'record': 7}).replace('\n', '\r\n'), encoding='utf-8')
        self.assertEqual(self.core.call('get_state', {})['record'], 7)

    def test_iris_no_puede_llamar(self):
        with self.assertRaises(CoreRejected):
            self.core.call('get_state', {}, caller='iris')

    def test_no_deja_temporales(self):
        self.core.call('guardar_partida', {'puntos': 3})
        self.assertEqual(sorted(x.name for x in pathlib.Path(self.tmp).iterdir()), ['corre.json'])


class PackageTest(unittest.TestCase):
    def test_check_package(self):
        import subprocess
        app = pathlib.Path(__file__).resolve().parents[1]
        out = subprocess.run([sys.executable, str(app / 'tests' / 'check_package.py'), str(app)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_textos_sin_crlf_ni_bom(self):
        app = pathlib.Path(__file__).resolve().parents[1]
        for f in list((app / 'ui').glob('*.js')) + [app / 'app.json', app / 'ui' / 'style.css']:
            data = f.read_bytes().replace(b'\r\n', b'\n')  # tolera un checkout CRLF de Windows
            self.assertFalse(data.startswith(b'\xef\xbb\xbf'), f.name)
            self.assertNotIn(b'innerHTML', data, f.name)
            self.assertNotIn(b'fetch(', data, f.name)
            self.assertNotRegex(data.decode('utf-8'), r'https?://', f.name)


if __name__ == '__main__':
    unittest.main()
