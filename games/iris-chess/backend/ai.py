"""Rival integrado: alfa-beta con profundización iterativa y presupuesto de tiempo.

Stdlib. Sin SAN en la búsqueda (make_uci/unmake). Límite duro por defecto
~7,5 s para caber en los 15 s del worker (margen Windows)."""
from __future__ import annotations

import random
import time

import chess
from chess import Board, reset_san_calls

# Valores de material (centipeones).
VAL = {'P': 100, 'N': 320, 'B': 330, 'R': 500, 'Q': 900, 'K': 20000}

PST = {
    'P': [
         0,  0,  0,  0,  0,  0,  0,  0,
         5, 10, 10,-20,-20, 10, 10,  5,
         5, -5,-10,  0,  0,-10, -5,  5,
         0,  0,  0, 20, 20,  0,  0,  0,
         5,  5, 10, 25, 25, 10,  5,  5,
        10, 10, 20, 30, 30, 20, 10, 10,
        50, 50, 50, 50, 50, 50, 50, 50,
         0,  0,  0,  0,  0,  0,  0,  0,
    ],
    'N': [
       -50,-40,-30,-30,-30,-30,-40,-50,
       -40,-20,  0,  0,  0,  0,-20,-40,
       -30,  0, 10, 15, 15, 10,  0,-30,
       -30,  5, 15, 20, 20, 15,  5,-30,
       -30,  0, 15, 20, 20, 15,  0,-30,
       -30,  5, 10, 15, 15, 10,  5,-30,
       -40,-20,  0,  5,  5,  0,-20,-40,
       -50,-40,-30,-30,-30,-30,-40,-50,
    ],
    'B': [
       -20,-10,-10,-10,-10,-10,-10,-20,
       -10,  5,  0,  0,  0,  0,  5,-10,
       -10, 10, 10, 10, 10, 10, 10,-10,
       -10,  0, 10, 10, 10, 10,  0,-10,
       -10,  5,  5, 10, 10,  5,  5,-10,
       -10,  0,  5, 10, 10,  5,  0,-10,
       -10,  0,  0,  0,  0,  0,  0,-10,
       -20,-10,-10,-10,-10,-10,-10,-20,
    ],
    'R': [
         0,  0,  0,  5,  5,  0,  0,  0,
        -5,  0,  0,  0,  0,  0,  0, -5,
        -5,  0,  0,  0,  0,  0,  0, -5,
        -5,  0,  0,  0,  0,  0,  0, -5,
        -5,  0,  0,  0,  0,  0,  0, -5,
        -5,  0,  0,  0,  0,  0,  0, -5,
         5, 10, 10, 10, 10, 10, 10,  5,
         0,  0,  0,  0,  0,  0,  0,  0,
    ],
    'Q': [
       -20,-10,-10, -5, -5,-10,-10,-20,
       -10,  0,  0,  0,  0,  0,  0,-10,
       -10,  0,  5,  5,  5,  5,  0,-10,
        -5,  0,  5,  5,  5,  5,  0, -5,
         0,  0,  5,  5,  5,  5,  0, -5,
       -10,  5,  5,  5,  5,  5,  0,-10,
       -10,  0,  5,  0,  0,  0,  0,-10,
       -20,-10,-10, -5, -5,-10,-10,-20,
    ],
    'K': [
       -30,-40,-40,-50,-50,-40,-40,-30,
       -30,-40,-40,-50,-50,-40,-40,-30,
       -30,-40,-40,-50,-50,-40,-40,-30,
       -30,-40,-40,-50,-50,-40,-40,-30,
       -20,-30,-30,-40,-40,-30,-30,-20,
       -10,-20,-20,-20,-20,-20,-20,-10,
        20, 20,  0,  0,  0,  0, 20, 20,
        20, 30, 10,  0,  0, 10, 30, 20,
    ],
}

MAX_DEPTH = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}
DEFAULT_BUDGET = {1: 0.35, 2: 1.2, 3: 3.5, 4: 6.0, 5: 7.5}
MATE = 100000


def evaluate(board: Board) -> int:
    score = 0
    for i, p in enumerate(board.sq):
        if not p:
            continue
        v = VAL[p.upper()]
        pst = PST[p.upper()]
        idx = i if p.isupper() else (i ^ 56)
        s = v + pst[idx]
        score += s if p.isupper() else -s
    if board.in_check():
        score += -18 if board.turn == 'w' else 18
    return score


def _mvv_lva(board: Board, moves):
    def key(m):
        to = (ord(m['to'][0]) - 97) + (int(m['to'][1]) - 1) * 8
        cap = board.sq[to]
        frm = (ord(m['from'][0]) - 97) + (int(m['from'][1]) - 1) * 8
        attacker = board.sq[frm]
        if cap:
            return (0, -VAL.get(cap.upper(), 0), VAL.get(attacker.upper(), 0) if attacker else 0)
        if m.get('promo'):
            return (1, -VAL.get(m['promo'].upper(), 0), 0)
        return (2, 0, 0)
    return sorted(moves, key=key)


class _Deadline(Exception):
    pass


class _Searcher:
    def __init__(self, deadline: float):
        self.deadline = deadline
        self.nodes = 0
        self.tt = {}

    def _check(self):
        self.nodes += 1
        if (self.nodes & 127) == 0 and time.perf_counter() >= self.deadline:
            raise _Deadline()

    def search(self, board: Board, depth: int, alpha: int, beta: int, ply: int) -> int:
        self._check()
        moves = board.legal_moves(san=False)
        if not moves:
            if board.in_check():
                return (-MATE + ply) if board.turn == 'w' else (MATE - ply)
            return 0
        if board.half >= 100 or board._insufficient():
            return 0
        if board.fens.count(board._pos_key()) >= 3:
            return 0

        if depth <= 0:
            return evaluate(board)

        key = board._pos_key() + '|' + board.turn
        entry = self.tt.get(key)
        if entry and entry[0] >= depth:
            d, sc, flag, _u = entry
            if flag == 0:
                return sc
            if flag == 1:
                alpha = max(alpha, sc)
            elif flag == 2:
                beta = min(beta, sc)
            if alpha >= beta:
                return sc

        maximizing = board.turn == 'w'
        best_uci = moves[0]['uci']
        best = -10 ** 9 if maximizing else 10 ** 9
        alpha0, beta0 = alpha, beta
        for m in _mvv_lva(board, moves):
            tok = board.make_uci(m['uci'])
            try:
                sc = self.search(board, depth - 1, alpha, beta, ply + 1)
            finally:
                board.unmake(tok)
            if maximizing:
                if sc > best:
                    best, best_uci = sc, m['uci']
                alpha = max(alpha, best)
            else:
                if sc < best:
                    best, best_uci = sc, m['uci']
                beta = min(beta, best)
            if beta <= alpha:
                break

        flag = 0
        if best <= alpha0:
            flag = 2
        elif best >= beta0:
            flag = 1
        self.tt[key] = (depth, best, flag, best_uci)
        return best


def choose_move(board: Board, difficulty: int = 3, budget_s: float | None = None) -> dict | None:
    """Elige UCI para el bando que mueve. Respeta presupuesto de tiempo."""
    root_moves = board.legal_moves(san=False)
    if not root_moves:
        return None
    diff = max(1, min(5, int(difficulty)))
    max_d = MAX_DEPTH.get(diff, 3)
    budget = DEFAULT_BUDGET.get(diff, 3.5) if budget_s is None else float(budget_s)
    deadline = time.perf_counter() + max(0.05, budget)
    maximizing = board.turn == 'w'

    reset_san_calls()
    san_before = chess.SAN_CALLS

    ordered = _mvv_lva(board, root_moves)
    best_move = ordered[0]
    best_score = -10 ** 9 if maximizing else 10 ** 9
    reached = 0
    nodes = 0

    for depth in range(1, max_d + 1):
        if time.perf_counter() >= deadline:
            break
        searcher = _Searcher(deadline)
        ordered = [best_move] + [m for m in ordered if m['uci'] != best_move['uci']]
        try:
            local_best = best_move
            local_score = -10 ** 9 if maximizing else 10 ** 9
            near = []
            alpha, beta = -10 ** 9, 10 ** 9
            for m in ordered:
                tok = board.make_uci(m['uci'])
                try:
                    sc = searcher.search(board, depth - 1, alpha, beta, 1)
                finally:
                    board.unmake(tok)
                if maximizing:
                    if sc > local_score:
                        local_score, local_best = sc, m
                        near = [(sc, m)]
                        alpha = max(alpha, sc)
                    elif sc >= local_score - 12:
                        near.append((sc, m))
                else:
                    if sc < local_score:
                        local_score, local_best = sc, m
                        near = [(sc, m)]
                        beta = min(beta, sc)
                    elif sc <= local_score + 12:
                        near.append((sc, m))
            best_move, best_score = local_best, local_score
            reached = depth
            nodes = searcher.nodes
            # Azar solo en niveles 1–2 (en 3+ las cotas αβ no son valores exactos).
            if diff <= 2 and len(near) > 1:
                top = local_score
                pool = [m for sc, m in near if abs(sc - top) <= 12]
                if pool:
                    best_move = random.choice(pool)
        except _Deadline:
            nodes = searcher.nodes
            break

    if chess.SAN_CALLS != san_before:
        raise RuntimeError('SAN generado dentro de la búsqueda (%d llamadas)' % (chess.SAN_CALLS - san_before))

    # SAN solo para la jugada elegida (respuesta al usuario).
    full = {m['uci']: m for m in board.legal_moves(san=True)}
    san = full.get(best_move['uci'], {}).get('san') or best_move['uci']
    return {
        'uci': best_move['uci'],
        'san': san,
        'score': best_score,
        'depth': reached,
        'nodes': nodes,
        'budget_s': budget,
    }
