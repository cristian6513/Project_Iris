import json
from pathlib import Path
import unittest
from helpers import make_core, plant


class GoalsTests(unittest.TestCase):
    def test_reward_is_claimed_once_and_survives_restart(self):
        core = make_core(caller='ui')
        plant(core, 1, 'chispa')
        before = core.call('get_state', {})['coins']
        args = {'command': 'claim_goal', 'data': {'id': 'sembrar'}}
        self.assertEqual(core.call('gestionar_datos', args, 'ui')['coins'], before + 5)
        self.assertFalse(core.call('gestionar_datos', args, 'ui')['ok'])
        self.assertTrue(next(g for g in core.call('get_state', {})['goals'] if g['id'] == 'sembrar')['claimed'])
        self.assertEqual(core.call('get_state', {})['coins'], before + 5)

    def test_incomplete_goal_cannot_be_claimed(self):
        core = make_core(caller='ui')
        self.assertFalse(core.call('gestionar_datos', {'command': 'claim_goal', 'data': {'id': 'cristal'}}, 'ui')['ok'])
        self.assertEqual(core.call('get_state', {})['coins'], 30)

    def test_legacy_save_gets_new_crops_without_losing_progress(self):
        core = make_core(caller='ui')
        state = core.backend._default()
        state['coins'] = 123
        for key in ('seeds', 'basket', 'harvested', 'auto'):
            state[key].pop('azucena'); state[key].pop('aurora')
        Path(core.data_dir, 'huerto.json').write_text(json.dumps(state), 'utf-8')
        result = core.call('get_state', {})
        self.assertEqual(result['coins'], 123)
        self.assertEqual(result['seeds']['aurora'], 0)
        self.assertEqual(result['seeds']['azucena'], 0)
        self.assertEqual(len(result['crops']), 7)


if __name__ == '__main__':
    unittest.main()
