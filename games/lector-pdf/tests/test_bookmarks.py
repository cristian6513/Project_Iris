import unittest
from helpers import make_core, DOC


class BookmarkTests(unittest.TestCase):
    def test_bookmark_anchor_is_original_page_not_display_position(self):
        core = make_core(caller='ui')
        def data(command, **args):
            return core.call('gestionar_datos', {'command': command, 'data': dict(doc=DOC, **args)}, 'ui')
        result = data('set_bookmark', key='0:12', label='Capítulo importante')
        self.assertEqual(result['items'], [{'key': '0:12', 'label': 'Capítulo importante'}])
        self.assertEqual(data('get_bookmarks')['items'], result['items'])
        self.assertEqual(len(data('set_bookmark', key='0:12', label='Nombre nuevo')['items']), 1)
        self.assertEqual(data('remove_bookmark', key='0:12')['items'], [])

    def test_document_and_page_inputs_are_validated(self):
        core = make_core(caller='ui')
        for doc, key in (('../escape', '0:1'), (DOC, 'javascript:1'), (DOC, '-1:3')):
            result = core.call('gestionar_datos', {'command': 'set_bookmark', 'data': {'doc': doc, 'key': key, 'label': 'Test'}}, 'ui')
            self.assertFalse(result['ok'])


if __name__ == '__main__':
    unittest.main()
