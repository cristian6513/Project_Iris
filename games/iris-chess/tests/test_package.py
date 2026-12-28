"""Pruebas del comprobador local de exportaciones (createApp / createWidget)."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_package as cp  # noqa: E402

APP = pathlib.Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def names(self, src):
        return cp.js_named_exports(src)

    def test_named_function(self):
        names, default = self.names('export function createApp(context) { return {}; }')
        self.assertIn('createApp', names)
        self.assertFalse(default)

    def test_export_list_and_alias(self):
        names, _ = self.names('function make() {}\nexport { make as createWidget, other };')
        self.assertIn('createWidget', names)
        self.assertIn('other', names)

    def test_default_only_rejected(self):
        names, default = self.names('export default function createApp(root, context) {}')
        self.assertNotIn('createApp', names)
        self.assertTrue(default)
        errors = []
        cp.check_export({'ui/main.js': b'export default function mount() {}'}, 'ui/main.js', 'createApp', errors.append)
        self.assertEqual(len(errors), 1)
        self.assertIn('no exporta createApp()', errors[0])

    def test_comments_and_strings_do_not_count(self):
        src = "// export function createApp() {}\n/* export function createApp() {} */\nconst s = 'export function createApp(){}';"
        names, _ = self.names(src)
        self.assertNotIn('createApp', names)

    def test_real_entries(self):
        app, _ = self.names((APP / 'ui' / 'main.js').read_text(encoding='utf-8'))
        widget, wdef = self.names((APP / 'ui' / 'widget.js').read_text(encoding='utf-8'))
        self.assertIn('createApp', app)
        self.assertIn('createWidget', widget)
        self.assertFalse(wdef)

    def test_package_passes(self):
        errors, _files = cp.check(APP)
        self.assertEqual([e for e in errors if 'cachés' not in e], [])


class SkillLineEndingTests(unittest.TestCase):
    def test_crlf_skill_is_reported(self):
        text = (APP / 'skill' / 'SKILL.md').read_bytes().decode('utf-8').replace('\r\n', '\n')
        fields, problem = cp.parse_skill_header(text)
        self.assertIsNone(problem)
        fields, problem = cp.parse_skill_header(text.replace('\n', '\r\n'))
        self.assertIsNone(fields)
        self.assertIn('CRLF', problem)

    def test_crlf_skill_fails_the_package_check(self):
        import shutil
        import tempfile
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        dst = tmp / 'app'
        shutil.copytree(APP, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        p = dst / 'skill' / 'SKILL.md'
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
        errors, _ = cp.check(dst)
        self.assertTrue(any('CRLF' in e for e in errors), errors)


class AudienceTests(unittest.TestCase):
    """Ampliación del 28 de octubre: `audience` opcional, solo all | ui | iris."""

    def variant(self, edit_manifest=None, edit_skill=None):
        import json
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        dst = pathlib.Path(tmp) / 'app'
        shutil.copytree(APP, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        if edit_manifest:
            m = json.loads((dst / 'app.json').read_text(encoding='utf-8'))
            edit_manifest(m)
            (dst / 'app.json').write_text(json.dumps(m), encoding='utf-8')
        if edit_skill:
            p = dst / 'skill' / 'SKILL.md'
            # bytes con LF: en Windows write_text escribiría CRLF y rompería el encabezado
            p.write_bytes(edit_skill(p.read_text(encoding='utf-8')).encode('utf-8'))
        errors, _ = cp.check(dst)
        return errors

    def test_bad_audience_value(self):
        def edit(m):
            m['extension']['operations'][0]['audience'] = 'todos'
        self.assertTrue(any('audience debe ser all, ui o iris' in e for e in self.variant(edit)))

    def test_audience_not_string(self):
        def edit(m):
            m['extension']['operations'][0]['audience'] = ['ui']
        self.assertTrue(any('audience debe ser' in e for e in self.variant(edit)))

    def test_missing_audience_is_all(self):
        def edit(m):
            for op in m['extension']['operations']:
                op.pop('audience', None)
        self.assertEqual([e for e in self.variant(edit) if 'audience' in e], [])

    def test_unknown_op_key_rejected(self):
        def edit(m):
            m['extension']['operations'][0]['compatibility'] = 'qa17'
        self.assertTrue(any('no documentadas' in e for e in self.variant(edit)))

    def test_skill_must_not_offer_ui_only_ops(self):
        errors = self.variant(edit_skill=lambda t: t + '\nUsa `set_style` para cambiar piezas.\n')
        self.assertTrue(any('`set_style`' in e for e in errors))


if __name__ == '__main__':
    unittest.main()
