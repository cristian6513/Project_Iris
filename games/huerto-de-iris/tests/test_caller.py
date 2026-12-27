"""`audience` en app.json y `context.caller` en el backend (ampliación del 28 de octubre).

Usa el emulador de Core (no el worker real). caller=None imita un Iris QA15–QA17.
"""
import json
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from core_emulator import CoreRejected, manifest  # noqa: E402
from helpers import make_core, plant  # noqa: E402

EXPECTED = {
    'gestionar_datos': 'ui',
    'get_state': 'all', 'plant': 'all', 'water': 'all', 'harvest': 'all',
    'iris_cuidar': 'iris', 'dejar_nota': 'iris',
    'buy_seeds': 'ui', 'sell': 'ui', 'buy_upgrade': 'ui', 'reset': 'ui',
}


class AudienceTests(unittest.TestCase):
    def test_manifest_audience(self):
        got = {op['action']: op.get('audience', 'all') for op in manifest()['extension']['operations']}
        self.assertEqual(got, EXPECTED)

    def test_read_effect_only_for_get_state(self):
        effects = {op['action']: op['effect'] for op in manifest()['extension']['operations']}
        self.assertEqual([k for k, v in effects.items() if v == 'read'], ['get_state'])
        self.assertNotIn('external', effects.values())

    def test_iris_cannot_spend_or_reset(self):
        core = make_core(caller='iris')
        for action, args in [('buy_seeds', {'crop': 'chispa', 'amount': 1}),
                             ('sell', {'crop': 'chispa', 'amount': 1}),
                             ('buy_upgrade', {'upgrade': 'aspersor'}),
                             ('reset', {})]:
            with self.assertRaises(CoreRejected, msg=action):
                core.call(action, args)
        self.assertEqual(core.call('get_state', {})['coins'], 30)

    def test_window_cannot_use_iris_only_ops(self):
        core = make_core(caller='ui')
        with self.assertRaises(CoreRejected):
            core.call('iris_cuidar', {'nota': ''})
        with self.assertRaises(CoreRejected):
            core.call('dejar_nota', {'texto': 'hola'})
        self.assertTrue(core.call('get_state', {})['iris']['care_available'])

    def test_backend_double_checks_iris_only(self):
        """Si un Core dejara pasar la llamada, el backend también la frena."""
        import types
        core = make_core(caller='ui')
        ctx = types.SimpleNamespace(data_dir=core.data_dir, caller='ui')
        r = core.backend.handle('iris_cuidar', {'nota': ''}, ctx)
        self.assertEqual(r['error'], 'solo_iris')

    def test_shared_ops_from_both(self):
        core = make_core(caller='ui')
        self.assertTrue(plant(core, 1, 'chispa', caller='ui')['ok'])
        self.assertTrue(core.call('water', {'plot': 1, 'by': 'iris'}, caller='iris')['ok'])
        core.advance(200)
        r = core.call('harvest', {'plot': 0, 'by': 'iris'}, caller='iris')
        self.assertTrue(r['ok'])
        self.assertIn('Iris cosechó', r['message'])

    def test_by_must_match_caller(self):
        core = make_core(caller='ui')
        r = core.call('plant', {'plot': 1, 'crop': 'chispa', 'by': 'persona'}, caller='iris')
        self.assertEqual(r['error'], 'origen_no_coincide')
        self.assertEqual(r['seeds']['chispa'], 3)
        r = core.call('plant', {'plot': 1, 'crop': 'chispa', 'by': 'iris'}, caller='ui')
        self.assertEqual(r['error'], 'origen_no_coincide')
        with self.assertRaises(ValueError):
            import types
            core.backend.handle('plant', {'plot': 1, 'crop': 'chispa', 'by': 'robot'},
                                types.SimpleNamespace(data_dir=core.data_dir, caller='ui'))

    def test_legacy_without_caller_keeps_by(self):
        core = make_core(caller=None)
        self.assertTrue(core.call('plant', {'plot': 1, 'crop': 'chispa', 'by': 'iris'})['ok'])
        self.assertTrue(core.call('plant', {'plot': 2, 'crop': 'chispa', 'by': 'persona'})['ok'])
        self.assertEqual(core.notices, {})  # sin la ampliación no se piden avisos

    def test_bad_audience_value_rejected(self):
        bad = json.loads(json.dumps(manifest()))
        bad['extension']['operations'][0]['audience'] = 'todos'
        from check_package import check_audience  # noqa: E402
        errs = []
        check_audience(bad['extension']['operations'], errs.append)
        self.assertTrue(any('audience' in e for e in errs))
        errs = []
        check_audience(manifest()['extension']['operations'], errs.append)
        self.assertEqual(errs, [])


if __name__ == '__main__':
    unittest.main()
