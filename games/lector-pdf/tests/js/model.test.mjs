// node --test tests/js — lógica sin DOM de Lector PDF.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as M from '../../ui/model.js';
import { sdkJsonBytes, askProblem } from '../../ui/sdk.js';

test('themeFromTokens: manda el texto; colores raros no rompen', () => {
  assert.equal(M.themeFromTokens('rgba(10,20,30,0.6)', 'rgb(238, 248, 251)').dark, true);
  assert.equal(M.themeFromTokens('rgba(255,255,255,0.7)', '#10202a').dark, false);
  assert.equal(M.themeFromTokens('#fff', '').dark, false);
  assert.equal(M.themeFromTokens('', '').dark, true);
  for (const s of ['color(srgb 1 1 1)', 'oklch(0.9 0.02 200)', 'hsl(200 50% 10% / .5)', 'transparent', 'var(--x)', '#abcd', 'nonsense']) {
    assert.doesNotThrow(() => M.themeFromTokens(s, s), s);
  }
  assert.deepEqual(M.parseCssColorA('#ffffff80').map((v) => Math.round(v * 100)), [100, 100, 100, 50]);
});

test('pageText junta items y respeta saltos de línea', () => {
  const t = M.pageText([{ str: 'Hola', hasEOL: false }, { str: ' ', hasEOL: false }, { str: 'mundo', hasEOL: true }, { str: '  dos  ', hasEOL: true }, {}]);
  assert.equal(t, 'Hola mundo\ndos');
});

test('makeParts: marca páginas, respeta límites y recorta documentos enormes', () => {
  const pages = ['Uno '.repeat(10), '', 'Dos '.repeat(3000), 'Tres'];
  const { parts, recortado } = M.makeParts(pages);
  assert.equal(recortado, false);
  assert.match(parts[0].texto, /^\[pág\. 1\]\n/);
  assert.ok(parts.some((p) => p.texto.includes('[pág. 3, sigue]')));
  assert.ok(parts.at(-1).texto.includes('[pág. 4]\nTres'));
  for (const p of parts) {
    assert.ok(p.texto.length <= M.PART_CHARS);
    assert.ok(sdkJsonBytes(p.texto) <= M.PART_BYTES);
  }
  // emojis y tildes: el límite de bytes manda (ensure_ascii)
  const heavy = M.makeParts(['😀ñ'.repeat(5000)]);
  for (const p of heavy.parts) assert.ok(sdkJsonBytes(p.texto) <= M.PART_BYTES, sdkJsonBytes(p.texto));
  assert.ok(!heavy.parts.some((p) => /[\ud800-\udbff]$/.test(p.texto)), 'no parte emojis');
  const huge = M.makeParts(Array.from({ length: 400 }, () => 'palabra '.repeat(800)));
  assert.equal(huge.recortado, true);
  assert.equal(huge.parts.length, M.MAX_PARTS);
  assert.deepEqual(M.makeParts(['', '  ']).parts, []);
});

test('buildAsk: texto 1–300, data ≤ 4096 bytes, selección recortada con tildes y emojis', () => {
  const base = { pedido: M.newPedido(1, () => 0.5), doc: 'd'.repeat(16), nombre: 'Guía «larga» ñ.pdf', paginas: 9 };
  for (const tipo of ['resumen', 'quiz']) {
    const a = M.buildAsk(tipo, { ...base, cantidad: 8 });
    assert.ok(a, tipo);
    assert.equal(askProblem(a), null);
    assert.equal(a.data.app, 'lector-pdf');
    assert.equal(a.data.pedido, base.pedido);
  }
  assert.equal(M.buildAsk('quiz', { ...base, cantidad: 7 }).data.cantidad, 5);
  const ex = M.buildAsk('explicacion', { ...base, pagina: 3, seleccion: '😀ñé '.repeat(2000) });
  assert.ok(ex.text.length <= 300 && ex.text.length >= 1);
  assert.ok(sdkJsonBytes(ex.data) <= 4096, sdkJsonBytes(ex.data));
  assert.ok(ex.kept > 0 && ex.kept <= M.MAX_SELECCION);
  assert.equal(M.buildAsk('explicacion', { ...base, seleccion: '   ' }), null);
  assert.equal(M.buildAsk('resumen', { ...base, pedido: '' }), null);
  assert.equal(M.buildAsk('otra', base), null);
  const long = M.buildAsk('resumen', { ...base, nombre: 'x'.repeat(500) });
  assert.ok(long.text.length <= 300);
});

test('askOutcome: enviado, offline («revisa el chat»), rechazo con el motivo de IRIS', () => {
  assert.equal(M.askOutcome({ sent: true }).kind, 'sent');
  const off = M.askOutcome({ sent: false, reason: 'offline' });
  assert.equal(off.kind, 'offline');
  assert.match(off.text, /revisa el chat/);
  const ref = M.askOutcome({ sent: false, reason: 'refused', message: 'Demasiados mensajes seguidos' });
  assert.equal(ref.kind, 'error');
  assert.match(ref.text, /Demasiados mensajes seguidos/);
  assert.match(M.askOutcome({ sent: false, reason: 'gesture' }).text, /pulsar/);
  assert.equal(M.askOutcome({ sent: false, reason: 'cancelled' }).kind, 'cancelled');
  assert.match(M.askOutcome(undefined).text, /No se pudo enviar/);
  assert.match(M.askErrorOutcome(new Error('sin permiso')).text, /sin permiso/);
});

test('plan de páginas: girar, mover, borrar, dividir y rangos', () => {
  const p = M.planFrom(5);
  assert.deepEqual(p.map((x) => x.id), [1, 2, 3, 4, 5]);
  assert.deepEqual(M.planFrom(2, 1, 5).map((x) => [x.id, x.src, x.page]), [[6, 1, 0], [7, 1, 1]]);
  assert.equal(M.rotatePlan(p, [2], -90)[1].rot, 270);
  assert.equal(M.rotatePlan(M.rotatePlan(p, [2], 90), [2], 270)[1].rot, 0);
  assert.deepEqual(M.movePlan(p, [4, 5], 0).map((x) => x.id), [4, 5, 1, 2, 3]);
  assert.deepEqual(M.movePlan(p, [1], 99).map((x) => x.id), [2, 3, 4, 5, 1]);
  assert.deepEqual(M.removeFromPlan(p, [1, 3]).map((x) => x.id), [2, 4, 5]);
  assert.equal(M.removeFromPlan(p, [1, 2, 3, 4, 5]), null);
  assert.deepEqual(M.splitPlan(p, 2).map((a) => a.length), [2, 3]);
  assert.equal(M.splitPlan(p, 0), null);
  assert.equal(M.splitPlan(p, 5), null);
  assert.deepEqual(M.parseRange('1-3, 5', 5), [0, 1, 2, 4]);
  assert.deepEqual(M.parseRange('3-1', 5), [0, 1, 2]);
  assert.equal(M.parseRange('0', 5), null);
  assert.equal(M.parseRange('2-9', 5), null);
  assert.equal(M.parseRange('a', 5), null);
});

test('geometría: rectángulos de selección y simplificación', () => {
  assert.deepEqual(M.normRect(5, 6, 1, 2), [1, 2, 5, 6]);
  const merged = M.mergeRects([[0, 0, 10, 10], [10, 0, 20, 10], [0, 20, 5, 30], [2, 2, 3, 3]]);
  assert.equal(merged.length, 2);
  const line = [];
  for (let i = 0; i <= 100; i++) line.push(i, i * 2);
  assert.deepEqual(M.simplify(line, 0.5), [0, 0, 100, 200]);
});

test('firmaFromStrokes cabe en el backend aunque sea muy larga', () => {
  const strokes = Array.from({ length: 80 }, (_, s) => Array.from({ length: 600 }, (_, i) => [i % 460 + Math.sin(i / 3) * 9, 85 + Math.cos(i / 2 + s) * 60]).flat());
  const f = M.firmaFromStrokes(strokes, 460, 170);
  assert.equal(f.tipo, 'dibujo');
  assert.ok(f.trazos.length <= 60);
  assert.ok(f.trazos.every((t) => t.length <= 128 && t.length >= 4 && t.every((v) => v >= 0 && v <= 1000)));
  assert.ok(sdkJsonBytes(f) <= M.FIRMA_MAX_BYTES);
  assert.equal(M.firmaFromStrokes([], 10, 10), null);
  assert.equal(M.firmaFromStrokes([[5, 5]], 10, 10).trazos.length, 1, 'un punto también cuenta');
});

test('textos: WinAnsi, nombres de copia, tamaños y fechas', () => {
  assert.equal(M.winAnsiSafe('Ñandú €5 — “ok”'), 'Ñandú €5 — “ok”');
  assert.equal(M.winAnsiSafe('日本 😀'), '?? ?');
  assert.equal(M.winAnsiSafe('e\u0301'), 'e');
  assert.equal(M.copyName('C:\\Docs\\Informe final.PDF'), 'Informe final (copia).pdf');
  assert.equal(M.copyName('a:b?.pdf', 'pág. 1-2'), 'a_b_ (pág. 1-2).pdf');
  assert.equal(M.copyName(''), 'documento (copia).pdf');
  assert.equal(M.formatBytes(0), '');
  assert.equal(M.formatBytes(2048), '2 KB');
  assert.equal(M.formatBytes(1.5 * 1024 * 1024), '1,5 MB');
  assert.equal(M.timeAgo(1000, 1000 + 30 * 1000), 'ahora');
  assert.equal(M.timeAgo(1000, 1000 + 86400 * 1000 + 5), 'ayer');
});

test('findMatches: sin tildes ni mayúsculas, con contexto y máximo', () => {
  const hits = M.findMatches(['El CICLO del agua', 'evaporación y condensación', 'Ciclo'], 'ciclo');
  assert.deepEqual(hits.map((h) => h.page), [0, 2]);
  assert.equal(hits[0].match, 'CICLO');
  assert.equal(M.findMatches(['Evaporación'], 'evaporacion')[0].match, 'Evaporación');
  assert.equal(M.findMatches(['aaaa'], 'a').length, 0, 'mínimo 2 letras');
  assert.equal(M.findMatches(['aa '.repeat(500)], 'aa', 10).length, 10);
});

test('zoom por pasos con topes', () => {
  assert.equal(M.stepZoom(1, 1), 1.1);
  assert.equal(M.stepZoom(1, -1), 0.9);
  assert.equal(M.stepZoom(4, 1), 4);
  assert.equal(M.stepZoom(0.5, -1), 0.5);
  assert.equal(M.stepZoom(1.3, -1), 1.25);
});

test('quiz y apuntes para Aprende con Iris', () => {
  const qs = [{ enunciado: '¿A?', opciones: ['Sí', 'No'], correcta: 0, explicacion: 'Porque sí.' }, { enunciado: '¿B?', opciones: ['x', 'y'], correcta: 1 }];
  assert.deepEqual(M.quizScore(qs, [0, 0]), { ok: 1, done: 2, total: 2 });
  assert.deepEqual(M.quizScore(qs, [null, 1]), { ok: 1, done: 1, total: 2 });
  const notes = M.notesBlock({ nombre: 'guía.pdf', resumen: 'Todo bien.', preguntas: qs });
  assert.match(notes, /guía\.pdf/);
  assert.match(notes, /¿A\? → Sí\. Porque sí\./);
  assert.ok(M.notesBlock({ resumen: 'x'.repeat(9000) }).length <= M.NOTES_MAX);
  assert.equal(M.topicFromName('mi_guia_final.pdf'), 'mi guia final');
  assert.equal(M.topicFromName('x.pdf', '  Fotosíntesis '), 'Fotosíntesis');
  assert.equal(M.topicFromName(''), 'Mis apuntes');
});

test('widgetSummary y briefText', () => {
  assert.equal(M.widgetSummary({}).empty, true);
  const s = { recientes: [{ doc: 'abc', nombre: 'Guía.pdf', pagina: 3, paginas: 10 }], pedidos: [{ estado: 'listo' }, { estado: 'esperando' }] };
  const w = M.widgetSummary(s);
  assert.equal(w.detail, 'Página 3 de 10');
  assert.equal(w.extra, '1 respuesta de Iris');
  assert.notEqual(w.sig, M.widgetSummary({ ...s, recientes: [{ ...s.recientes[0], pagina: 4 }] }).sig);
  assert.match(M.briefText(null), /ningún PDF/);
  assert.ok(M.briefText({ nombre: 'x'.repeat(400), pagina: 1, paginas: 2 }).length <= 280);
});

test('una sola página se dice en singular', () => {
  assert.equal(M.paginas(1), '1 página');
  assert.equal(M.paginas(12), '12 páginas');
});
