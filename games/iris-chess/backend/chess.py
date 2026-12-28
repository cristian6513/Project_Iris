"""Reglas de ajedrez (stdlib). FEN, jugadas legales, jaque/mate/ahogado,
enroque, al paso, promoción, tablas (50 jugadas, triple repetición, material
insuficiente) y PGN. Sin dependencias."""
from __future__ import annotations

START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'

# Valores para tablas por material insuficiente.
MINOR = frozenset('nbNB')
FILES = 'abcdefgh'
PROMO = 'qrbn'

# Contador de generación SAN (para pruebas: la búsqueda no debe incrementarlo).
SAN_CALLS = 0


def reset_san_calls():
    global SAN_CALLS
    SAN_CALLS = 0
PIECE_NAMES = {
    'K': 'rey', 'Q': 'dama', 'R': 'torre', 'B': 'alfil', 'N': 'caballo', 'P': 'peón',
    'k': 'rey', 'q': 'dama', 'r': 'torre', 'b': 'alfil', 'n': 'caballo', 'p': 'peón',
}


def sq(name: str) -> int:
    """'e4' → 0..63 (a1=0)."""
    if len(name) != 2 or name[0] not in FILES or name[1] not in '12345678':
        raise ValueError('casilla no válida')
    return FILES.index(name[0]) + (int(name[1]) - 1) * 8


def name(i: int) -> str:
    return FILES[i % 8] + str(i // 8 + 1)


def _on(i: int) -> bool:
    return 0 <= i < 64


class Board:
    __slots__ = (
        'sq', 'turn', 'castling', 'ep', 'half', 'full', 'history', 'fens',
        'start_fen', 'tags',
    )

    def __init__(self, fen: str = START_FEN):
        self.reset(fen)

    def reset(self, fen: str = START_FEN):
        parts = fen.strip().split()
        if len(parts) != 6:
            raise ValueError('FEN incompleto')
        rows = parts[0].split('/')
        if len(rows) != 8:
            raise ValueError('FEN de tablero inválido')
        squares = [None] * 64
        for r, row in enumerate(rows):
            f = 0
            for ch in row:
                if ch.isdigit():
                    f += int(ch)
                else:
                    if ch not in 'KQRBNPkqrbnp' or f >= 8:
                        raise ValueError('FEN de pieza inválido')
                    squares[(7 - r) * 8 + f] = ch
                    f += 1
            if f != 8:
                raise ValueError('fila FEN incompleta')
        self.sq = squares
        self.turn = parts[1]
        if self.turn not in ('w', 'b'):
            raise ValueError('turno FEN inválido')
        self.castling = parts[2] if parts[2] != '-' else ''
        for ch in self.castling:
            if ch not in 'KQkq':
                raise ValueError('enroque FEN inválido')
        self.ep = None if parts[3] == '-' else sq(parts[3])
        self.half = int(parts[4])
        self.full = int(parts[5])
        if self.half < 0 or self.full < 1:
            raise ValueError('contadores FEN inválidos')
        self.history = []  # lista de dicts de jugada
        self.fens = [self._pos_key()]  # para triple repetición
        self.start_fen = fen.strip()
        self.tags = {
            'Event': 'Iris Chess', 'Site': 'IRIS OS', 'Date': '????.??.??',
            'Round': '-', 'White': 'Blancas', 'Black': 'Negras', 'Result': '*',
        }

    def copy(self) -> 'Board':
        b = Board.__new__(Board)
        b.sq = self.sq[:]
        b.turn = self.turn
        b.castling = self.castling
        b.ep = self.ep
        b.half = self.half
        b.full = self.full
        b.history = [dict(h) for h in self.history]
        b.fens = self.fens[:]
        b.start_fen = self.start_fen
        b.tags = dict(self.tags)
        return b

    def fen(self) -> str:
        rows = []
        for r in range(7, -1, -1):
            empty = 0
            row = ''
            for f in range(8):
                p = self.sq[r * 8 + f]
                if p is None:
                    empty += 1
                else:
                    if empty:
                        row += str(empty)
                        empty = 0
                    row += p
            if empty:
                row += str(empty)
            rows.append(row)
        ep = '-' if self.ep is None else name(self.ep)
        castle = self.castling or '-'
        return f"{'/'.join(rows)} {self.turn} {castle} {ep} {self.half} {self.full}"

    def _pos_key(self) -> str:
        """Clave de posición para repetición (sin contadores)."""
        ep = '-' if self.ep is None else name(self.ep)
        return f"{self.fen().rsplit(' ', 2)[0]}"  # board turn castling ep

    def piece_at(self, i: int):
        return self.sq[i]

    def color_of(self, p: str) -> str:
        return 'w' if p.isupper() else 'b'

    def king_sq(self, color: str) -> int:
        target = 'K' if color == 'w' else 'k'
        for i, p in enumerate(self.sq):
            if p == target:
                return i
        raise ValueError('rey ausente')

    def _attacked(self, target: int, by: str) -> bool:
        """¿La casilla target está atacada por el bando `by`?"""
        enemy = by
        # Peones
        if enemy == 'w':
            for df in (-1, 1):
                s = target - 8 + df
                if _on(s) and (target % 8 + df) in range(8) and self.sq[s] == 'P':
                    return True
        else:
            for df in (-1, 1):
                s = target + 8 + df
                if _on(s) and (target % 8 + df) in range(8) and self.sq[s] == 'p':
                    return True
        # Caballos
        for d in (-17, -15, -10, -6, 6, 10, 15, 17):
            s = target + d
            if not _on(s):
                continue
            if abs((s % 8) - (target % 8)) > 2:
                continue
            p = self.sq[s]
            if p and self.color_of(p) == enemy and p.upper() == 'N':
                return True
        # Rey
        for d in (-9, -8, -7, -1, 1, 7, 8, 9):
            s = target + d
            if not _on(s) or abs((s % 8) - (target % 8)) > 1:
                continue
            p = self.sq[s]
            if p and self.color_of(p) == enemy and p.upper() == 'K':
                return True
        # Torres / damas (líneas)
        for d in (-8, 8, -1, 1):
            s = target + d
            while _on(s):
                if abs((s % 8) - ((s - d) % 8)) > 1:
                    break
                p = self.sq[s]
                if p:
                    if self.color_of(p) == enemy and p.upper() in 'RQ':
                        return True
                    break
                s += d
        # Alfiles / damas (diagonales)
        for d in (-9, -7, 7, 9):
            s = target + d
            while _on(s):
                if abs((s % 8) - ((s - d) % 8)) != 1:
                    break
                p = self.sq[s]
                if p:
                    if self.color_of(p) == enemy and p.upper() in 'BQ':
                        return True
                    break
                s += d
        return False

    def in_check(self, color: str | None = None) -> bool:
        color = color or self.turn
        return self._attacked(self.king_sq(color), 'b' if color == 'w' else 'w')

    def _gen_pseudo(self, color: str):
        """Genera jugadas pseudo-legales como (from, to, promo|None)."""
        for i, p in enumerate(self.sq):
            if not p or self.color_of(p) != color:
                continue
            kind = p.upper()
            f = i % 8
            r = i // 8
            if kind == 'P':
                step = 1 if color == 'w' else -1
                start = 1 if color == 'w' else 6
                last = 7 if color == 'w' else 0
                nxt = i + 8 * step
                if _on(nxt) and self.sq[nxt] is None:
                    if nxt // 8 == last:
                        for pr in PROMO:
                            yield i, nxt, pr
                    else:
                        yield i, nxt, None
                        if r == start:
                            nxt2 = i + 16 * step
                            if self.sq[nxt2] is None:
                                yield i, nxt2, None
                for df in (-1, 1):
                    tf = f + df
                    if tf not in range(8):
                        continue
                    t = i + 8 * step + df
                    if not _on(t):
                        continue
                    cap = self.sq[t]
                    if cap and self.color_of(cap) != color:
                        if t // 8 == last:
                            for pr in PROMO:
                                yield i, t, pr
                        else:
                            yield i, t, None
                    elif self.ep is not None and t == self.ep:
                        yield i, t, None
            elif kind == 'N':
                for d in (-17, -15, -10, -6, 6, 10, 15, 17):
                    t = i + d
                    if not _on(t) or abs((t % 8) - f) > 2:
                        continue
                    cap = self.sq[t]
                    if cap is None or self.color_of(cap) != color:
                        yield i, t, None
            elif kind == 'K':
                for d in (-9, -8, -7, -1, 1, 7, 8, 9):
                    t = i + d
                    if not _on(t) or abs((t % 8) - f) > 1:
                        continue
                    cap = self.sq[t]
                    if cap is None or self.color_of(cap) != color:
                        yield i, t, None
                # Enroque
                if color == 'w' and i == 4:
                    if 'K' in self.castling and self.sq[5] is None and self.sq[6] is None:
                        yield i, 6, None
                    if 'Q' in self.castling and self.sq[3] is None and self.sq[2] is None and self.sq[1] is None:
                        yield i, 2, None
                if color == 'b' and i == 60:
                    if 'k' in self.castling and self.sq[61] is None and self.sq[62] is None:
                        yield i, 62, None
                    if 'q' in self.castling and self.sq[59] is None and self.sq[58] is None and self.sq[57] is None:
                        yield i, 58, None
            else:
                deltas = {
                    'B': (-9, -7, 7, 9),
                    'R': (-8, 8, -1, 1),
                    'Q': (-9, -7, 7, 9, -8, 8, -1, 1),
                }[kind]
                for d in deltas:
                    t = i + d
                    while _on(t):
                        prev = t - d
                        # Impide envolver el tablero por los bordes.
                        if abs((t % 8) - (prev % 8)) > 1:
                            break
                        cap = self.sq[t]
                        if cap is None:
                            yield i, t, None
                        else:
                            if self.color_of(cap) != color:
                                yield i, t, None
                            break
                        t += d

    def _is_castle_legal(self, frm: int, to: int, color: str) -> bool:
        enemy = 'b' if color == 'w' else 'w'
        if self._attacked(frm, enemy):
            return False
        mid = (frm + to) // 2
        if self._attacked(mid, enemy) or self._attacked(to, enemy):
            return False
        return True

    def legal_moves(self, san=True):
        """Lista de jugadas legales como dicts {from,to,promo,uci[,san]}."""
        color = self.turn
        out = []
        for frm, to, promo in self._gen_pseudo(color):
            # Enroque: casillas libres de jaque
            if self.sq[frm].upper() == 'K' and abs(frm - to) == 2:
                if not self._is_castle_legal(frm, to, color):
                    continue
            try:
                tok = self.make_raw(frm, to, promo)
            except ValueError:
                continue
            illegal = self.in_check(color)
            self.unmake(tok)
            if illegal:
                continue
            uci = name(frm) + name(to) + (promo or '')
            out.append({'from': name(frm), 'to': name(to), 'promo': promo or '', 'uci': uci})
        if san:
            sans = self._sans(out)
            for m, s in zip(out, sans):
                m['san'] = s
        return out

    def make_raw(self, frm: int, to: int, promo=None):
        """Aplica una jugada sin SAN ni validación; devuelve token para unmake."""
        snap = (self.sq[:], self.turn, self.castling, self.ep, self.half, self.full, len(self.fens))
        self._apply(frm, to, promo, record=False)
        self.fens.append(self._pos_key())
        return snap

    def make_uci(self, uci: str):
        """Aplica UCI ya legal sin regenerar legales ni SAN (búsqueda)."""
        uci = uci.strip().lower()
        frm, to = sq(uci[:2]), sq(uci[2:4])
        promo = uci[4] if len(uci) == 5 else None
        return self.make_raw(frm, to, promo)

    def unmake(self, snap):
        """Deshace un make_raw/make_uci."""
        squares, turn, castling, ep, half, full, flen = snap
        self.sq[:] = squares
        self.turn = turn
        self.castling = castling
        self.ep = ep
        self.half = half
        self.full = full
        del self.fens[flen:]

    def _apply(self, frm: int, to: int, promo, record=True):
        p = self.sq[frm]
        if not p:
            raise ValueError('origen vacío')
        color = self.color_of(p)
        captured = self.sq[to]
        ep_cap = None
        castle = None
        # Al paso
        if p.upper() == 'P' and self.ep is not None and to == self.ep and captured is None:
            ep_cap = to - 8 if color == 'w' else to + 8
            captured = self.sq[ep_cap]
            self.sq[ep_cap] = None
        # Enroque: mover torre
        if p.upper() == 'K' and abs(frm - to) == 2:
            if to > frm:  # corto
                rf, rt = (frm + 3, frm + 1)
                castle = 'O-O'
            else:
                rf, rt = (frm - 4, frm - 1)
                castle = 'O-O-O'
            self.sq[rt] = self.sq[rf]
            self.sq[rf] = None
        self.sq[to] = p
        self.sq[frm] = None
        # Promoción
        if p.upper() == 'P' and promo:
            self.sq[to] = promo.upper() if color == 'w' else promo.lower()
        elif p.upper() == 'P' and (to // 8) in (0, 7):
            raise ValueError('falta promoción')
        # Derechos de enroque
        castle_rights = self.castling
        if p == 'K':
            castle_rights = castle_rights.replace('K', '').replace('Q', '')
        elif p == 'k':
            castle_rights = castle_rights.replace('k', '').replace('q', '')
        elif p == 'R':
            if frm == 0:
                castle_rights = castle_rights.replace('Q', '')
            elif frm == 7:
                castle_rights = castle_rights.replace('K', '')
        elif p == 'r':
            if frm == 56:
                castle_rights = castle_rights.replace('q', '')
            elif frm == 63:
                castle_rights = castle_rights.replace('k', '')
        if captured == 'R':
            if to == 0:
                castle_rights = castle_rights.replace('Q', '')
            elif to == 7:
                castle_rights = castle_rights.replace('K', '')
        elif captured == 'r':
            if to == 56:
                castle_rights = castle_rights.replace('q', '')
            elif to == 63:
                castle_rights = castle_rights.replace('k', '')
        self.castling = castle_rights
        # EP objetivo
        if p.upper() == 'P' and abs(to - frm) == 16:
            self.ep = (frm + to) // 2
        else:
            self.ep = None
        # Contadores
        if p.upper() == 'P' or captured:
            self.half = 0
        else:
            self.half += 1
        if color == 'b':
            self.full += 1
        self.turn = 'b' if color == 'w' else 'w'
        if record:
            entry = {
                'from': name(frm), 'to': name(to), 'promo': promo or '',
                'uci': name(frm) + name(to) + (promo or ''),
                'piece': p, 'captured': captured, 'ep_cap': name(ep_cap) if ep_cap is not None else '',
                'castle': castle or '', 'fen_after': self.fen(),
            }
            self.history.append(entry)
            self.fens.append(self._pos_key())
            return entry
        return None

    def push_uci(self, uci: str, comment: str = ''):
        uci = uci.strip().lower()
        if len(uci) not in (4, 5):
            raise ValueError('UCI no válida')
        frm, to = sq(uci[:2]), sq(uci[2:4])
        promo = uci[4] if len(uci) == 5 else None
        if promo and promo not in PROMO:
            raise ValueError('promoción no válida')
        legal = {m['uci']: m for m in self.legal_moves()}
        if uci not in legal:
            raise ValueError('jugada ilegal')
        entry = self._apply(frm, to, promo, record=True)
        entry['san'] = legal[uci]['san']
        entry['comment'] = (comment or '')[:280]
        # Actualizar el último de history con san/comment
        self.history[-1] = entry
        return entry

    def push_san(self, san: str, comment: str = ''):
        san = san.strip()
        for m in self.legal_moves():
            if m['san'] == san or m['san'].rstrip('+#') == san.rstrip('+#'):
                return self.push_uci(m['uci'], comment)
        raise ValueError('SAN no encontrada')

    def undo(self):
        if not self.history:
            raise ValueError('nada que deshacer')
        # Reconstruir desde start_fen + history[:-1]
        moves = self.history[:-1]
        comments = [(h.get('comment') or '') for h in moves]
        tags = dict(self.tags)
        self.reset(self.start_fen)
        self.tags = tags
        for h, c in zip(moves, comments):
            self.push_uci(h['uci'], c)
        return True

    def status(self) -> dict:
        legal = self.legal_moves(san=False)
        check = self.in_check()
        result = '*'
        reason = ''
        if not legal:
            if check:
                result = '0-1' if self.turn == 'w' else '1-0'
                reason = 'mate'
            else:
                result = '1/2-1/2'
                reason = 'ahogado'
        elif self.half >= 100:
            result = '1/2-1/2'
            reason = '50_jugadas'
        elif self._insufficient():
            result = '1/2-1/2'
            reason = 'material'
        elif self.fens.count(self._pos_key()) >= 3:
            result = '1/2-1/2'
            reason = 'repeticion'
        self.tags['Result'] = result
        return {
            'over': result != '*',
            'result': result,
            'reason': reason,
            'check': check,
            'to_move': self.turn,
            'legal_count': len(legal),
        }

    def _insufficient(self) -> bool:
        pieces = [p for p in self.sq if p]
        non_king = [p for p in pieces if p.upper() != 'K']
        if not non_king:
            return True
        if len(non_king) == 1 and non_king[0].upper() in 'NB':
            return True
        if len(non_king) == 2 and set(p.upper() for p in non_king) == {'B'}:
            # Alfiles del mismo color de casilla
            bis = [i for i, p in enumerate(self.sq) if p and p.upper() == 'B']
            if len(bis) == 2:
                c0 = (bis[0] % 8 + bis[0] // 8) % 2
                c1 = (bis[1] % 8 + bis[1] // 8) % 2
                if c0 == c1:
                    return True
        return False

    def _sans(self, moves):
        global SAN_CALLS
        SAN_CALLS += 1
        """Asigna SAN a cada jugada legal (con desambiguación)."""
        # Agrupar por (pieza, destino, promo)
        groups = {}
        for m in moves:
            frm = sq(m['from'])
            p = self.sq[frm]
            key = (p.upper(), m['to'], m['promo'])
            groups.setdefault(key, []).append(m)
        out = []
        for m in moves:
            frm = sq(m['from'])
            to = sq(m['to'])
            p = self.sq[frm]
            # Enroque
            if p.upper() == 'K' and abs(frm - to) == 2:
                san = 'O-O' if to > frm else 'O-O-O'
            elif p.upper() == 'P':
                if frm % 8 != to % 8:  # captura
                    san = FILES[frm % 8] + 'x' + m['to']
                else:
                    san = m['to']
                if m['promo']:
                    san += '=' + m['promo'].upper()
            else:
                san = p.upper()
                peers = groups[(p.upper(), m['to'], m['promo'])]
                if len(peers) > 1:
                    same_file = [x for x in peers if x['from'][0] == m['from'][0]]
                    same_rank = [x for x in peers if x['from'][1] == m['from'][1]]
                    if len(same_file) == 1:
                        san += m['from'][0]
                    elif len(same_rank) == 1:
                        san += m['from'][1]
                    else:
                        san += m['from']
                cap = self.sq[to] or (
                    p.upper() == 'P' and self.ep is not None and to == self.ep
                )
                # Para no-peón:
                if self.sq[to]:
                    san += 'x'
                san += m['to']
                if m['promo']:
                    san += '=' + m['promo'].upper()
            # Sufijo jaque/mate: aplicar y mirar
            b = self.copy()
            b._apply(frm, to, m['promo'] or None, record=False)
            if b.in_check():
                if not b.legal_moves():
                    san += '#'
                else:
                    san += '+'
            out.append(san)
        return out

    def ascii(self) -> str:
        rows = []
        for r in range(7, -1, -1):
            row = []
            for f in range(8):
                p = self.sq[r * 8 + f]
                row.append(p or '.')
            rows.append('%d %s' % (r + 1, ' '.join(row)))
        rows.append('  a b c d e f g h')
        return '\n'.join(rows)

    def pgn(self) -> str:
        tags = self.tags
        header = '\n'.join('[%s "%s"]' % (k, tags[k]) for k in
                           ('Event', 'Site', 'Date', 'Round', 'White', 'Black', 'Result'))
        # Reconstruir SAN desde start
        b = Board(self.start_fen)
        parts = []
        for i, h in enumerate(self.history):
            if i % 2 == 0:
                parts.append('%d.' % (i // 2 + 1))
            # Buscar SAN
            legal = {m['uci']: m['san'] for m in b.legal_moves()}
            san = h.get('san') or legal.get(h['uci'], h['uci'])
            parts.append(san)
            if h.get('comment'):
                parts.append('{%s}' % h['comment'].replace('}', ''))
            b.push_uci(h['uci'])
        parts.append(tags.get('Result', '*'))
        # Envolver a ~72 columnas
        body, line, n = [], [], 0
        for p in parts:
            if n + len(p) + 1 > 72:
                body.append(' '.join(line))
                line, n = [p], len(p)
            else:
                line.append(p)
                n += len(p) + 1
        if line:
            body.append(' '.join(line))
        return header + '\n\n' + '\n'.join(body) + '\n'

    def perft(self, depth: int) -> int:
        if depth == 0:
            return 1
        n = 0
        for m in self.legal_moves():
            b = self.copy()
            b.push_uci(m['uci'])
            n += b.perft(depth - 1)
        return n
