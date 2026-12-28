// Revisión del 25-12-2026: caballos sin luz, tablero diminuto en ventana
// estrecha y ninguna forma de mover sin ratón.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as model from '../../ui/model.js';
import { meshFor } from '../../ui/pieces.js';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

test('el cuerpo del caballo recibe la luz por fuera', () => {
  for (const style of ['iris', 'cristal', 'neon', 'facetas']) {
    const { positions: p, normals: n } = meshFor('N', style);
    // Hocico: lo más adelantado de la cabeza debe mirar hacia delante o hacia arriba, no hacia dentro.
    let best = -1, z = -Infinity;
    for (let i = 0; i < p.length / 3; i++) {
      if (Math.abs(n[i * 3]) > 0.5) continue; // tapas laterales
      if (p[i * 3 + 2] > z + 1e-6) { z = p[i * 3 + 2]; best = i; }
    }
    let front = 0;
    for (let i = 0; i < p.length / 3; i++) if (Math.abs(p[i * 3 + 2] - z) < 1e-6) front = Math.max(front, n[i * 3 + 2]);
    assert.ok(best >= 0 && front > 0.2, `${style}: normal del hocico ${front}`);
    // Nuca: lo más atrasado de la cabeza debe mirar hacia atrás.
    let back = Infinity, zb = Infinity;
    for (let i = 0; i < p.length / 3; i++) if (p[i * 3 + 1] > 0.75) zb = Math.min(zb, p[i * 3 + 2]);
    for (let i = 0; i < p.length / 3; i++) if (p[i * 3 + 1] > 0.75 && Math.abs(p[i * 3 + 2] - zb) < 1e-6) back = Math.min(back, n[i * 3 + 2]);
    assert.ok(back < -0.2, `${style}: normal de la nuca ${back}`);
  }
});

test('la cabeza del caballo no se sale de su casilla', () => {
  for (const style of ['iris', 'cristal', 'neon', 'facetas']) {
    const { positions: p } = meshFor('N', style);
    let max = 0;
    for (let i = 0; i < p.length / 3; i++) max = Math.max(max, Math.hypot(p[i * 3], p[i * 3 + 2]));
    assert.ok(max <= 0.6, `${style}: ${max.toFixed(2)}`);
  }
});

test('el diseño estrecho mide la ventana de la app, no la pantalla', () => {
  const css = readFileSync(new URL('../../ui/style.css', import.meta.url), 'utf8');
  assert.doesNotMatch(css, /@media \(max-width/);
  assert.match(css, /container: ic \/ inline-size/);
  assert.match(css, /@container ic \(max-width/);
});

test('pieceName: lo que hay en cada casilla', () => {
  assert.equal(model.pieceName(START, 'e2'), 'peón blanco');
  assert.equal(model.pieceName(START, 'd8'), 'dama negra');
  assert.equal(model.pieceName(START, 'h1'), 'torre blanca');
  assert.equal(model.pieceName(START, 'g8'), 'caballo negro');
  assert.equal(model.pieceName(START, 'e4'), 'vacía');
  assert.equal(model.pieceName('', 'e4'), 'vacía');
});

test('moveCursor: flechas desde cada lado del tablero, sin salirse', () => {
  assert.equal(model.moveCursor('e2', 'ArrowUp'), 'e3');
  assert.equal(model.moveCursor('e2', 'ArrowLeft'), 'd2');
  assert.equal(model.moveCursor('a1', 'ArrowLeft'), 'a1');
  assert.equal(model.moveCursor('h8', 'ArrowUp'), 'h8');
  assert.equal(model.moveCursor('e7', 'ArrowUp', true), 'e6');
  assert.equal(model.moveCursor('e7', 'ArrowLeft', true), 'f7');
  assert.equal(model.moveCursor('e2', 'Tab'), null);
});

test('la pista usa las letras en español, como la lista de jugadas', () => {
  assert.equal(model.hintText({ san: 'Nf3', uci: 'g1f3' }), 'Pista: Cf3, de g1 a f3');
  assert.equal(model.hintText({ san: 'e8=Q+', uci: 'e7e8q' }), 'Pista: e8=D+, de e7 a e8');
});
