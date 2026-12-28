import { test } from 'node:test';
import assert from 'node:assert/strict';
import { documentContents } from '../../ui/contents.js';

test('headings keep their true block position and hierarchy', () => {
  assert.deepEqual(documentContents({ tipo: 'texto', blocks: [
    { t: 'p', lvl: 1, runs: [{ x: 'Capítulo ' }, { x: 'uno' }] },
    { t: 'p', lvl: 0, runs: [{ x: 'Párrafo normal' }] },
    { t: 'p', lvl: 2, runs: [{ x: 'Detalle' }] },
  ] }), [{ index: 0, label: 'Capítulo uno', level: 1 }, { index: 2, label: 'Detalle', level: 2 }]);
});
test('sheet and slide indexes preserve hidden flags and titles', () => {
  assert.deepEqual(documentContents({ tipo: 'hoja', hojas: [{ nombre: 'Ventas' }, { nombre: 'Datos', oculta: true }] }),
    [{ index: 0, label: 'Ventas', level: 1, hidden: false }, { index: 1, label: 'Datos', level: 1, hidden: true }]);
  assert.equal(documentContents({ tipo: 'diapos', diapos: [{ titulo: 'Inicio' }] })[0].label, '1. Inicio');
  assert.deepEqual(documentContents({ tipo: 'texto', blocks: [{ t: 'p', runs: [{ x: 'Sin títulos' }] }] }), []);
});
