"""Pruebas del comprobador local de exportaciones (createApp / createWidget)."""
import pathlib
import re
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
        app, _ = self.names(read_lf(APP / 'ui' / 'main.js'))
        widget, wdef = self.names(read_lf(APP / 'ui' / 'widget.js'))
        self.assertIn('createApp', app)
        self.assertIn('createWidget', widget)
        self.assertFalse(wdef)

    def test_package_passes(self):
        errors, _files = cp.check(APP)
        self.assertEqual([e for e in errors if 'cachés' not in e and '__pycache__' not in e], [])


def read_lf(path):
    """Lee texto con saltos LF aunque la copia de Windows tenga CRLF."""
    return path.read_bytes().decode('utf-8').replace('\r\n', '\n')


def write_lf(path, text):
    """Escribe con LF siempre: en Windows, write_text() pondría CRLF."""
    path.write_bytes(text.replace('\r\n', '\n').encode('utf-8'))


class ManifestFieldTests(unittest.TestCase):
    """Reglas que el validador de IRIS aplicó al rechazar 0.1.0."""

    def errors(self, **fields):
        m = {'description': 'Aprende', 'accent': 'cyan'}
        m.update(fields)
        out = []
        cp.check_manifest_fields(m, out.append)
        return out

    def test_this_app_passes(self):
        import json
        m = json.loads(read_lf(APP / 'app.json'))
        out = []
        cp.check_manifest_fields(m, out.append)
        self.assertEqual(out, [])
        self.assertEqual(m['accent'], 'cyan')
        self.assertLessEqual(len(m['description']), 80)

    def test_description_max_80(self):
        self.assertEqual(self.errors(description='x' * 80), [])
        self.assertTrue(any('81 caracteres' in e for e in self.errors(description='x' * 81)))
        # 0.1.0, rechazada por IRIS
        old = 'Un huerto tranquilo que crece aunque cierres la ventana; Iris te ayuda a cuidarlo'
        self.assertTrue(any('máximo 80' in e for e in self.errors(description=old)))
        # caracteres, no bytes: «ñ» y «á» cuentan uno
        self.assertEqual(self.errors(description='ñ' * 80), [])

    def test_accent_palette(self):
        for ok in ('cyan', 'magenta', 'amber'):
            self.assertEqual(self.errors(accent=ok), [])
        for bad in ('lime', 'Amber', '#ffb020', None):
            self.assertTrue(any('accent' in e for e in self.errors(accent=bad)), bad)

    def test_full_check_reports_both(self):
        def edit(m):
            m['accent'] = 'lime'
            m['description'] = 'x' * 81
        errors = AudienceTests.variant(self, edit)
        self.assertTrue(any('accent' in e for e in errors))
        self.assertTrue(any('description' in e for e in errors))

    def test_crlf_copy_is_read_like_lf(self):
        import shutil
        import tempfile
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        p = tmp / 'x.md'
        p.write_bytes(b'---\r\nname: x\r\n---\r\n')
        self.assertEqual(read_lf(p), '---\nname: x\n---\n')
        write_lf(p, 'a\r\nb\n')
        self.assertEqual(p.read_bytes(), b'a\nb\n')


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
            m = json.loads(read_lf(dst / 'app.json'))
            edit_manifest(m)
            write_lf(dst / 'app.json', json.dumps(m, ensure_ascii=False))
        if edit_skill:
            p = dst / 'skill' / 'SKILL.md'
            write_lf(p, edit_skill(read_lf(p)))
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
        errors = self.variant(edit_skill=lambda t: t + '\nUsa `subir_texto` para subir.\n')
        self.assertTrue(any('`subir_texto`' in e for e in errors))

    def test_big_ui_files_warned(self):
        files = {'ui/pdf.worker.min.js': b'x' * (300 * 1024), 'ui/main.js': b'y', 'skill/SKILL.md': b'a\r\nb'}
        w = cp.warnings(files)
        self.assertTrue(any('pdf.worker.min.js' in x for x in w))
        self.assertFalse(any('main.js' in x for x in w))
        self.assertTrue(any('CRLF' in x for x in w))



class NoThirdPartyTests(unittest.TestCase):
    """Sin bibliotecas de terceros ni red: todo el código es propio."""

    UI = APP / 'ui'

    def sources(self):
        return sorted(p for p in self.UI.rglob('*') if p.suffix in ('.js', '.css'))

    def test_no_vendored_libraries(self):
        names = [p.name for p in self.sources()]
        self.assertFalse([n for n in names if n.endswith('.min.js')], names)
        self.assertFalse((APP / 'LICENCIAS-TERCEROS.md').exists())

    def test_no_network_in_ui(self):
        bad = re.compile(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|importScripts)\s*\(|new\s+(WebSocket|EventSource|XMLHttpRequest)\b")
        for p in self.sources():
            src = read_lf(p)
            self.assertIsNone(bad.search(src), p.name)
            self.assertNotRegex(src, r"import[^;]*['\"]https?:", p.name)
            self.assertNotRegex(src, r"url\(\s*['\"]?https?:", p.name)

    def test_backend_stdlib_only(self):
        src = read_lf(APP / 'backend' / 'main.py')
        mods = set(re.findall(r'^\s*(?:import|from)\s+([a-zA-Z_]+)', src, re.M))
        self.assertTrue(mods <= {'json', 'os', 're', 'time', 'pathlib', 'tempfile', 'math', 'unicodedata', 'uuid',
                                 'hashlib', 'datetime', '__future__', 'typing', 'sys', 'importlib'}, mods)
        self.assertNotIn('socket', src)
        self.assertNotIn('urllib', src)


if __name__ == '__main__':
    unittest.main()
