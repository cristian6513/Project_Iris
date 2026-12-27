// node --test tests/js — lo que enseña el panel lateral en 0.4.0: notación española, filas de
// jugadas, capturas y material, el rey en jaque y el resultado para quien juega.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spanishSan, moveRows, capturedFrom, kingSquare, resultText, PIECE_GLYPH } from '../../ui/model.js';

test('spanishSan: Rey, Dama, Torre, Alfil y Caballo; casillas y enroques sin cambios', () => {
  assert.equal(spanishSan('Nxe4'), 'Cxe4');
  assert.equal(spanishSan('Bb5+'), 'Ab5+');
  assert.equal(spanishSan('Rae1'), 'Tae1');
  assert.equal(spanishSan('Qh5#'), 'Dh5#');
  assert.equal(spanishSan('Kf1'), 'Rf1');
  assert.equal(spanishSan('exd8=Q+'), 'exd8=D+');
  assert.equal(spanishSan('O-O-O'), 'O-O-O');
  assert.equal(spanishSan('b4'), 'b4', 'la columna b no es un alfil');
  assert.equal(spanishSan(''), '');
});

test('moveRows: dos columnas con el ply de cada media jugada', () => {
  assert.deepEqual(moveRows('1. e4 e5 2. Nf3'), [
    { n: 1, white: 'e4', black: 'e5', whitePly: 0, blackPly: 1 },
    { n: 2, white: 'Nf3', black: '', whitePly: 2, blackPly: 3 },
  ]);
  assert.deepEqual(moveRows(''), []);
  // Recortada por delante (cadena de más de 8000 caracteres): lo que va antes del primer número se descarta.
  assert.deepEqual(moveRows('Nc6 41. Kg2 Kf7').map((r) => r.n), [41]);
});

test('capturedFrom: lo que cada bando capturó y la ventaja de material', () => {
  assert.deepEqual(capturedFrom('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'), { white: [], black: [], diff: 0 });
  // Las negras capturaron un peón (Cxe4).
  assert.deepEqual(capturedFrom('r1bqkb1r/pppp1ppp/2n5/1B2p3/4n3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4'), { white: [], black: ['P'], diff: -1 });
  // Las blancas ganaron una dama por un caballo.
  const r = capturedFrom('rnb1kbnr/pppppppp/8/8/8/8/PPPPPPPP/R1BQKBNR w KQkq - 0 1');
  assert.deepEqual(r.white, ['Q']);
  assert.deepEqual(r.black, ['N']);
  assert.equal(r.diff, 6);
  // Coronar no cuenta como captura: una dama de más no da piezas negativas.
  assert.deepEqual(capturedFrom('QQ2k3/8/8/8/8/8/1PPPPPPP/RNB1KBNR w KQ - 0 1').black, ['P']);
  assert.equal(PIECE_GLYPH.N, '♞');
});

test('kingSquare: dónde está el rey de cada color', () => {
  const start = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
  assert.equal(kingSquare(start, 'w'), 'e1');
  assert.equal(kingSquare(start, 'b'), 'e8');
  assert.equal(kingSquare('8/8/8/8/8/8/8/6k1 b - - 0 1', 'b'), 'g1');
  assert.equal(kingSquare('8/8/8/8/8/8/8/8 w - - 0 1', 'w'), null);
});

test('resultText: ganaste, ganó Iris, ganó el rival, dos personas y tablas', () => {
  const mate = (result, extra) => resultText({ status: { over: true, reason: 'mate', result }, human_side: 'blancas', opponent: 'iris', ...extra });
  assert.deepEqual(mate('1-0'), { title: 'Jaque mate', text: '¡Ganaste!' });
  assert.deepEqual(mate('0-1'), { title: 'Jaque mate', text: 'Ganó Iris.' });
  assert.deepEqual(mate('0-1', { opponent: 'builtin' }), { title: 'Jaque mate', text: 'Ganó el rival.' });
  assert.deepEqual(mate('1-0', { human_side: 'negras' }), { title: 'Jaque mate', text: 'Ganó Iris.' });
  assert.deepEqual(mate('0-1', { opponent: 'humano' }), { title: 'Jaque mate', text: 'Ganan las negras.' });
  assert.deepEqual(resultText({ status: { over: true, reason: 'ahogado', result: '1/2-1/2' }, human_side: 'blancas', opponent: 'iris' }),
    { title: 'Ahogado', text: 'La partida termina en tablas.' });
  assert.equal(resultText({ status: { over: false } }), null);
  assert.equal(resultText(null), null);
});
