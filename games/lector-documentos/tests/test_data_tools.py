import base64
import json
from pathlib import Path
import types
import unittest
from unittest.mock import patch
from helpers import make_core
from core_emulator import CoreRejected, manifest


class DataTests(unittest.TestCase):
    def setUp(self):
        self.core = make_core(caller='ui')
        self.backend = self.core.backend
        self.root = Path(self.core.data_dir)
        self.main = self.backend.FILE_NAME
        self.app = manifest()['id']

    def data(self, command, data=None):
        return self.core.call('gestionar_datos', {'command': command, 'data': data or {}}, 'ui')

    def snapshot(self):
        result = self.data('snapshot')
        raw = b''
        for offset in range(0, result['size'], 4096):
            raw += base64.b64decode(self.data('read', {'token': result['token'], 'offset': offset})['chunk'])
        self.data('discard', {'token': result['token']})
        return json.loads(raw)

    def upload(self, value):
        raw = json.dumps(value, ensure_ascii=False).encode()
        token = self.data('begin', {'size': len(raw)})['token']
        for offset in range(0, len(raw), 4096):
            part = base64.b64encode(raw[offset:offset + 4096]).decode()
            self.assertTrue(self.data('append', {'token': token, 'offset': offset, 'chunk': part})['ok'])
        return token

    def test_roundtrip_keeps_state_and_extra_data(self):
        default = self.backend._default()
        default['updated_ms'] = 12345
        (self.root / self.main).write_text(json.dumps(default), 'utf-8')
        (self.root / 'extras.json').write_text('{"claimed":["sembrar"]}', 'utf-8')
        value = self.snapshot()
        changed = self.backend._default()
        changed['updated_ms'] = 98765
        (self.root / self.main).write_text(json.dumps(changed), 'utf-8')
        token = self.upload(value)
        self.assertTrue(self.data('preview', {'token': token})['ok'])
        self.assertTrue(self.data('restore', {'token': token})['ok'])
        restored = json.loads((self.root / self.main).read_text('utf-8'))
        self.assertEqual(restored['version'], 1)
        self.assertEqual(json.loads((self.root / 'extras.json').read_text())['claimed'], ['sembrar'])
        self.assertTrue((self.root / '.iris-before-restore.json').exists())
        # Local rollback metadata must not leak into new exports.
        self.assertEqual(set(self.snapshot()['files']), {self.main, 'extras.json'})

    def test_foreign_or_path_traversal_never_changes_state(self):
        value = self.snapshot()
        for mutate in (lambda v: v.update(app='otra-app'), lambda v: v['files'].update({'../evil.json': {}}),
                       lambda v: v['files'].update({'main.py': {}}), lambda v: v['files'].update({self.main: {}})):
            item = json.loads(json.dumps(value))
            mutate(item)
            token = self.upload(item)
            self.assertFalse(self.data('restore', {'token': token})['ok'])
            self.assertEqual(self.snapshot()['files'], value['files'])

    def test_large_unicode_copy_fits_sdk_chunks(self):
        value = self.snapshot()
        value['files']['extras.json'] = {'texto': 'árbol 🌿' * 12000}
        token = self.upload(value)
        self.assertTrue(self.data('restore', {'token': token})['ok'])
        self.assertEqual(self.snapshot()['files']['extras.json']['texto'], 'árbol 🌿' * 12000)

    def test_iris_and_legacy_cannot_restore(self):
        for caller in ('iris', None):
            ctx = types.SimpleNamespace(data_dir=self.root, caller=caller)
            result = self.backend.handle('gestionar_datos', {'command': 'snapshot', 'data': {}}, ctx)
            self.assertFalse(result['ok'])
        with self.assertRaises(CoreRejected):
            self.core.call('gestionar_datos', {'command': 'snapshot', 'data': {}}, 'iris')

    def test_append_requires_correct_sequence_and_bounded_chunk(self):
        token = self.data('begin', {'size': 10})['token']
        for data in ({'offset': 4, 'chunk': 'eA=='}, {'offset': 0, 'chunk': '!!!!'},
                     {'offset': 0, 'chunk': base64.b64encode(b'x' * 4097).decode()}):
            self.assertFalse(self.data('append', dict(data, token=token))['ok'])
        self.assertFalse(self.data('preview', {'token': '../no'})['ok'])

    def test_discarded_transfer_is_not_restorable(self):
        token = self.upload(self.snapshot())
        self.data('discard', {'token': token})
        self.assertFalse(self.data('restore', {'token': token})['ok'])

    def test_interrupted_restore_rolls_back_on_next_read(self):
        old = {self.main: self.backend._default(), 'extras.json': {'before': True}}
        (self.root / '.iris-restore-journal.json').write_text(json.dumps(old), 'utf-8')
        (self.root / self.main).write_text(json.dumps(dict(self.backend._default(), updated_ms=999)), 'utf-8')
        self.core.call('get_state', {}, 'ui')
        self.assertEqual(json.loads((self.root / 'extras.json').read_text()), {'before': True})
        self.assertFalse((self.root / '.iris-restore-journal.json').exists())

    def test_write_failure_rolls_back(self):
        old = {self.main: self.backend._default(), 'extras.json': {'before': True}}
        self.backend._data.transaction(self.root, self.main, old)
        atomic = self.backend._data.atomic
        failed = []
        def flaky(path, raw):
            if Path(path).name == 'extras.json' and not failed:
                failed.append(True)
                raise OSError('Simulated disk failure')
            return atomic(path, raw)
        with patch.object(self.backend._data, 'atomic', flaky):
            with self.assertRaises(OSError):
                self.backend._data.transaction(self.root, self.main, {self.main: dict(old[self.main], updated_ms=77), 'extras.json': {'after': True}})
        self.assertEqual(self.backend._data.current(self.root, self.main), old)

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaises(ValueError):
            self.backend._data.loads('{"schema":1,"schema":2}')
        with self.assertRaises(ValueError):
            self.backend._data.loads('{"number":NaN}')


if __name__ == '__main__':
    unittest.main()
