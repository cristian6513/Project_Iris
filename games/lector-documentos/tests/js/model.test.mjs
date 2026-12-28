// node --test tests/js — modelo: partes para Iris, mensajes de askIris, búsqueda y dibujo seguro.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import './fake-dom.mjs';
import { openDocument } from '../../ui/formats/detect.js';
import {
  docSections, makeParts, docDetail, buildAsk, askOutcome, askErrorOutcome, ASK_OFFLINE_TEXT, MAX_PARTS,
  findMatches, searchUnits, matchRanges, stepZoom, whereText, widgetSummary, notesBlock, topicFromName,
  baseName, themeFromTokens, quizScore, sheetSections, newPedido,
} from '../../ui/model.js';
import { renderBlock, renderSlide, sheetRows, mergeIndex } from '../../ui/render.js';

const FX = new URL('../fixtures/', import.meta.url);
const open = (f) => openDocument(new Uint8Array(readFileSync(new URL(f, FX))), f);
const bytes = (v) => Buffer.byteLength(JSON.stringify(v), 'utf8');
const all = (n) => (n && n.all ? n.all() : []);

test('partes: etiquetas, límites de tamaño y recorte', () => {
  const secs = Array.from({ length: 60 }, (_, i) => ({ label: `Sección ${i + 1}`, text: ('ñandú ' + i + ' ').repeat(400) }));
  const { parts, recortado, chars } = makeParts(secs);
  assert.ok(recortado);
  assert.equal(parts.length, MAX_PARTS);
  for (const p of parts) {
    assert.ok(p.texto.length <= 8000);
    assert.ok(bytes(p.texto) <= 15000);
    assert.ok(p.etiqueta.length <= 80);
    assert.match(p.texto, /^\[Sección \d+/);
  }
  assert.ok(chars > 0);
  const small = makeParts([{ label: 'A', text: 'uno' }, { label: 'B', text: 'dos' }]);
  assert.deepEqual(small.parts, [{ etiqueta: 'A … B', texto: '[A]\nuno\n\n[B]\ndos' }]);
  assert.equal(small.recortado, false);
});

test('hoja grande: bloques de filas compactos con cabecera de columnas', () => {
  const filas = Array.from({ length: 3000 }, (_, r) => [{ v: `Fila ${r}` }, { v: r * 2, num: true }]);
  const secs = sheetSections({ nombre: 'Datos', filas, ncols: 2, nrows: 3000 });
  assert.ok(secs.length > 1);
  for (const s of secs) assert.match(s.text, /^fila\tA\tB\n/);
  assert.match(secs[0].label, /^Hoja «Datos», filas 1–/);
});

test('el texto de cada formato cabe en la subida', async () => {
  for (const f of ['informe.docx', 'ventas.xlsx', 'clase.pptx', 'informe.odt', 'ventas.ods', 'clase.odp', 'informe.rtf', 'guia.md', 'datos.csv', 'notas.txt']) {
    const d = await open(f);
    const { parts } = makeParts(docSections(d));
    assert.ok(parts.length >= 1, f);
    assert.ok(docDetail(d).length <= 300, f);
  }
  const x = await open('ventas.xlsx');
  assert.match(docDetail(x, 1), /activa «/);
});

test('askIris: mensajes dentro de los límites del SDK', () => {
  const base = { pedido: newPedido(1, () => 0.5), doc: 'abc', nombre: 'x'.repeat(200) + '.docx', formato: 'docx', tipoDoc: 'texto' };
  for (const tipo of ['resumen', 'quiz']) {
    const r = buildAsk(tipo, { ...base, cantidad: 8 });
    assert.ok(r.text.length >= 1 && r.text.length <= 300, tipo);
    assert.ok(bytes(r.data) <= 4096, tipo);
    assert.equal(r.data.app, 'lector-documentos');
  }
  assert.equal(buildAsk('quiz', { ...base, cantidad: 99 }).data.cantidad, 5);
  const ex = buildAsk('explicacion', { ...base, seleccion: '€'.repeat(5000), donde: 'Diapositiva 2' });
  assert.ok(bytes(ex.data) <= 4096);
  assert.ok(ex.kept > 0 && ex.kept <= 2000);
  assert.equal(buildAsk('explicacion', { ...base, seleccion: '  ' }), null);
  assert.equal(buildAsk('resumen', { ...base, pedido: '' }), null);
  assert.equal(buildAsk('poema', base), null);
  assert.match(buildAsk('resumen', { ...base, tipoDoc: 'hoja' }).data.nota, /hoja de cálculo/);
});

test('askIris: el motivo del rechazo se muestra', () => {
  assert.equal(askOutcome({ sent: true }).kind, 'sent');
  assert.equal(askOutcome({ sent: false, reason: 'offline' }).text, ASK_OFFLINE_TEXT);
  assert.match(ASK_OFFLINE_TEXT, /revisa el chat/);
  assert.match(askOutcome({ sent: false, reason: 'refused', message: 'Límite de 5 por minuto' }).text, /Límite de 5 por minuto/);
  assert.match(askOutcome({ sent: false, reason: 'refused' }).text, /no aceptó/);
  assert.match(askOutcome({ sent: false, reason: 'raro' }).text, /raro/);
  assert.match(askErrorOutcome(new Error('sin gesto')).text, /sin gesto/);
});

test('búsqueda sin tildes ni mayúsculas', async () => {
  const d = await open('informe.docx');
  const hits = findMatches(searchUnits(d), 'COSECHA DE OTONO');
  assert.ok(hits.length >= 1);
  assert.equal(hits[0].match.toLowerCase(), 'cosecha de otoño');
  assert.deepEqual(matchRanges('Canción y cancion', 'cancion'), [[0, 7], [10, 17]]);
  assert.deepEqual(findMatches(searchUnits(d), 'x'), []);
  const x = await open('ventas.xlsx');
  assert.ok(findMatches(searchUnits(x), 'enero').length >= 1);
});

test('zoom, posición, widget, apuntes', () => {
  assert.equal(stepZoom(1, 1), 1.1);
  assert.equal(stepZoom(3, 1), 3);
  assert.equal(stepZoom(0.5, -1), 0.5);
  assert.equal(whereText({ tipo: 'diapos', posicion: 2, secciones: 7 }), 'Diapositiva 3 de 7');
  assert.equal(whereText({ tipo: 'hoja', hoja: 'Costes', secciones: 3 }), 'Hoja «Costes»');
  assert.equal(whereText({ tipo: 'texto', posicion: 500 }), 'Vas por el 50 %');
  assert.equal(widgetSummary({}).empty, true);
  const w = widgetSummary({ recientes: [{ doc: 'd', nombre: 'a.pptx', tipo: 'diapos', posicion: 0, secciones: 2 }], pedidos: [{ estado: 'listo' }] });
  assert.equal(w.extra, '1 respuesta de Iris');
  const notes = notesBlock({ nombre: 'a.docx', resumen: 'r'.repeat(5000), preguntas: [] });
  assert.ok(notes.length <= 3800);
  assert.equal(topicFromName('mi_informe.docx', ''), 'mi informe');
  assert.equal(baseName('C:\\x\\y\\z.xlsx'), 'z.xlsx');
  assert.deepEqual(quizScore([{ correcta: 1 }, { correcta: 0 }], [1, 1]), { ok: 1, done: 2, total: 2 });
});

test('tema claro/oscuro desde los tokens de IRIS', () => {
  const dark = themeFromTokens('rgb(20, 24, 30)', 'rgb(230, 230, 230)');
  const light = themeFromTokens('rgb(250, 250, 250)', 'rgb(20, 20, 20)');
  assert.notDeepEqual(dark, light);
});

test('dibujo: sin innerHTML, enlaces como texto, imágenes externas bloqueadas', async () => {
  const p = renderBlock({ t: 'p', runs: [{ x: '<script>alert(1)</script>' }, { x: 'clic', href: 'javascript:alert(1)' }] });
  const nodes = all(p);
  assert.ok(!nodes.some((n) => n.tagName === 'A' || n.tagName === 'SCRIPT'));
  assert.ok(p.children.some((c) => c.textContent === '<script>alert(1)</script>'));
  const link = nodes.find((n) => n.className === 'ld-href');
  assert.match(link.getAttribute('title'), /no se abre/);
  const blocked = renderBlock({ t: 'img', blocked: true });
  assert.equal(blocked.tagName, 'DIV');
  assert.equal(blocked.getAttribute('aria-label'), 'Imagen externa bloqueada');
  const noUrl = renderBlock({ t: 'img', ref: 'word/media/x.png', alt: 'gato' });
  assert.equal(noUrl.tagName, 'DIV');
  const urls = { url: (ref) => (ref === 'word/media/x.png' ? 'blob:fake/1' : '') };
  const img = renderBlock({ t: 'img', ref: 'word/media/x.png', alt: 'gato' }, { urls });
  assert.equal(img.tagName, 'IMG');
  assert.equal(img.getAttribute('src'), 'blob:fake/1');
  assert.equal(img.getAttribute('referrerpolicy'), 'no-referrer');
  const d = await open('informe.docx');
  for (const b of d.blocks) for (const n of all(renderBlock(b, { urls: { url: () => 'blob:x' } }))) {
    assert.notEqual(n.tagName, 'A');
    const src = n.getAttribute && n.getAttribute('src');
    if (src) assert.match(src, /^blob:/);
  }
});

test('dibujo: diapositivas y filas de hoja', async () => {
  const d = await open('clase.pptx');
  const s = renderSlide(d.diapos[0], 0, { urls: { url: () => 'blob:x' } });
  assert.ok(all(s).length > 3);
  const x = await open('ventas.xlsx');
  const sh = x.hojas[0];
  const rows = sheetRows(sh, 0, Math.min(5, sh.filas.length), mergeIndex(sh.merges || []));
  assert.ok(rows.length >= 1);
});
