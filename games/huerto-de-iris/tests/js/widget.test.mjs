// node --test tests/js — widget de IRIS Inicio con un DOM mínimo.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FakeNode } from './fake-dom.mjs';
import { createWidget } from '../../ui/widget.js';
import { backendState } from './state.mjs';

const tick = () => new Promise((r) => setTimeout(r, 0));

function setup(states, extra = {}) {
  const root = new FakeNode('div');
  const opened = [];
  let i = 0;
  const calls = [];
  const w = createWidget({
    root,
    call: async (action, args) => { calls.push([action, args]); return states[Math.min(i++, states.length - 1)]; },
    openApp: (id, data) => opened.push([id, data]),
    ...extra,
  });
  return { root, w, opened, calls };
}

test('lee una vez al crearse y dibuja el resumen', async () => {
  const st = backendState([['plant', { plot: 2, crop: 'chispa', by: 'persona' }]]);
  const { root, w, calls } = setup([st]);
  await tick();
  assert.deepEqual(calls, [['get_state', {}]]);
  assert.equal(w._debug.renders, 1);
  assert.equal(root.byClass('hiw-status').textContent, '1 creciendo');
  assert.match(root.byClass('hiw-meta').textContent, /^Próxima: Chispa de rocío en (2|3) min$/);
  assert.equal(root.byClass('hiw-coins').textContent, '30 monedas');
  assert.equal(root.byClass('hiw-cells').children.length, 6);
  assert.equal(w._debug.timers().polling, false); // sin sondeo hasta que se ve
  w.dispose();
});

test('no redibuja si el estado no cambió; sí cuando madura', async () => {
  const a = backendState([['plant', { plot: 1, crop: 'chispa', by: 'persona' }]]);
  const ready = backendState([['plant', { plot: 1, crop: 'chispa', by: 'persona' }], ['advance', 200]]);
  const { root, w } = setup([a, a, ready]);
  await tick();
  w.setVisibility(true);
  await tick();
  assert.equal(w._debug.loads, 2);
  assert.equal(w._debug.renders, 1);
  assert.equal(w._debug.timers().polling, true);
  w.setVisibility(false);
  assert.equal(w._debug.timers().polling, false);
  w.setVisibility({ visible: true });
  await tick();
  assert.equal(w._debug.renders, 2);
  assert.equal(root.byClass('hiw-status').textContent, '1 lista para cosechar');
  assert.equal(root.byClass('hiw-open').textContent, 'Ir a cosechar');
  w.dispose();
});

test('los botones abren la app en la parcela correcta', async () => {
  const ready = backendState([['plant', { plot: 4, crop: 'chispa', by: 'persona' }], ['advance', 200]]);
  const { root, w, opened } = setup([ready]);
  await tick();
  root.byClass('hiw-open').click();
  root.byClass('hiw-cells').children[1].click();
  assert.deepEqual(opened, [['huerto-de-iris', { plot: 4 }], ['huerto-de-iris', { plot: 2 }]]);
  w.dispose();
  assert.equal(root.children.length, 0);
});

test('dispose por signal y sin backend no rompe', async () => {
  const ctrl = new AbortController();
  const st = backendState();
  const { root, w } = setup([st], { signal: ctrl.signal });
  await tick();
  ctrl.abort();
  assert.equal(w._debug.timers().disposed, true);
  assert.equal(root.children.length, 0);
  const r2 = new FakeNode('div');
  const w2 = createWidget({ root: r2 });
  assert.match(r2.byClass('hiw-status').textContent, /necesita una versión más nueva de IRIS/);
  w2.dispose();
});
