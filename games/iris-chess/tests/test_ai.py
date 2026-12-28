"""Pruebas del rival integrado: sin SAN en búsqueda, niveles 3+ no blandan."""
import itertools
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
BACKEND = HERE.parent / 'backend'
sys.path.insert(0, str(BACKEND))

import chess  # noqa: E402
import ai  # noqa: E402


class AiTests(unittest.TestCase):
    def test_search_does_not_compute_san(self):
        b = chess.Board()
        chess.reset_san_calls()
        before = chess.SAN_CALLS
        # Monkey: fail if _sans runs during choose before final.
        calls = []
        orig = chess.Board._sans

        def counted(self, moves):
            calls.append(len(moves))
            return orig(self, moves)

        chess.Board._sans = counted
        try:
            r = ai.choose_move(b, 3, budget_s=0.45)
        finally:
            chess.Board._sans = orig
        self.assertIsNotNone(r)
        # Solo la SAN final de la jugada elegida (1 llamada).
        self.assertEqual(len(calls), 1)
        self.assertEqual(chess.SAN_CALLS, before + 1)

    def test_levels_4_5_deeper_than_3(self):
        # Reloj propio: cada mirada cuenta 0,1 s, así el resultado no depende de la carga del PC.
        ticks = itertools.count()
        depths = {}
        with mock.patch.object(ai, 'time', SimpleNamespace(perf_counter=lambda: next(ticks) / 10)):
            for d in (3, 4, 5):
                depths[d] = ai.choose_move(chess.Board(), d)['depth']
        self.assertGreaterEqual(depths[3], 2)
        self.assertGreater(depths[4], depths[3])
        self.assertGreaterEqual(depths[5], depths[3])

    def test_level3_plus_never_blunders_hanging_queen(self):
        """Peón puede comer dama colgando; L3+ no elige otra cosa.

        FEN: rey a8, dama d5 negra, peón c4 y rey a1 blancas. Blancas mueven.
        Única jugada que gana material: c4d5.
        """
        fen = 'k7/8/8/3q4/2P5/8/8/K7 w - - 0 1'
        for level in (3, 4, 5):
            for _ in range(8):
                b = chess.Board(fen)
                r = ai.choose_move(b, level, budget_s=1.5 if level < 5 else 2.5)
                self.assertEqual(
                    r['uci'], 'c4d5',
                    'nivel %d eligió %s (score=%s)' % (level, r['uci'], r.get('score')),
                )

    def test_make_unmake_preserves_fen(self):
        b = chess.Board()
        fen0 = b.fen()
        for m in b.legal_moves(san=False):
            tok = b.make_uci(m['uci'])
            self.assertNotEqual(b.fen(), fen0)
            b.unmake(tok)
            self.assertEqual(b.fen(), fen0)


if __name__ == '__main__':
    unittest.main()
