"""Pruebas del backend de Lector de documentos a través del emulador de Core."""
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


def ask(core, pid='p1', tipo='resumen', detalle='', donde='Párrafo 3 de 40', doc=DOC):
    return core.call('nuevo_pedido', {'pedido': pid, 'tipo': tipo, 'doc': doc, 'detalle': detalle,
                                      'donde': donde}, 'ui')


class StateTests(unittest.TestCase):
    def test_empty_state(self):
        st = make_core().call('get_state', {})
        self.assertTrue(st['ok'])
        self.assertEqual(st['recientes'], [])
        self.assertEqual(st['ajustes'], {'papel_oscuro': False, 'letra': 'normal'})
        self.assertEqual((st['pedidos'], st['textos']), ([], []))
        self.assertNotIn('para_iris', st)

    def test_corrupt_file_is_reset(self):
        core = make_core()
        (core.data_dir / 'lector.json').write_text('{no json', encoding='utf-8')
        self.assertEqual(core.call('get_state', {})['recientes'], [])
        (core.data_dir / 'lector.json').write_text(json.dumps({'recientes': 'x', 'ajustes': [1], 'pedidos': {}}))
        st = core.call('get_state', {})
        self.assertEqual((st['recientes'], st['pedidos']), ([], []))
        bad = {'recientes': [{'doc': '../x'}, {'doc': DOC, 'tipo': 'virus', 'formato': 'exe', 'zoom': 99}],
               'ajustes': {'papel_oscuro': 'si', 'letra': 'enorme'}}
        (core.data_dir / 'lector.json').write_text(json.dumps(bad))
        st = core.call('get_state', {})
        self.assertEqual(len(st['recientes']), 1)
        r = st['recientes'][0]
        self.assertEqual((r['tipo'], r['formato'], r['zoom']), ('texto', '', 3.0))
        self.assertEqual(st['ajustes'], {'papel_oscuro': False, 'letra': 'normal'})

    def test_iris_view_has_instructions(self):
        core = make_core()
        ask(core)
        st = core.call('get_state', {}, 'iris')
        self.assertIn('leer_texto', st['para_iris'])
        self.assertIn('solo para leer', st['para_iris'])
        self.assertIn('Pedidos pendientes: 1', st['para_iris'])


class RecentTests(unittest.TestCase):
    def test_open_and_progress(self):
        core = make_core()
        res = open_doc(core)
        self.assertEqual(res['documento']['posicion'], 0)
        out = core.call('guardar_progreso', {'doc': DOC, 'posicion': 450, 'hoja': '', 'zoom': 1.5})
        self.assertEqual(out['posicion'], 450)
        res = open_doc(core)
        self.assertEqual((res['documento']['posicion'], res['documento']['zoom']), (450, 1.5))
        self.assertEqual(len(res['recientes']), 1)

    def test_progress_per_type(self):
        core = make_core()
        open_doc(core, tipo='texto')
        self.assertEqual(core.call('guardar_progreso', {'doc': DOC, 'posicion': 5000, 'hoja': '', 'zoom': 40})['posicion'],
                         1000)
        open_doc(core, doc=DOC2, nombre='clase.pptx', formato='pptx', tipo='diapos', secciones=7)
        res = core.call('guardar_progreso', {'doc': DOC2, 'posicion': 99, 'hoja': '', 'zoom': 0.1})
        self.assertEqual((res['posicion'], res['zoom']), (7, 0.5))
        open_doc(core, doc=DOC3, nombre='ventas.xlsx', formato='xlsx', tipo='hoja', secciones=3)
        res = core.call('guardar_progreso', {'doc': DOC3, 'posicion': 1, 'hoja': 'Costes', 'zoom': 1})
        self.assertEqual((res['posicion'], res['hoja']), (1, 'Costes'))
        self.assertEqual(open_doc(core, doc=DOC3, nombre='ventas.xlsx', formato='xlsx', tipo='hoja',
                                  secciones=3)['documento']['hoja'], 'Costes')
        self.assertEqual(core.call('guardar_progreso', {'doc': DOC4, 'posicion': 1, 'hoja': '', 'zoom': 1})['error'],
                         'doc')

    def test_slide_position_reset_if_deck_shrank(self):
        core = make_core()
        open_doc(core, tipo='diapos', formato='pptx', secciones=9)
        core.call('guardar_progreso', {'doc': DOC, 'posicion': 8, 'hoja': '', 'zoom': 1})
        self.assertEqual(open_doc(core, tipo='diapos', formato='pptx', secciones=4)['documento']['posicion'], 0)

    def test_name_never_a_path_and_unknown_format(self):
        core = make_core()
        res = open_doc(core, nombre='C:\\Users\\ana\\Documentos\\secreto\\informe.docx')
        self.assertEqual(res['documento']['nombre'], 'informe.docx')
        res = open_doc(core, doc=DOC2, nombre='/home/ana/x/y.xlsx', formato='exe', tipo='macro')
        self.assertEqual((res['documento']['nombre'], res['documento']['formato'], res['documento']['tipo']),
                         ('y.xlsx', '', 'texto'))

    def test_bad_doc_id(self):
        core = make_core()
        self.assertEqual(open_doc(core, doc='../x')['error'], 'doc')
        self.assertEqual(open_doc(core, doc='')['error'], 'doc')

    def test_most_recent_first_and_capped(self):
        core = make_core()
        for i in range(15):
            open_doc(core, doc='doc%02d' % i, nombre='d%d.docx' % i)
        st = core.call('get_state', {})
        self.assertEqual(len(st['recientes']), 12)
        self.assertEqual(st['recientes'][0]['doc'], 'doc14')
        open_doc(core, doc='doc05')
        self.assertEqual(core.call('get_state', {})['recientes'][0]['doc'], 'doc05')

    def test_state_never_holds_document_content(self):
        core = make_core()
        open_doc(core)
        upload(core, parts=('Contenido secreto del documento.',))
        raw = (core.data_dir / 'lector.json').read_text(encoding='utf-8')
        self.assertNotIn('secreto', raw)
        self.assertNotIn('secreto', json.dumps(core.call('get_state', {})))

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
        self.assertEqual([p['etiqueta'] for p in out['partes']], ['Parte 1', 'Parte 2', 'Parte 3'])
        self.assertEqual(out['siguiente'], -1)
        self.assertEqual((out['nombre'], out['formato']), ('guia.docx', 'docx'))
        self.assertIn('Word', out['detalle'])
        self.assertEqual(core.call('leer_texto', {'doc': '', 'parte': 1}, 'iris')['partes'][0]['texto'], 'dos')

    def test_sheet_text(self):
        core = make_core()
        upload(core, parts=('1\tMes\tUnidades\n2\tEnero\t10',), nombre='ventas.xlsx', formato='xlsx',
               detalle='Excel · 3 hojas; activa «Ventas»')
        out = core.call('leer_texto', {'doc': '', 'parte': 0}, 'iris')
        self.assertEqual(out['formato'], 'xlsx')
        self.assertIn('Enero\t10', out['partes'][0]['texto'])

    def test_read_parts_by_budget(self):
        core = make_core()
        big = ['ñ' * 2400 + str(i) for i in range(6)]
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
        args = {'doc': DOC, 'nombre': 'a.docx', 'formato': 'docx', 'detalle': '', 'parte': 1, 'total': 2,
                'etiqueta': '', 'texto': 'x', 'recortado': False}
        self.assertEqual(core.call('subir_texto', args)['error'], 'orden')
        self.assertEqual(core.call('subir_texto', dict(args, parte=2))['error'], 'parte')
        self.assertEqual(core.call('subir_texto', dict(args, total=25))['error'], 'total')
        self.assertEqual(core.call('subir_texto', dict(args, parte=0, texto='x' * 8001))['error'], 'grande')
        self.assertEqual(core.call('subir_texto', dict(args, parte=0, texto='ñ' * 2600))['error'], 'grande')
        self.assertEqual(core.call('subir_texto', dict(args, doc='../../x', parte=0))['error'], 'doc')

    def test_restart_replaces_text(self):
        core = make_core()
        upload(core, parts=('viejo', 'viejo2'))
        upload(core, parts=('nuevo',))
        out = core.call('leer_texto', {'doc': DOC, 'parte': 0}, 'iris')
        self.assertEqual([p['texto'] for p in out['partes']], ['nuevo'])

    def test_incomplete_and_clipped_flags(self):
        core = make_core()
        core.call('subir_texto', {'doc': DOC, 'nombre': 'a.docx', 'formato': 'docx', 'detalle': '', 'parte': 0,
                                  'total': 3, 'etiqueta': '', 'texto': 'a', 'recortado': False})
        out = core.call('leer_texto', {'doc': DOC, 'parte': 0}, 'iris')
        self.assertFalse(out['completo'])
        self.assertFalse(core.call('get_state', {})['textos'][0]['completo'])
        upload(core, doc=DOC2, recortado=True)
        self.assertTrue(core.call('leer_texto', {'doc': DOC2, 'parte': 0}, 'iris')['recortado'])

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
        self.assertIn('Lector de documentos', out['message'])
        self.assertEqual(core.call('leer_texto', {'doc': '../../etc', 'parte': 0}, 'iris')['error'], 'sin_texto')


class PedidoTests(unittest.TestCase):
    def test_summary_flow(self):
        core = make_core()
        open_doc(core)
        upload(core)
        self.assertEqual(ask(core)['pedido']['estado'], 'esperando')
        self.assertEqual(core.call('ver_pedido', {'pedido': 'p1'})['pedido']['estado'], 'esperando')
        res = core.call('guardar_respuesta', {'pedido': 'p1', 'tipo': 'resumen', 'texto': 'Resumen corto.'}, 'iris')
        self.assertTrue(res['ok'])
        p = core.call('ver_pedido', {'pedido': 'p1'})['pedido']
        self.assertEqual((p['estado'], p['texto'], p['nombre'], p['donde']),
                         ('listo', 'Resumen corto.', 'guia.docx', 'Párrafo 3 de 40'))
        self.assertEqual(p['listo_ms'], T0)

    def test_iris_faster_than_window(self):
        core = make_core()
        core.call('guardar_respuesta', {'pedido': 'p9', 'tipo': 'explicacion', 'texto': 'Hola'}, 'iris')
        self.assertEqual(ask(core, pid='p9', tipo='explicacion', detalle='x')['pedido']['estado'], 'listo')

    def test_answer_without_pedido(self):
        core = make_core()
        upload(core)
        res = core.call('guardar_respuesta', {'pedido': '', 'tipo': 'resumen', 'texto': 'Desde el chat'}, 'iris')
        self.assertEqual(res['pedido'], 'chat1')
        p = core.call('get_state', {})['pedidos'][0]
        self.assertEqual((p['id'], p['doc']), ('chat1', DOC))
        self.assertEqual(core.call('guardar_respuesta', {'pedido': 'a b', 'tipo': 'resumen', 'texto': 'x'}, 'iris')['error'],
                         'pedido')
        self.assertEqual(core.call('guardar_respuesta', {'pedido': '', 'tipo': 'quiz', 'texto': 'x'}, 'iris')['error'],
                         'tipo')
        self.assertEqual(core.call('guardar_respuesta', {'pedido': '', 'tipo': 'resumen', 'texto': '  '}, 'iris')['error'],
                         'vacio')

    def test_long_answer_fits_view(self):
        core = make_core()
        res = core.call('guardar_respuesta', {'pedido': 'p1', 'tipo': 'resumen', 'texto': '😀' * 2000}, 'iris')
        self.assertIn('recorté', res['message'])
        self.assertLessEqual(wire_size(core.call('ver_pedido', {'pedido': 'p1'})), 32 * 1024)

    def test_selection_is_clipped(self):
        core = make_core()
        ask(core, tipo='explicacion', detalle='x' * 5000, donde='y' * 500)
        p = core.call('ver_pedido', {'pedido': 'p1'})['pedido']
        self.assertEqual((len(p['detalle']), len(p['donde'])), (300, 80))

    def test_quiz_flow_and_aliases(self):
        core = make_core()
        ask(core, pid='q1', tipo='quiz')
        items = [q(1), q(2, correcta='B'), {'pregunta': 'Alias en inglés?', 'options': ['Sí', 'No'], 'answer': 'no',
                                             'explanation': 'Porque sí.'},
                 q(1), {'enunciado': 'Mala', 'opciones': ['solo una'], 'correcta': 0}]
        res = core.call('guardar_quiz', {'pedido': 'q1', 'tema': 'El huerto', 'preguntas': items}, 'iris')
        self.assertEqual((res['guardadas'], res['descartadas']), (3, 2))
        p = core.call('ver_pedido', {'pedido': 'q1'})['pedido']
        self.assertEqual((p['preguntas'][1]['correcta'], p['preguntas'][2]['correcta']), (1, 1))
        self.assertEqual(p['tema'], 'El huerto')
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
        items = [q(i, enunciado=('¿ñ%d ' % i) + 'é' * 150, explicacion='ü' * 40,
                   opciones=['á%d' % i + 'ó' * 30, 'b', 'c', 'd']) for i in range(20)]
        self.assertGreater(wire_size(items), 24000)
        res = core.call('guardar_quiz', {'pedido': 'big', 'tema': 'Tildes', 'preguntas': items}, 'iris')
        self.assertTrue(res['ok'])
        self.assertLess(res['guardadas'], 20)
        self.assertLessEqual(wire_size(core.call('ver_pedido', {'pedido': 'big'})), 32 * 1024)

    def test_pedidos_capped_and_delete(self):
        core = make_core()
        for i in range(25):
            ask(core, pid='p%d' % i)
        st = core.call('get_state', {})
        self.assertEqual(len(st['pedidos']), 20)
        self.assertEqual(st['pedidos'][0]['id'], 'p24')
        self.assertEqual(core.call('borrar_pedido', {'pedido': 'p24'})['borrados'], 1)
        self.assertEqual(core.call('borrar_pedido', {'pedido': ''})['pedidos'], [])
        self.assertEqual(core.call('ver_pedido', {'pedido': 'p1'})['error'], 'no_existe')

    def test_bad_pedido_args(self):
        core = make_core()
        self.assertEqual(ask(core, pid='')['error'], 'pedido')
        self.assertEqual(ask(core, pid='x' * 41)['error'], 'pedido')
        self.assertEqual(ask(core, tipo='poema')['error'], 'tipo')


class AjustesTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        core = make_core()
        res = core.call('ajustes', {'cambios': {'papel_oscuro': True, 'letra': 'grande'}})
        self.assertTrue(res['ok'])
        self.assertEqual(res['ajustes'], {'papel_oscuro': True, 'letra': 'grande'})
        res = core.call('ajustes', {'cambios': {'papel_oscuro': 1, 'letra': 'gigante', 'otro': True}})
        self.assertFalse(res['ok'])
        self.assertIn('letra, otro, papel_oscuro', res['message'])
        self.assertEqual(res['ajustes'], {'papel_oscuro': True, 'letra': 'grande'})
        self.assertEqual(core.call('get_state', {})['ajustes']['letra'], 'grande')


class LimitsTests(unittest.TestCase):
    def test_full_state_fits(self):
        core = make_core()
        for i in range(12):
            open_doc(core, doc='doc%02d' % i, nombre=('ñandú %d ' % i) + 'é' * 110 + '.docx')
        for i in range(20):
            ask(core, pid='p%d' % i, doc='doc01', detalle='ü' * 2000, donde='é' * 80)
        for d in (DOC, DOC2, DOC3):
            upload(core, doc=d, nombre='ü' * 120, detalle='é' * 300)
        for who in ('ui', 'iris'):
            self.assertLessEqual(wire_size(core.call('get_state', {}, who)), 32 * 1024)
        self.assertLessEqual(wire_size(open_doc(core, doc='doc03')), 32 * 1024)

    def test_core_rejects_missing_or_wrong_args(self):
        core = make_core()
        with self.assertRaises(CoreRejected):
            core.call('guardar_progreso', {'doc': DOC, 'posicion': 1, 'zoom': 1})
        with self.assertRaises(CoreRejected):
            core.call('guardar_progreso', {'doc': DOC, 'posicion': 1.5, 'hoja': '', 'zoom': 1})
        with self.assertRaises(CoreRejected):
            core.call('ajustes', {'cambios': {}, 'extra': 1})


if __name__ == '__main__':
    unittest.main()
