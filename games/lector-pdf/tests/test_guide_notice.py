"""La guía para Iris avisa que no se edita: IRIS no actualiza una app cuya guía cambió."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class GuideNotice(unittest.TestCase):
    def test_the_guide_says_it_must_not_be_edited(self):
        text = (ROOT / 'skill' / 'SKILL.md').read_text('utf-8')
        body = text.split('---', 2)[2]
        self.assertIn('no la edites', body[:700])
        self.assertIn('skill_manage', body[:700])


if __name__ == '__main__':
    unittest.main()
