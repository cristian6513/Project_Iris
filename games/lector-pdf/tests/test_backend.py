"""Pruebas del backend de Lector PDF a través del emulador de Core."""
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from helpers import DOC, T0, make_core, open_doc, q, upload  # noqa: E402
from core_emulator import CoreRejected, wire_size  # noqa: E402

DOC2 = 'b' * 32
DOC3 = 'c' * 32
DOC4 = 'd' * 32


class StateTests(unittest.TestCase):
    def test_empty_state(self):
        core = make_core()
        st = core.call('get_state', {})
        self.assertTrue(st['ok'])
        self.assertEqual(st['recientes'], [])
        self.assertEqual(st['ajustes']['ajuste'], 'ancho')
        self.assertIsNone(st['firma'])
        self.assertFalse(st['tiene_firma'])

    def test_corrupt_file_is_reset(self):
        core = make_core()
        (core.data_dir / 'lector.json').write_text('{no json', encoding='utf-8')
        self.assertEqual(core.call('get_state', {})['recientes'], [])
        (core.data_dir / 'lector.json').write_text(json.dumps({'recientes': 'x', 'ajustes': [1], 'pedidos': {}}))
        st = core.call('get_state', {})
        self.assertEqual(st['recientes'], [])
        self.assertEqual(st['pedidos'], [])

    def test_iris_view_has_instructions_and_no_signature(self):
        core = make_core()
        core.call('guardar_firma', {'firma': {'tipo': 'texto', 'texto': 'Ana Pérez', 'estilo': 'cursiva'}}, 'ui')
        st = core.call('get_state', {}, 'iris')
        self.assertNotIn('firma', st)
        self.assertTrue(st['tiene_firma'])
        self.assertIn('leer_texto', st['para_iris'])


class RecentTests(unittest.TestCase):
    def test_open_and_progress(self):
        core = make_core()
        res = open_doc(core)
        self.assertEqual(res['documento']['pagina'], 1)
        self.assertEqual(core.call('guardar_progreso', {'doc': DOC, 'pagina': 4, 'zoom': 1.5})['pagina'], 4)
        # Reabrir conserva la página y el zoom
        res = open_doc(core)
        self.assertEqual(res['documento']['pagina'], 4)
        self.assertEqual(res['documento']['zoom'], 1.5)
        self.assertEqual(len(res['recientes']), 1)

    def test_progress_clamped(self):
        core = make_core()
        open_doc(core, paginas=5)
        res = core.call('guardar_progreso', {'doc': DOC, 'pagina': 99, 'zoom': 40})
        self.assertEqual((res['pagina'], res['zoom']), (5, 5.0))
        self.assertEqual(core.call('guardar_progreso', {'doc': DOC2, 'pagina': 1, 'zoom': 1})['error'], 'doc')

    def test_name_never_a_path(self):
        core = make_core()
        res = open_doc(core, nombre='C:\\Users\\ana\\Documentos\\secreto\\informe.pdf')
        self.assertEqual(res['documento']['nombre'], 'informe.pdf')
        res = open_doc(core, doc=DOC2, nombre='/home/ana/x/y.pdf')
        self.assertEqual(res['documento']['nombre'], 'y.pdf')

    def test_bad_doc_id(self):
        core = make_core()
        self.assertEqual(open_doc(core, doc='../x')['error'], 'doc')
        self.assertEqual(open_doc(core, doc='')['error'], 'doc')

    def test_most_recent_first_and_capped(self):
        core = make_core()
        for i in range(15):
            open_doc(core, doc='doc%02d' % i, nombre='d%d.pdf' % i)
        st = core.call('get_state', {})
        self.assertEqual(len(st['recientes']), 12)
        self.assertEqual(st['recientes'][0]['doc'], 'doc14')
        open_doc(core, doc='doc05')
        self.assertEqual(core.call('get_state', {})['recientes'][0]['doc'], 'doc05')

    def test_forget_one_and_all(self):
        core = make_core()
        open_doc(core)
        upload(core)
        open_doc(core, doc=DOC2)
        res = core.call('olvidar_documento', {'doc': DOC})
        self.assertEqual([r['doc'] for r in res['recientes']], [DOC2])
        self.assertEqual(res['textos'], [])
        self.assertFalse((core.data_dir / 'textos' / ('%s.json' % DOC)).exists())
        res = core.call('olvidar_documento', {'doc': ''})
        self.assertEqual(res['recientes'], [])
        self.assertEqual(core.call('olvidar_documento', {'doc': 'a/b'})['error'], 'doc')


class TextTests(unittest.TestCase):
    def test_upload_and_read(self):
        core = make_core()
        open_doc(core)
        res = upload(core, parts=('uno', 'dos', 'tres'))
        self.assertTrue(res['completo'])
        out = core.call('leer_texto', {'doc': DOC, 'parte': 0}, 'iris')
        self.assertEqual([p['texto'] for p in out['partes']], ['uno', 'dos', 'tres'])
        self.assertEqual(out['siguiente'], -1)
        self.assertEqual(out['nombre'], 'guia.pdf')
        # doc '' = el último subido
        self.assertEqual(core.call('leer_texto', {'doc': '', 'parte': 1}, 'iris')['partes'][0]['texto'], 'dos')

    def test_read_pages_by_budget(self):
        core = make_core()
        big = ['ñ' * 2400 + str(i) for i in range(6)]  # ~14,4 KB cada una con ensure_ascii
        upload(core, parts=big)
        seen, parte, calls = [], 0, 0
        while parte >= 0:
            out = core.call('leer_texto', {'doc': DOC, 'parte': parte}, 'iris')
            self.assertLessEqual(wire_size(out), 32 * 1024)
            seen += [p['parte'] for p in out['partes']]
            parte = out['siguiente']
            calls += 1
        self.assertEqual(seen, list(range(6)))
        self.assertGreater(calls, 1)

    def test_parts_must_be_in_order(self):
        core = make_core()
        args = {'doc': DOC, 'nombre': 'a.pdf', 'paginas': 2, 'parte': 1, 'total': 2, 'desde': 2, 'hasta': 2,
                'texto': 'x', 'recortado': False}
        self.assertEqual(core.call('subir_texto', args)['error'], 'orden')
        self.assertEqual(core.call('subir_texto', dict(args, parte=2))['error'], 'parte')
        self.assertEqual(core.call('subir_texto', dict(args, total=25))['error'], 'total')
        self.assertEqual(core.call('subir_texto', dict(args, parte=0, texto='x' * 8001))['error'], 'grande')
        self.assertEqual(core.call('subir_texto', dict(args, parte=0, texto='ñ' * 2600))['error'], 'grande')

    def test_restart_replaces_text(self):
        core = make_core()
        upload(core, parts=('viejo', 'viejo2'))
        upload(core, parts=('nuevo',))
        out = core.call('leer_texto', {'doc': DOC, 'parte': 0}, 'iris')
        self.assertEqual([p['texto'] for p in out['partes']], ['nuevo'])

    def test_incomplete_upload_is_flagged(self):
        core = make_core()
        core.call('subir_texto', {'doc': DOC, 'nombre': 'a.pdf', 'paginas': 9, 'parte': 0, 'total': 3, 'desde': 1,
                                  'hasta': 3, 'texto': 'a', 'recortado': False})
        out = core.call('leer_texto', {'doc': DOC, 'parte': 0}, 'iris')
        self.assertFalse(out['completo'])
        self.assertFalse(core.call('get_state', {})['textos'][0]['completo'])

    def test_only_three_texts_kept(self):
        core = make_core()
        for d in (DOC, DOC2, DOC3, DOC4):
            upload(core, doc=d)
        st = core.call('get_state', {})
        self.assertEqual([t['doc'] for t in st['textos']], [DOC4, DOC3, DOC2])
        self.assertFalse((core.data_dir / 'textos' / ('%s.json' % DOC)).exists())
        self.assertEqual(core.call('leer_texto', {'doc': DOC, 'parte': 0}, 'iris')['error'], 'sin_texto')

    def test_no_text_message(self):
        core = make_core()
        out = core.call('leer_texto', {'doc': '', 'parte': 0}, 'iris')
        self.assertEqual(out['error'], 'sin_texto')
        self.assertIn('Lector PDF', out['message'])
        self.assertEqual(core.call('leer_texto', {'doc': '../../etc', 'parte': 0}, 'iris')['error'], 'sin_texto')


class PedidoTests(unittest.TestCase):
    def ask(self, core, pid='p1', tipo='resumen', detalle=''):
        return core.call('nuevo_pedido', {'pedido': pid, 'tipo': tipo, 'doc': DOC, 'detalle': detalle, 'pagina': 2}, 'ui')

    def test_summary_flow(self):
        core = make_core()
        open_doc(core)
        upload(core)
        self.assertEqual(self.ask(core)['pedido']['estado'], 'esperando')
        self.assertEqual(core.call('ver_pedido', {'pedido': 'p1'})['pedido']['estado'], 'esperando')
        res = core.call('guardar_respuesta', {'pedido': 'p1', 'tipo': 'resumen', 'texto': 'Resumen corto.'}, 'iris')
        self.assertTrue(res['ok'])
        p = core.call('ver_pedido', {'pedido': 'p1'})['pedido']
        self.assertEqual((p['estado'], p['texto'], p['nombre']), ('listo', 'Resumen corto.', 'guia.pdf'))
        self.assertEqual(p['listo_ms'], T0)

    def test_iris_faster_than_window(self):
        core = make_core()
        core.call('guardar_respuesta', {'pedido': 'p9', 'tipo': 'explicacion', 'texto': 'Hola'}, 'iris')
        res = core.call('nuevo_pedido', {'pedido': 'p9', 'tipo': 'explicacion', 'doc': DOC, 'detalle': 'x',
                                         'pagina': 1}, 'ui')
        self.assertEqual(res['pedido']['estado'], 'listo')

    def test_answer_without_pedido(self):
        core = make_core()
        res = core.call('guardar_respuesta', {'pedido': '', 'tipo': 'resumen', 'texto': 'Desde el chat'}, 'iris')
        self.assertEqual(res['pedido'], 'chat1')
        self.assertEqual(core.call('get_state', {})['pedidos'][0]['id'], 'chat1')
        bad = core.call('guardar_respuesta', {'pedido': 'a b', 'tipo': 'resumen', 'texto': 'x'}, 'iris')
        self.assertEqual(bad['error'], 'pedido')
        self.assertEqual(core.call('guardar_respuesta', {'pedido': '', 'tipo': 'quiz', 'texto': 'x'}, 'iris')['error'], 'tipo')
        self.assertEqual(core.call('guardar_respuesta', {'pedido': '', 'tipo': 'resumen', 'texto': '  '}, 'iris')['error'], 'vacio')

    def test_long_answer_fits_view(self):
        core = make_core()
        res = core.call('guardar_respuesta', {'pedido': 'p1', 'tipo': 'resumen', 'texto': '😀' * 2000}, 'iris')
        self.assertIn('recorté', res['message'])
        out = core.call('ver_pedido', {'pedido': 'p1'})
        self.assertLessEqual(wire_size(out), 32 * 1024)

    def test_selection_is_clipped(self):
        core = make_core()
        self.ask(core, tipo='explicacion', detalle='x' * 5000)
        p = core.call('ver_pedido', {'pedido': 'p1'})['pedido']
        self.assertEqual(len(p['detalle']), 300)

    def test_quiz_flow_and_aliases(self):
        core = make_core()
        self.ask(core, pid='q1', tipo='quiz')
        items = [q(1), q(2, correcta='B'), {'pregunta': 'Alias en inglés?', 'options': ['Sí', 'No'], 'answer': 'no',
                                             'explanation': 'Porque sí.'},
                 q(1), {'enunciado': 'Mala', 'opciones': ['solo una'], 'correcta': 0}]
        res = core.call('guardar_quiz', {'pedido': 'q1', 'tema': 'El ciclo del agua', 'preguntas': items}, 'iris')
        self.assertEqual((res['guardadas'], res['descartadas']), (3, 2))
        p = core.call('ver_pedido', {'pedido': 'q1'})['pedido']
        self.assertEqual(p['preguntas'][1]['correcta'], 1)
        self.assertEqual(p['preguntas'][2]['correcta'], 1)
        self.assertEqual(p['tema'], 'El ciclo del agua')
        self.assertEqual(core.call('get_state', {})['pedidos'][0]['preguntas'], 3)

    def test_quiz_strips_letter_prefixes(self):
        core = make_core()
        res = core.call('guardar_quiz', {'pedido': '', 'tema': 't', 'preguntas': [
            q(1, opciones=['A) Lluvia', 'B) Nieve', 'C) Granizo'])]}, 'iris')
        p = core.call('ver_pedido', {'pedido': res['pedido']})['pedido']
        self.assertEqual(p['preguntas'][0]['opciones'], ['Lluvia', 'Nieve', 'Granizo'])

    def test_quiz_errors(self):
        core = make_core()
        res = core.call('guardar_quiz', {'pedido': 'q', 'tema': 't', 'preguntas': [{'x': 1}]}, 'iris')
        self.assertEqual(res['error'], 'sin_preguntas')
        self.assertIn('enunciado', res['message'])
        long = q(1, enunciado='x' * 201)
        self.assertEqual(core.call('guardar_quiz', {'pedido': 'q', 'tema': 't', 'preguntas': [long]}, 'iris')['error'],
                         'sin_preguntas')

    def test_big_quiz_fits_view(self):
        core = make_core()
        items = [q(i, enunciado=('¿ñ%d ' % i) + 'é' * 190, explicacion='ü' * 120,
                   opciones=['á%d' % i + 'ó' * 60, 'b', 'c', 'd']) for i in range(12)]
        res = core.call('guardar_quiz', {'pedido': 'big', 'tema': 'Tildes', 'preguntas': items}, 'iris')
        self.assertTrue(res['ok'])
        self.assertLess(res['guardadas'], 12)
        self.assertLessEqual(wire_size(core.call('ver_pedido', {'pedido': 'big'})), 32 * 1024)

    def test_pedidos_capped_and_delete(self):
        core = make_core()
        for i in range(25):
            self.ask(core, pid='p%d' % i)
        st = core.call('get_state', {})
        self.assertEqual(len(st['pedidos']), 20)
        self.assertEqual(st['pedidos'][0]['id'], 'p24')
        self.assertEqual(core.call('borrar_pedido', {'pedido': 'p24'})['borrados'], 1)
        self.assertEqual(core.call('borrar_pedido', {'pedido': ''})['pedidos'], [])
        self.assertEqual(core.call('ver_pedido', {'pedido': 'p1'})['error'], 'no_existe')

    def test_bad_pedido_args(self):
        core = make_core()
        self.assertEqual(self.ask(core, pid='')['error'], 'pedido')
        self.assertEqual(self.ask(core, pid='x' * 41)['error'], 'pedido')
        self.assertEqual(self.ask(core, tipo='poema')['error'], 'tipo')


class FirmaTests(unittest.TestCase):
    def test_drawn_signature(self):
        core = make_core()
        firma = {'tipo': 'dibujo', 'trazos': [[0, 0, 500, 300, 1000, 1200], [10]], 'ancho': 1000, 'alto': 400}
        res = core.call('guardar_firma', {'firma': firma})
        self.assertEqual(res['firma']['trazos'], [[0, 0, 500, 300, 1000, 1000]])
        self.assertEqual(core.call('get_state', {})['firma']['tipo'], 'dibujo')
        self.assertIsNone(core.call('guardar_firma', {'firma': {}})['firma'])
        self.assertIsNone(core.call('get_state', {})['firma'])

    def test_bad_signature(self):
        core = make_core()
        self.assertEqual(core.call('guardar_firma', {'firma': {'tipo': 'foto'}})['error'], 'firma')
        self.assertEqual(core.call('guardar_firma', {'firma': {'tipo': 'texto', 'texto': ' '}})['error'], 'firma')
        huge = {'tipo': 'dibujo', 'trazos': [[999] * 128] * 30}
        self.assertEqual(core.call('guardar_firma', {'firma': huge})['error'], 'firma')


class AjustesTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        core = make_core()
        res = core.call('ajustes', {'cambios': {'invertir': True, 'ajuste': 'pagina', 'color': '#00ff88'}})
        self.assertTrue(res['ok'])
        self.assertEqual(res['ajustes']['ajuste'], 'pagina')
        res = core.call('ajustes', {'cambios': {'invertir': 1, 'ajuste': 'gigante', 'color': 'red', 'otro': True,
                                                'miniaturas': False}})
        self.assertFalse(res['ok'])
        self.assertIn('ajuste, color, invertir, otro', res['message'])
        self.assertFalse(res['ajustes']['miniaturas'])
        self.assertTrue(res['ajustes']['invertir'])


class LimitsTests(unittest.TestCase):
    def test_full_state_fits(self):
        core = make_core()
        for i in range(12):
            open_doc(core, doc='doc%02d' % i, nombre=('ñandú %d ' % i) + 'é' * 110 + '.pdf')
        firma = {'tipo': 'dibujo', 'trazos': [[123, 456] * 64] * 12}
        self.assertTrue(core.call('guardar_firma', {'firma': firma})['ok'])
        self.assertEqual(core.call('guardar_firma', {'firma': dict(firma, trazos=[[123, 456] * 64] * 30)})['error'],
                         'firma')
        for i in range(20):
            core.call('nuevo_pedido', {'pedido': 'p%d' % i, 'tipo': 'resumen', 'doc': 'doc01', 'detalle': '',
                                       'pagina': 1})
        for d in (DOC, DOC2, DOC3):
            upload(core, doc=d, nombre='ü' * 120)
        self.assertLessEqual(wire_size(core.call('get_state', {})), 32 * 1024)

    def test_core_rejects_missing_args(self):
        core = make_core()
        with self.assertRaises(CoreRejected):
            core.call('guardar_progreso', {'doc': DOC, 'pagina': 1})
        with self.assertRaises(CoreRejected):
            core.call('guardar_progreso', {'doc': DOC, 'pagina': 1.5, 'zoom': 1})


if __name__ == '__main__':
    unittest.main()
