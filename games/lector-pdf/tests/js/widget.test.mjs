// node --test tests/js — widget «Seguir leyendo» con un DOM mínimo.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FakeNode } from './fake-dom.mjs';
import { createWidget } from '../../ui/widget.js';

const tick = () => new Promise((r) => setTimeout(r, 0));
const STATE = { recientes: [{ doc: 'abc123', nombre: 'Guía del agua.pdf', pagina: 4, paginas: 7 }], pedidos: [{ estado: 'listo' }] };

function setup(states, extra = {}) {
  const root = new FakeNode('div');
  const opened = [];
  const calls = [];
  let i = 0;
  const w = createWidget({
    root,
    call: async (action, args) => { calls.push([action, args]); const s = states[Math.min(i++, states.length - 1)]; if (s instanceof Error) throw s; return s; },
    openApp: (id, data) => opened.push([id, data]),
    ...extra,
  });
  return { root, w, opened, calls };
}

test('lee una vez, dibuja el PDF reciente y abre la app con {doc}', async () => {
  const { root, w, calls, opened } = setup([STATE]);
  await tick();
  assert.deepEqual(calls, [['get_state', {}]]);
  assert.equal(root.byClass('lpw-name').textContent, 'Guía del agua.pdf');
  assert.equal(root.byClass('lpw-meta').textContent, 'Página 4 de 7');
  assert.equal(root.byClass('lpw-extra').textContent, '1 respuesta de Iris');
  root.byClass('lpw-btn').click();
  assert.deepEqual(opened, [['lector-pdf', { doc: 'abc123' }]]);
  w.dispose();
});

test('sin recientes invita a abrir Lector PDF', async () => {
  const { root, w, opened } = setup([{ recientes: [], pedidos: [] }]);
  await tick();
  assert.equal(root.byClass('lpw-name').textContent, 'Sin PDF recientes');
  assert.equal(root.byClass('lpw-extra').hidden, true);
  root.byClass('lpw-btn').click();
  assert.deepEqual(opened, [['lector-pdf', {}]]);
  w.dispose();
});

test('sondea solo mientras se ve y no redibuja si nada cambió', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { w } = setup([STATE, STATE, { ...STATE, recientes: [{ ...STATE.recientes[0], pagina: 5 }] }]);
  await Promise.resolve(); await Promise.resolve();
  assert.equal(w._debug.loads, 1);
  t.mock.timers.tick(60000);
  assert.equal(w._debug.loads, 1, 'oculto: no sondea');
  w.setVisibility(true);
  await Promise.resolve(); await Promise.resolve();
  assert.equal(w._debug.loads, 2);
  const renders = w._debug.renders;
  t.mock.timers.tick(30000);
  for (let i = 0; i < 6; i++) await Promise.resolve();
  assert.equal(w._debug.loads, 3);
  assert.equal(w._debug.renders, renders + 1, 'redibuja al cambiar de página');
  w.setVisibility({ visible: false });
  assert.equal(w._debug.timers().polling, false);
  w.dispose();
});

test('errores del backend y dispose idempotente con abort', async () => {
  const ac = new AbortController();
  const { root, w } = setup([new Error('x')], { signal: ac.signal });
  await tick();
  assert.match(root.byClass('lpw-name').textContent, /No se pudo/);
  ac.abort();
  assert.equal(w._debug.timers().disposed, true);
  assert.equal(root.children.length, 0);
  assert.doesNotThrow(() => w.dispose());
});

test('sin call() avisa en vez de romper', async () => {
  const root = new FakeNode('div');
  const w = createWidget({ root });
  await tick();
  assert.match(root.byClass('lpw-name').textContent, /necesita una versión más nueva de IRIS/);
  w.dispose();
  assert.throws(() => createWidget({}), /context\.root/);
});
