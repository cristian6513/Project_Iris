import test from 'node:test';
import assert from 'node:assert/strict';
import { countOf } from '../../face/js/plural.js';

test('a count and its word agree: «1 aviso», never «1 avisos»', () => {
    assert.deepEqual([0, 1, 2].map((n) => countOf(n, 'aviso')), ['0 avisos', '1 aviso', '2 avisos']);
    assert.equal(countOf(1, 'función', 'funciones'), '1 función');
    assert.equal(countOf('3', 'función', 'funciones'), '3 funciones');
});
