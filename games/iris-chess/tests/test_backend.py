"""Pruebas del backend de Iris Chess (emulador de Core, portable)."""
import json
import pathlib
import random
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from core_emulator import Core, CoreRejected, check_json, load_backend, wire_size  # noqa: E402

M = load_backend()


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.core = Core(data_dir=pathlib.Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_restart_keeps_settings_and_styles(self):
        s = self.core.call('new_game', {'opponent': 'iris', 'side': 'negras', 'difficulty': 4})
        gid = s['game_id']
        self.assertEqual(s['restarts'], 0)
        self.core.call('set_style', {'pieces': 'neon', 'board': 'noche'})
        self.core.call('set_control', {'mode': 'humano'})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        r = self.core.call('restart', {})
        self.assertTrue(r['restarted'])
        self.assertEqual((r['opponent'], r['human_side'], r['difficulty']), ('iris', 'negras', 4))
        self.assertEqual((r['style_pieces'], r['style_board']), ('neon', 'noche'))
        self.assertEqual(r['control'], 'ia')  # vuelve a jugar Iris
        self.assertEqual(r['ply'], 0)
        self.assertEqual(r['side_to_play'], 'ia')  # Iris lleva blancas y abre
        self.assertEqual(r['game_id'], gid + 1)
        self.assertEqual(r['restarts'], 1)
        self.assertGreater(r['restarted_ms'], 0)
        self.assertNotIn('engine_move', r)
        r2 = self.core.call('restart', {})
        self.assertEqual((r2['game_id'], r2['restarts']), (gid + 2, 2))
        # Persiste: get_state lo ve.
        g = self.core.call('get_state', {'include_legal': False})
        self.assertEqual((g['game_id'], g['restarts']), (gid + 2, 2))
        # new_game cuenta como partida nueva: sube game_id y pone a cero los reinicios.
        n = self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        self.assertEqual((n['game_id'], n['restarts'], n['restarted_ms']), (gid + 3, 0, 0))

    def test_resign_ends_the_game_and_undo_brings_it_back(self):
        for side, result in (('blancas', '0-1'), ('negras', '1-0')):
            self.core.call('new_game', {'opponent': 'iris', 'side': side, 'difficulty': 1})
            if side == 'negras':
                self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'ia'}, caller='iris')
            else:
                self.assertEqual(self.core.call('resign', {})['error'], 'sin_empezar')
                self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
            r = self.core.call('resign', {})
            self.assertTrue(r['ok'])
            self.assertEqual((r['status']['over'], r['status']['result'], r['status']['reason'], r['resigned']),
                             (True, result, 'rendicion', side))
            self.assertEqual((r['tags']['Result'], r['legal_uci'], r['ply']), (result, '', 1))
            # Se guarda, sale en la partida copiada y nadie puede seguir jugando.
            self.assertTrue(self.core.call('export_pgn', {})['pgn'].rstrip().endswith(result))
            self.assertEqual(self.core.call('hint', {})['error'], 'partida_terminada')
            self.assertEqual(self.core.call('resign', {})['error'], 'partida_terminada')
            who = {'blancas': ('e7e5', 'ia', 'iris'), 'negras': ('e7e5', 'humano', 'ui')}[side]
            m = self.core.call('move', {'uci': who[0], 'comment': '', 'by': who[1]}, caller=who[2])
            self.assertEqual((m['ok'], m['error'], m['ply']), (False, 'partida_terminada', 1))
            # Deshacer quita la rendición, no la jugada.
            u = self.core.call('undo', {'plies': 1})
            self.assertEqual((u['status']['over'], u['resigned'], u['ply'], u['tags']['Result']), (False, '', 1, '*'))
            self.core.call('resign', {})
            n = self.core.call('restart', {})
            self.assertEqual((n['status']['over'], n['resigned']), (False, ''))

    def test_resign_against_the_built_in_rival_and_between_two_people(self):
        self.core.call('new_game', {'opponent': 'builtin', 'side': 'blancas', 'difficulty': 1})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        r = self.core.call('resign', {})
        self.assertEqual((r['status']['result'], r['ply']), ('0-1', 2))
        # Entre dos personas se rinde quien tiene el turno: aquí, las negras.
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        r = self.core.call('resign', {})
        self.assertEqual((r['status']['result'], r['resigned']), ('1-0', 'negras'))

    def test_a_saved_game_from_before_resigning_existed_still_opens(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        path = pathlib.Path(self.tmp.name) / 'estado.json'
        old = json.loads(path.read_text(encoding='utf-8'))
        del old['resigned']
        path.write_text(json.dumps(old), encoding='utf-8')
        g = self.core.call('get_state', {'include_legal': True})
        self.assertEqual((g['ply'], g['resigned'], g['status']['over']), (1, '', False))

    def test_restart_builtin_opens_when_person_is_black(self):
        self.core.call('new_game', {'opponent': 'builtin', 'side': 'negras', 'difficulty': 1})
        r = self.core.call('restart', {})
        self.assertEqual(r['ply'], 1)
        self.assertIn('engine_move', r)
        self.assertEqual(r['side_to_play'], 'humano')

    def test_restart_keeps_resolved_random_side(self):
        s = self.core.call('new_game', {'opponent': 'humano', 'side': 'aleatorio', 'difficulty': 2})
        for _ in range(3):
            r = self.core.call('restart', {})
            self.assertEqual(r['human_side'], s['human_side'])

    def test_new_game_and_state(self):
        s = self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 3})
        self.assertEqual(s['opponent'], 'humano')
        self.assertEqual(s['legal_count'], 20)
        self.assertEqual(len(s['legal_uci'].split()), 20)
        self.assertEqual(s['legal'], [])  # lista vacía; legales van en cadena
        g = self.core.call('get_state', {'include_legal': True})
        self.assertEqual(g['fen'].split()[0], s['fen'].split()[0])
        self.assertLessEqual(wire_size(g), 32 * 1024)
        check_json(g)

    def test_move_illegal(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        r = self.core.call('move', {'uci': 'e2e5', 'comment': '', 'by': 'humano'})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error'], 'jugada_ilegal')

    def test_move_with_comment_and_builtin(self):
        self.core.call('new_game', {'opponent': 'builtin', 'side': 'blancas', 'difficulty': 1})
        r = self.core.call('move', {'uci': 'e2e4', 'comment': 'Vamos', 'by': 'humano'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['last_comment'], 'Vamos')
        self.assertIn('engine_move', r)
        self.assertGreaterEqual(r['ply'], 2)

    def test_human_priority_over_ia(self):
        self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 2})
        self.core.call('set_control', {'mode': 'humano'})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        r = self.core.call('move', {'uci': 'e7e5', 'comment': 'hola', 'by': 'ia'})
        self.assertEqual(r.get('error'), 'humano_jugando')
        self.core.call('set_control', {'mode': 'ia'})
        r2 = self.core.call('move', {'uci': 'e7e5', 'comment': 'Respondo al centro', 'by': 'ia'})
        self.assertTrue(r2['ok'])
        self.assertEqual(r2['last_comment'], 'Respondo al centro')

    def test_iris_control_keeps_on_own_turn(self):
        """Jugada humana en su propio turno no quita control=ia."""
        self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 1})
        self.core.call('set_control', {'mode': 'ia'})
        r = self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        self.assertTrue(r['ok'])
        self.assertEqual(r['control'], 'ia')
        self.assertEqual(r['side_to_play'], 'ia')
        r2 = self.core.call('move', {'uci': 'e7e5', 'comment': 'ok', 'by': 'ia'})
        self.assertTrue(r2['ok'])

    def test_iris_interrupt_on_ai_turn(self):
        """Sin «Tomar el control» no se pueden mover las piezas de Iris."""
        self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 1})
        self.assertEqual(self.core.call('get_state', {'include_legal': False})['control'], 'ia')
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        # Turno de Iris: jugada humana rechazada; legales vacíos.
        g = self.core.call('get_state', {'include_legal': True})
        self.assertEqual(g['side_to_play'], 'ia')
        self.assertEqual(g['legal_uci'], '')
        r = self.core.call('move', {'uci': 'e7e5', 'comment': '', 'by': 'humano'})
        self.assertFalse(r['ok'])
        self.assertEqual(r['error'], 'turno_iris')
        self.assertEqual(r['control'], 'ia')
        # Tras Tomar el control sí puede mover.
        self.core.call('set_control', {'mode': 'humano'})
        r2 = self.core.call('move', {'uci': 'e7e5', 'comment': '', 'by': 'humano'})
        self.assertTrue(r2['ok'])
        self.assertEqual(r2['control'], 'humano')
        r3 = self.core.call('move', {'uci': 'g1f3', 'comment': '', 'by': 'ia'})
        self.assertEqual(r3.get('error'), 'humano_jugando')

    def test_undo(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        self.core.call('move', {'uci': 'e7e5', 'comment': '', 'by': 'humano'})
        u = self.core.call('undo', {'plies': 1})
        self.assertTrue(u['ok'])
        self.assertEqual(u['ply'], 1)

    def test_undo_builtin_as_black(self):
        self.core.call('new_game', {'opponent': 'builtin', 'side': 'negras', 'difficulty': 1})
        g = self.core.call('get_state', {'include_legal': True})
        self.assertGreaterEqual(g['ply'], 1)
        self.assertEqual(g['turn'], 'b')
        moves = g['legal_uci'].split()
        self.core.call('move', {'uci': moves[0], 'comment': '', 'by': 'humano'})
        u = self.core.call('undo', {'plies': 2})
        self.assertTrue(u['ok'])
        self.assertEqual(u['human_side'], 'negras')
        self.assertEqual(u['side_to_play'], 'humano')
        self.assertEqual(u['turn'], 'b')

    def test_undo_after_mate_builtin(self):
        """Deshacer tras mate vs builtin (1 ply si el mate lo dio la persona)."""
        import json
        self.core.call('new_game', {'opponent': 'humano', 'side': 'negras', 'difficulty': 1})
        for uci in ('f2f3', 'e7e5', 'g2g4', 'd8h4'):
            r = self.core.call('move', {'uci': uci, 'comment': '', 'by': 'humano'})
            self.assertTrue(r['ok'], uci)
        self.assertTrue(r['status']['over'])
        self.assertEqual(r['status']['reason'], 'mate')
        # Convertir la partida a rival builtin con by correctos (mate de la persona).
        path = pathlib.Path(self.tmp.name) / 'estado.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        data['opponent'] = 'builtin'
        data['human_side'] = 'negras'
        for i, h in enumerate(data['history']):
            h['by'] = 'builtin' if i % 2 == 0 else 'humano'
        path.write_text(json.dumps(data), encoding='utf-8')
        g = self.core.call('get_state', {'include_legal': True})
        self.assertEqual(g['opponent'], 'builtin')
        self.assertTrue(g['status']['over'])
        self.assertEqual(g['history_tail'][-1]['by'], 'humano')
        # UI enviaría plies=1 porque last.by=humano
        u = self.core.call('undo', {'plies': 1})
        self.assertTrue(u['ok'])
        self.assertFalse(u['status']['over'])
        self.assertEqual(u['opponent'], 'builtin')
        self.assertEqual(u['side_to_play'], 'humano')

    def test_styles_and_pgn(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        st = self.core.call('set_style', {'pieces': 'neon', 'board': 'noche'})
        self.assertEqual(st['style_pieces'], 'neon')
        self.core.call('move', {'uci': 'g1f3', 'comment': '', 'by': 'humano'})
        p = self.core.call('export_pgn', {})
        self.assertIn('[Event "Iris Chess"]', p['pgn'])
        self.assertIn('Nf3', p['pgn'])

    def test_hint(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 2})
        h = self.core.call('hint', {})
        self.assertTrue(h['ok'])
        self.assertEqual(len(h['uci']), 4)

    def test_args_required(self):
        with self.assertRaises(CoreRejected):
            self.core.call('move', {'uci': 'e2e4'})  # faltan comment y by

    def test_persistence(self):
        self.core.call('new_game', {'opponent': 'humano', 'side': 'negras', 'difficulty': 3})
        self.core.call('move', {'uci': 'e2e4', 'comment': '', 'by': 'humano'})
        core2 = Core(data_dir=pathlib.Path(self.tmp.name))
        g = core2.call('get_state', {'include_legal': True})
        self.assertEqual(g['ply'], 1)
        self.assertEqual(g['human_side'], 'negras')

    def test_playing_as_black_builtin_opens(self):
        s = self.core.call('new_game', {'opponent': 'builtin', 'side': 'negras', 'difficulty': 1})
        self.assertGreaterEqual(s['ply'], 1)
        self.assertIn('engine_move', s)

    def test_long_game_respects_128_and_32kib(self):
        """150+ plies: ninguna lista >128 y wire ≤ 32 KiB."""
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        random.seed(42)
        ply = 0
        for _ in range(400):
            g = self.core.call('get_state', {'include_legal': True})
            check_json(g)
            self.assertLessEqual(wire_size(g), 32 * 1024)
            self.assertLessEqual(len(g['history_tail']), 128)
            self.assertEqual(g['legal'], [])
            self.assertIsInstance(g['legal_uci'], str)
            if g['status']['over']:
                self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
                continue
            moves = g['legal_uci'].split()
            self.assertLessEqual(len(moves), 218)
            r = self.core.call('move', {
                'uci': random.choice(moves),
                'comment': 'x' * min(40, ply % 60),
                'by': 'humano',
            })
            check_json(r)
            self.assertLessEqual(wire_size(r), 32 * 1024)
            ply = r['ply']
            if ply >= 150:
                break
        self.assertGreaterEqual(ply, 150)

    def test_max_legal_moves_as_string(self):
        """Posición con 218 legales: legal_uci es cadena; legal[] vacío."""
        # Inyectar FEN vía nuevo estado en data_dir (migración por history vacío + fen).
        import json
        fen = 'R6R/3Q4/1Q4Q1/4Q3/2Q4Q/Q4Q2/pp1Q4/kBNN1KB1 w - - 0 1'
        path = pathlib.Path(self.tmp.name) / 'estado.json'
        path.write_text(json.dumps({
            'history': [],
            'fen': fen,
            'tags': {'Event': 'Iris Chess', 'White': 'A', 'Black': 'B', 'Result': '*'},
            'opponent': 'humano',
            'human_side': 'blancas',
            'difficulty': 1,
            'control': 'humano',
            'style_pieces': 'iris',
            'style_board': 'tema',
            'last_comment': '',
            'pos_keys': [],
        }), encoding='utf-8')
        g = self.core.call('get_state', {'include_legal': True})
        check_json(g)
        self.assertEqual(g['legal'], [])
        self.assertEqual(g['legal_count'], 218)
        self.assertEqual(len(g['legal_uci'].split()), 218)
        self.assertLessEqual(wire_size(g), 32 * 1024)


    def test_iris_starts_with_control(self):
        """Elegir Iris como rival cede el control de inmediato."""
        s = self.core.call('new_game', {'opponent': 'iris', 'side': 'blancas', 'difficulty': 1})
        self.assertEqual(s['control'], 'ia')
        self.assertEqual(s['side_to_play'], 'humano')  # blancas = persona
        # Jugando negras: Iris abre; sin legales para la persona.
        s2 = self.core.call('new_game', {'opponent': 'iris', 'side': 'negras', 'difficulty': 1})
        self.assertEqual(s2['control'], 'ia')
        self.assertEqual(s2['side_to_play'], 'ia')
        self.assertEqual(s2['legal_uci'], '')
        self.assertEqual(s2['turn'], 'w')

    def test_export_pgn_final_result(self):
        """Copiar partida incluye 1-0/0-1/1/2-1/2, no '*' si terminó."""
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        for uci in ('f2f3', 'e7e5', 'g2g4', 'd8h4'):
            self.core.call('move', {'uci': uci, 'comment': '', 'by': 'humano'})
        p = self.core.call('export_pgn', {})
        self.assertEqual(p['result'], '0-1')
        self.assertIn('[Result "0-1"]', p['pgn'])
        self.assertTrue(p['pgn'].rstrip().endswith('0-1'))

    def test_history_tail_trimmed_for_32kib(self):
        """Comentarios con muchos emojis no rompen el tope de 32 KiB."""
        self.core.call('new_game', {'opponent': 'humano', 'side': 'blancas', 'difficulty': 1})
        emoji = '♟️♕♖♗♘♚' * 40  # denso en UTF-8
        # Rellenar historial largo con comentarios gordos vía estado.
        import json
        path = pathlib.Path(self.tmp.name) / 'estado.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        hist = []
        # Alternar jugadas legales simples desde la apertura (solo metadatos).
        ucis = ['e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4', 'g8f6'] * 20
        for i, uci in enumerate(ucis):
            hist.append({
                'uci': uci, 'san': uci, 'comment': emoji + str(i), 'by': 'humano',
            })
        data['history'] = hist
        data['fen'] = 'r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4'
        path.write_text(json.dumps(data), encoding='utf-8')
        g = self.core.call('get_state', {'include_legal': True})
        self.assertLessEqual(wire_size(g), 32 * 1024)
        check_json(g)

if __name__ == '__main__':
    unittest.main()
