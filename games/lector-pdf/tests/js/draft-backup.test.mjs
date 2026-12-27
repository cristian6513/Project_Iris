import { test } from 'node:test';
import assert from 'node:assert/strict';
import { validateDrafts } from '../../ui/files.js';
import { validateEnvelope } from '../../ui/data-tools.js';

const draft = () => ({ schema: 'iris.pdf-drafts/v1', drafts: [['doc1', {
  annots: { '0:0': [{ id: 'a1', t: 'hl', rects: [[1, 2, 30, 12]], color: '#ffd23f' }, { id: 'a2', t: 'note', x: 10, y: 20, text: 'Mi nota' }] },
  form: { nombre: 'Cristian', casilla: true }, ts: 1,
}]] });
test('draft backup accepts notes/highlights/forms and refuses malformed geometry', () => {
  assert.equal(validateDrafts(draft()).length, 1);
  const bad = draft(); bad.drafts[0][1].annots['0:0'][0].rects = null;
  assert.throws(() => validateDrafts(bad));
  const number = draft(); number.drafts[0][1].annots['0:0'][1].x = Infinity;
  assert.throws(() => validateDrafts(number));
});
test('drafts cannot introduce arbitrary types, URL paints or duplicate IDs', () => {
  const bad = draft(); bad.drafts[0][1].annots['0:0'][0].color = 'url(https://example.invalid)';
  assert.throws(() => validateDrafts(bad));
  const duplicate = draft(); duplicate.drafts.push(duplicate.drafts[0]);
  assert.throws(() => validateDrafts(duplicate));
  assert.throws(() => validateDrafts({ schema: 'other', drafts: [] }));
});
test('app backup cannot be restored to a different app', () => {
  assert.equal(validateEnvelope({ schema: 'iris.app-backup/v1', app: 'lector-pdf', files: {} }, 'lector-pdf').app, 'lector-pdf');
  assert.throws(() => validateEnvelope({ schema: 'iris.app-backup/v1', app: 'huerto-de-iris', files: {} }, 'lector-pdf'));
});
