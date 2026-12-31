// node --test tests/js — medición de Core, reglas de askIris y navigate().
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { pyJson, sdkJsonBytes, askProblem, clip } from '../../ui/sdk.js';
import { parseNavigate, buildAsk } from '../../ui/main.js';

const PY = process.env.PYTHON || 'python3';
const SAMPLES = [
  {},
  { a: 1, b: [1, 2, { c: 'x' }], d: null, e: true, f: false },
  { texto: 'ñandú «comillas» — guion', emoji: '😀👍🏽', ctrl: '\u0000\u0001\u001f\u007f\t\n\r\b\f', q: '"\\/' },
  { fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2', ply: 2, f: 1.5, neg: -3, big: 1e21, small: 1e-7, x: 0.0001, y: 123456.789, z: 1.5e16, w: 2.5e-5, h: 1e16, k: -0.5 },
  ['ñ', '😀', '', ' '],
  'solo texto',
  12,
];

test('pyJson = json.dumps(ensure_ascii=True) de Python, mismos bytes', () => {
  const py = execFileSync(PY, ['-c', `
import json, sys
for line in sys.stdin:
    v = json.loads(line)
    print(json.dumps(v, ensure_ascii=True, allow_nan=False))
`], { input: SAMPLES.map((v) => JSON.stringify(v)).join('\n') + '\n' }).toString().trim().split(/\r?\n/);
  SAMPLES.forEach((v, i) => {
    assert.equal(pyJson(v), py[i], JSON.stringify(v));
    assert.equal(sdkJsonBytes(v), Buffer.byteLength(py[i], 'utf8'));
  });
});

test('ñ cuenta 6 bytes y 😀 cuenta 12 (como dicen los documentos)', () => {
  assert.equal(sdkJsonBytes('ñ') - sdkJsonBytes(''), 6);
  assert.equal(sdkJsonBytes('😀') - sdkJsonBytes(''), 12);
});

test('askProblem: 1–300 caracteres, sin «/» inicial, data ≤ 4096 bytes', () => {
  assert.equal(askProblem({ text: 'Te toca' }), null);
  assert.match(askProblem({ text: '' }), /1 a 300/);
  assert.match(askProblem({ text: 'x'.repeat(301) }), /1 a 300/);
  assert.equal(askProblem({ text: 'x'.repeat(300) }), null);
  assert.match(askProblem({ text: '/nuevo' }), /\//);
  assert.match(askProblem({ text: 5 }), /texto/);
  assert.match(askProblem({ text: 'ok', data: { s: 'ñ'.repeat(700) } }), /4096/); // 700×6 > 4096
  assert.equal(askProblem({ text: 'ok', data: { s: 'n'.repeat(4000) } }), null);
  assert.match(askProblem({ text: 'ok', data: { n: NaN } }), /JSON/);
});

test('clip no parte emojis y respeta .length', () => {
  const s = clip('😀'.repeat(200), 300);
  assert.ok(s.length <= 300);
  assert.ok(!/[\ud800-\udbff]…$/.test(s));
  assert.equal(clip('corto', 300), 'corto');
});

test('parseNavigate acepta solo las dos formas documentadas', () => {
  assert.deepEqual(parseNavigate({ view: 'game' }), { view: 'game' });
  assert.deepEqual(parseNavigate({ action: 'new_game' }), { action: 'new_game', opponent: '' });
  assert.deepEqual(parseNavigate({ action: 'new_game', opponent: 'iris' }), { action: 'new_game', opponent: 'iris' });
  for (const bad of [null, undefined, 'game', 1, [], {}, { view: 'board' }, { action: 'move' },
    { view: 'game', x: 1 }, { opponent: 'iris' }, { action: 'new_game', opponent: 'x' }, { view: 'game', opponent: 'iris' },
    Object.create({ view: 'game' })]) {
    assert.equal(parseNavigate(bad), null, JSON.stringify(bad));
  }
});

test('buildAsk: texto y datos dentro de los límites, también con comentarios largos', () => {
  const st = {
    ply: 1, fen: 'f', human_side: 'blancas', side_to_play: 'ia', control: 'ia', check: false, legal_count: 20,
    history_tail: [{ uci: 'e2e4', san: 'e4', comment: '😀'.repeat(140), by: 'humano' }],
  };
  const a = buildAsk(st);
  assert.equal(askProblem(a), null);
  assert.match(a.text, /juegas con negras/);
  assert.match(a.text, /e4 \(e2e4\)/);
  assert.equal(a.data.iris_color, 'negras');
  assert.equal(a.data.last_move_uci, 'e2e4');
  // El texto se lee con las letras de la lista de jugadas; los datos llevan la notación del motor.
  const dama = buildAsk({ ...st, history_tail: [{ uci: 'd1h5', san: 'Qh5', comment: '', by: 'humano' }] });
  assert.match(dama.text, /Última jugada: Dh5 \(d1h5\)\./);
  assert.equal(dama.data.last_move_san, 'Qh5');
  const b = buildAsk({ ...st, human_side: 'negras', history_tail: [], ply: 0 });
  assert.match(b.text, /juegas con blancas\. Abres tú/);
  assert.equal(buildAsk(null), null);
});
