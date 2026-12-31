"""Ampliación del 28 de octubre: `audience` en app.json y `context.caller` en el backend.

Usa el emulador de Core (no el worker real). caller=None imita un Iris QA15–QA17.
"""
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from core_emulator import Core, CoreRejected, manifest  # noqa: E402

EXPECTED = {
    'get_state': 'all', 'move': 'all', 'new_game': 'all', 'export_pgn': 'all', 'hint': 'all',
    'undo': 'ui', 'set_control': 'ui', 'set_style': 'ui', 'restart': 'ui', 'resign': 'ui',
}


class AudienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.core = Core(pathlib.Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_iris_cannot_restart_but_sees_it(self):
        self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 2}, caller='ui')
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'}, caller='ui')
        with self.assertRaises(CoreRejected):
            self.core.call('restart', {}, caller='iris')
        g = self.core.call('get_state', {'include_legal': False}, caller='iris')
        self.assertEqual((g['ply'], g['restarts']), (1, 0))
        r = self.core.call('restart', {}, caller='ui')
        self.assertEqual(r['restarted_by'], 'ui')
        g2 = self.core.call('get_state', {'include_legal': False}, caller='iris')
        self.assertEqual(g2['ply'], 0)
        self.assertEqual(g2['restarts'], 1)
        self.assertEqual(g2['game_id'], g['game_id'] + 1)

    def test_manifest_audience(self):
        got = {op['action']: op.get('audience', 'all') for op in manifest()['extension']['operations']}
        self.assertEqual(got, EXPECTED)

    def test_iris_cannot_call_ui_only(self):
        self.core.call('new_game', {'opponent': 'builtin', 'side': 'blancas', 'difficulty': 1}, caller='ui')
        for action, args in [('set_style', {'pieces': 'neon', 'board': 'noche'}),
                             ('set_control', {'mode': 'ia'}),
                             ('undo', {'plies': 1})]:
            with self.assertRaises(CoreRejected, msg=action):
                self.core.call(action, args, caller='iris')
        # El estado no cambió: Core rechaza antes de ejecutar el backend.
        st = self.core.call('get_state', {'include_legal': False}, caller='iris')
        self.assertEqual(st['style_pieces'], 'iris')
        self.assertEqual(st['control'], 'humano')

    def test_ui_can_call_everything(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1}, caller='ui')
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'}, caller='ui')
        self.assertTrue(self.core.call('set_style', {'pieces': 'neon', 'board': 'noche'}, caller='ui')['ok'])
        self.assertTrue(self.core.call('set_control', {'mode': 'humano'}, caller='ui')['ok'])
        self.assertTrue(self.core.call('undo', {'plies': 1}, caller='ui')['ok'])
        self.assertIn('pgn', self.core.call('export_pgn', {}, caller='ui'))
        self.assertTrue(self.core.call('hint', {}, caller='ui')['ok'])

    def test_iris_plays_with_ia(self):
        self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 1}, caller='iris')
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'}, caller='ui')
        r = self.core.call('move', {'uci': 'e7e5', 'comment': 'Al centro', 'by': 'ia'}, caller='iris')
        self.assertTrue(r['ok'])
        self.assertEqual(r['played']['by'], 'ia')

    def test_iris_cannot_pose_as_person(self):
        """Iris diciendo by=humano se saltaría «La persona manda»: se rechaza."""
        self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 1}, caller='ui')
        self.core.call('set_control', {'mode': 'humano'}, caller='ui')
        r = self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'}, caller='iris')
        self.assertFalse(r['ok'])
        self.assertEqual(r['error'], 'origen_no_coincide')
        self.assertEqual(r['ply'], 0)
        r2 = self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'builtin'}, caller='iris')
        self.assertEqual(r2['error'], 'origen_no_coincide')

    def test_ui_cannot_pose_as_iris(self):
        self.core.call('new_game', {'opponent': 'iris', 'side': 'negras', 'difficulty': 1}, caller='ui')
        r = self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'ia'}, caller='ui')
        self.assertEqual(r['error'], 'origen_no_coincide')
        self.assertEqual(r['ply'], 0)
        ok = self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'ia'}, caller='iris')
        self.assertTrue(ok['ok'])

    def test_legacy_without_caller_keeps_by(self):
        """QA15–QA17 no envían caller: se usa `by` como en 0.2.x."""
        self.core.call('new_game', {'opponent': 'iris', 'side': 'negras', 'difficulty': 1})
        r = self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'ia'})
        self.assertTrue(r['ok'])

    def test_bad_audience_value_rejected(self):
        bad = json.loads(json.dumps(manifest()))
        bad['extension']['operations'][0]['audience'] = 'todos'
        sys.path.insert(0, str(HERE))
        from check_package import check_audience  # noqa: E402
        errs = []
        check_audience(bad['extension']['operations'], errs.append)
        self.assertTrue(any('audience' in e for e in errs))
        errs = []
        check_audience(manifest()['extension']['operations'], errs.append)
        self.assertEqual(errs, [])


if __name__ == '__main__':
    unittest.main()
