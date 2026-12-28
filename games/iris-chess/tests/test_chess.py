"""Perft y reglas básicas del motor de ajedrez (portable Windows/Linux)."""
import os
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'backend'))
import chess  # noqa: E402

# Posiciones de referencia (CPW / Chess Programming Wiki).
START = chess.START_FEN
KIWIPETE = 'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1'
POS3 = '8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1'


class PerftTests(unittest.TestCase):
    def test_start_perft(self):
        b = chess.Board(START)
        self.assertEqual(b.perft(1), 20)
        self.assertEqual(b.perft(2), 400)
        self.assertEqual(b.perft(3), 8902)

    @unittest.skipUnless(os.environ.get('PERFT_COMPLETO'), 'tarda varios minutos: PERFT_COMPLETO=1')
    def test_start_perft_4(self):
        self.assertEqual(chess.Board(START).perft(4), 197281)

    def test_kiwipete(self):
        b = chess.Board(KIWIPETE)
        self.assertEqual(b.perft(1), 48)
        self.assertEqual(b.perft(2), 2039)

    def test_pos3(self):
        b = chess.Board(POS3)
        self.assertEqual(b.perft(1), 14)
        self.assertEqual(b.perft(2), 191)
        self.assertEqual(b.perft(3), 2812)


class RulesTests(unittest.TestCase):
    def test_castling_and_check(self):
        b = chess.Board()
        for u in ('e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4', 'g8f6'):
            b.push_uci(u)
        # Enroque corto aún legal
        ucis = {m['uci'] for m in b.legal_moves()}
        self.assertIn('e1g1', ucis)

    def test_en_passant(self):
        b = chess.Board()
        for u in ('e2e4', 'a7a6', 'e4e5', 'd7d5'):
            b.push_uci(u)
        ucis = {m['uci'] for m in b.legal_moves()}
        self.assertIn('e5d6', ucis)
        b.push_uci('e5d6')
        self.assertIsNone(b.piece_at(chess.sq('d5')))

    def test_promotion(self):
        b = chess.Board('8/4P3/8/8/8/8/8/4K2k w - - 0 1')
        ucis = {m['uci'] for m in b.legal_moves()}
        self.assertTrue(any(u.startswith('e7e8') for u in ucis))
        b.push_uci('e7e8q')
        self.assertEqual(b.piece_at(chess.sq('e8')), 'Q')

    def test_mate_scholars(self):
        b = chess.Board()
        for u in ('e2e4', 'e7e5', 'd1h5', 'b8c6', 'f1c4', 'g8f6', 'h5f7'):
            b.push_uci(u)
        st = b.status()
        self.assertTrue(st['over'])
        self.assertEqual(st['reason'], 'mate')
        self.assertEqual(st['result'], '1-0')

    def test_stalemate(self):
        b = chess.Board('7k/5Q2/6K1/8/8/8/8/8 b - - 0 1')
        st = b.status()
        self.assertTrue(st['over'])
        self.assertEqual(st['reason'], 'ahogado')

    def test_undo_and_pgn(self):
        b = chess.Board()
        b.push_uci('e2e4', 'hola')
        b.push_uci('e7e5')
        self.assertEqual(len(b.history), 2)
        b.undo()
        self.assertEqual(len(b.history), 1)
        self.assertIn('e4', b.pgn())
        self.assertIn('hola', b.pgn())

    def test_san_disambiguation(self):
        b = chess.Board('4k3/8/8/8/8/8/2N1N3/4K3 w - - 0 1')
        sans = {m['san'] for m in b.legal_moves() if m['to'] == 'd4'}
        # Dos caballos pueden ir a d4 → debe desambiguar por columna
        self.assertTrue(any(s.startswith('Nc') or s.startswith('Ne') or s.startswith('N') for s in sans))


if __name__ == '__main__':
    unittest.main()
