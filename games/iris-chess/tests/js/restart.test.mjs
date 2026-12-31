// node --test tests/js — «Reiniciar partida» (aviso a Iris) y lectura del tema de IRIS.
import test from 'node:test';
import assert from 'node:assert/strict';
import { buildResignAsk, buildRestartAsk, gameInProgress, RESTART_ASK_WINDOW_MS } from '../../ui/main.js';
import { resultText, sameGame, statusLabel, themeFromTokens } from '../../ui/model.js';
import { parseCssColor, parseCssColorA } from '../../ui/board3d.js';
import { askProblem } from '../../ui/sdk.js';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const base = { opponent: 'iris', human_side: 'blancas', side_to_play: 'humano', game_id: 7, restarts: 2, ply: 0, fen: START, control: 'ia', difficulty: 3 };

test('buildRestartAsk: texto corto, datos con el estado nuevo y dentro de los topes', () => {
  const a = buildRestartAsk(base);
  assert.equal(a.text, 'Reinicié la partida de ajedrez; empezamos de nuevo. Juegas con negras. Abro yo.');
  assert.ok(!a.text.startsWith('/'));
  assert.ok(a.text.length <= 300);
  assert.equal(askProblem(a), null);
  assert.ok(Buffer.byteLength(JSON.stringify(a.data), 'utf8') <= 4096);
  assert.deepEqual(
    { ...a.data },
    { app: 'iris-chess', event: 'restart', game_id: 7, restarts: 2, ply: 0, fen: START, iris_color: 'negras', side_to_play: 'humano', control: 'ia', difficulty: 3 },
  );
  const b = buildRestartAsk({ ...base, human_side: 'negras', side_to_play: 'ia' });
  assert.match(b.text, /Juegas con blancas\. Te toca abrir\.$/);
  assert.equal(b.data.iris_color, 'blancas');
});

test('buildRestartAsk: solo contra Iris', () => {
  assert.equal(buildRestartAsk({ ...base, opponent: 'builtin' }), null);
  assert.equal(buildRestartAsk({ ...base, opponent: 'humano' }), null);
  assert.equal(buildRestartAsk(null), null);
});

test('buildRestartAsk: un FEN enorme no rompe el tope de 4096 bytes', () => {
  const a = buildRestartAsk({ ...base, fen: 'x'.repeat(9000) });
  assert.equal(askProblem(a), null);
  assert.deepEqual(Object.keys(a.data), ['app', 'event', 'game_id']);
});

test('«Me rindo»: aviso a Iris, tarjeta del final y estado', () => {
  const status = { over: true, result: '0-1', reason: 'rendicion' };
  const s = { ...base, ply: 12, resigned: 'blancas', status };
  const a = buildResignAsk(s);
  assert.equal(a.text, 'Me rindo: ganaste la partida de ajedrez.');
  assert.equal(askProblem(a), null);
  assert.deepEqual({ ...a.data }, { app: 'iris-chess', event: 'resign', game_id: 7, ply: 12, iris_color: 'negras', result: '0-1' });
  assert.equal(buildResignAsk({ ...s, opponent: 'builtin' }), null);
  assert.equal(buildResignAsk(null), null);
  assert.deepEqual(resultText(s), { title: 'Te rendiste', text: 'Ganó Iris.' });
  assert.deepEqual(resultText({ ...s, opponent: 'builtin' }), { title: 'Te rendiste', text: 'Ganó el rival.' });
  assert.deepEqual(resultText({ ...s, opponent: 'humano' }), { title: 'Rendición', text: 'Ganan las negras.' });
  assert.equal(statusLabel(status, 'ia', 'humano'), 'Rendición · 0-1');
  // Rendirse no cambia la posición: aun así la ventana tiene que repintar.
  assert.equal(sameGame(s, { ...s, resigned: '' }), false);
  assert.equal(sameGame(s, { ...s }), true);
});

test('gameInProgress y ventana del gesto', () => {
  assert.equal(gameInProgress({ ply: 0, status: { over: false } }), false);
  assert.equal(gameInProgress({ ply: 3, status: { over: false } }), true);
  assert.equal(gameInProgress({ ply: 40, status: { over: true } }), false);
  assert.ok(RESTART_ASK_WINDOW_MS < 3000);
});

test('parseCssColorA: formatos que puede dar IRIS', () => {
  assert.deepEqual(parseCssColorA('#fff'), [1, 1, 1, 1]);
  assert.deepEqual(parseCssColorA('#ffffff80').map((v) => Math.round(v * 100) / 100), [1, 1, 1, 0.5]);
  assert.deepEqual(parseCssColorA('rgba(255, 255, 255, .06)').map((v) => Math.round(v * 100) / 100), [1, 1, 1, 0.06]);
  assert.deepEqual(parseCssColorA('rgb(255 0 0 / 50%)').map((v) => Math.round(v * 100) / 100), [1, 0, 0, 0.5]);
  assert.ok(parseCssColorA('hsl(270 40% 95%)'));
  assert.ok(parseCssColorA('color(srgb 1 0.93 0.98)'));
  for (const bad of ['', 'initial', 'var(--x)', 'nope', '#12', null, undefined]) {
    assert.equal(parseCssColorA(bad), null, String(bad));
  }
  // Antes: parseCssColor('initial', null) lanzaba (null.slice).
  assert.equal(parseCssColor('initial', null), null);
});

test('themeFromTokens: el vidrio translúcido de IRIS es oscuro (causa de 0.3.1)', () => {
  assert.equal(themeFromTokens('rgba(255,255,255,.06)', '#f3eafc').dark, true);
  assert.equal(themeFromTokens('rgba(24,16,38,.78)', '#f3eafc').dark, true);
  assert.equal(themeFromTokens('', '').dark, true);
  assert.equal(themeFromTokens('initial', 'initial').dark, true);
  assert.equal(themeFromTokens('rgba(255,255,255,.72)', '#2a1a36').dark, false);
  assert.equal(themeFromTokens('#f4f6fa', '#1a2030').dark, false);
  assert.equal(themeFromTokens('hsl(270 40% 95%)', '').dark, false);
});
