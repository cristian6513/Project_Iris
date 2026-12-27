// node --test tests/js — exportar con pdf-lib (formulario, plan de páginas, anotaciones, errores).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { PDFDocument } from '../../ui/pdf-lib.min.js';
import { exportPdf, looksEncrypted, looksPdf, SaveError, hexToRgb } from '../../ui/save.js';
import { planFrom } from '../../ui/model.js';

const fx = (n) => readFile(new URL(`../fixtures/${n}`, import.meta.url)).then((b) => new Uint8Array(b));

test('las muestras son PDF válidos y protegido.pdf se detecta', async () => {
  const [ej, an, roto, prot] = await Promise.all(['ejemplo.pdf', 'anexo.pdf', 'roto.pdf', 'protegido.pdf'].map(fx));
  assert.ok(looksPdf(ej) && looksPdf(an) && looksPdf(roto));
  assert.equal(looksPdf(new TextEncoder().encode('hola')), false);
  assert.equal(looksEncrypted(ej), false);
  assert.equal(looksEncrypted(prot), true);
  assert.equal((await PDFDocument.load(ej)).getPageCount(), 5);
});

test('rellena el formulario y lo deja editable cuando solo hay páginas del original', async () => {
  const ej = await fx('ejemplo.pdf');
  const out = await exportPdf({ sources: [ej], plan: planFrom(5), form: { nombre: 'Ana Núñez 😀', curso: 'Segundo', terminado: true, nivel: 'normal', comentario: 'Línea 1\nLínea 2' } });
  const pdf = await PDFDocument.load(out, { updateMetadata: false });
  const form = pdf.getForm();
  assert.equal(form.getTextField('nombre').getText(), 'Ana Núñez ?');
  assert.deepEqual(form.getDropdown('curso').getSelected(), ['Segundo']);
  assert.equal(form.getCheckBox('terminado').isChecked(), true);
  assert.equal(form.getRadioGroup('nivel').getSelected(), 'normal');
  assert.equal(pdf.getProducer(), 'Lector PDF (IRIS) con pdf-lib');
});

test('ordena, gira, borra y une páginas con anotaciones', async () => {
  const [ej, an] = await Promise.all([fx('ejemplo.pdf'), fx('anexo.pdf')]);
  const anPages = (await PDFDocument.load(an)).getPageCount();
  const plan = [{ src: 1, page: 0, rot: 0 }, { src: 0, page: 2, rot: 90 }, { src: 0, page: 0, rot: 270 }];
  const annots = {
    '0:2': [
      { t: 'hl', rects: [[50, 700, 200, 720]], color: '#ffd23f' },
      { t: 'ul', rects: [[50, 680, 200, 690]], color: '#2b7bff' },
      { t: 'ink', paths: [[60, 400, 120, 450, 200, 420]], w: 2, color: '#e5484d' },
      { t: 'sig', paths: [[300, 100, 350, 130]], w: 1.6, color: '#10202a' },
      { t: 'txt', x: 60, y: 300, size: 14, rot: 0, font: 'helv', text: 'Hola ñandú 日本', color: '#10202a' },
      { t: 'txt', x: 60, y: 260, size: 26, rot: 90, font: 'cursiva', text: 'Ana', color: '#10202a' },
      { t: 'note', x: 500, y: 760, text: 'Repasar esto' },
    ],
  };
  const out = await exportPdf({ sources: [ej, an], plan, annots, title: 'Unido' });
  const pdf = await PDFDocument.load(out);
  assert.equal(pdf.getPageCount(), 3);
  assert.deepEqual(pdf.getPages().map((p) => p.getRotation().angle), [0, 90, 270]);
  assert.equal(pdf.getTitle(), 'Unido');
  assert.ok(anPages >= 1);
  // la nota es una anotación /Text real en la segunda página
  const annotsArr = pdf.getPages()[1].node.Annots();
  assert.ok(annotsArr && annotsArr.size() >= 1, 'la nota queda como anotación PDF');
});

test('errores claros: vacío, roto, cifrado y página inexistente', async () => {
  const [ej, roto, prot] = await Promise.all([fx('ejemplo.pdf'), fx('roto.pdf'), fx('protegido.pdf')]);
  await assert.rejects(exportPdf({ sources: [ej], plan: [] }), (e) => e instanceof SaveError && e.code === 'vacio');
  await assert.rejects(exportPdf({ sources: [roto], plan: planFrom(1) }), (e) => e.code === 'roto');
  await assert.rejects(exportPdf({ sources: [prot], plan: planFrom(1) }), (e) => e.code === 'cifrado' && /protegido/.test(e.message));
  await assert.rejects(exportPdf({ sources: [ej, prot], plan: [{ src: 0, page: 0, rot: 0 }, { src: 1, page: 0, rot: 0 }] }), (e) => e.code === 'cifrado' && /unidos/.test(e.message));
  await assert.rejects(exportPdf({ sources: [ej], plan: [{ src: 0, page: 9, rot: 0 }] }), (e) => e.code === 'roto');
});

test('hexToRgb tolera colores raros', () => {
  assert.deepEqual(Object.values(hexToRgb('#ff0000')).slice(1), [1, 0, 0]);
  assert.equal(hexToRgb('red').red, 1);
});
