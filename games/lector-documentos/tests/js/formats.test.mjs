// node --test tests/js — lectores de formatos con los archivos de prueba propios y archivos hostiles.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { openDocument } from '../../ui/formats/detect.js';
import { writeZip, openZip } from '../../ui/formats/zip.js';
import { parseXml, textOf } from '../../ui/formats/xml.js';
import { parseCsvText, detectDelimiter, parseMd } from '../../ui/formats/plain.js';
import { docSections, sectionCount, blockText } from '../../ui/model.js';

const FX = new URL('../fixtures/', import.meta.url);
const load = (f) => new Uint8Array(readFileSync(new URL(f, FX)));
const open = (f) => openDocument(load(f), f);
const allText = (d) => docSections(d).map((s) => s.label + '\n' + s.text).join('\n');
const code = async (p) => { try { await p; return 'ok'; } catch (e) { return e.code; } };
const enc = (s) => new TextEncoder().encode(s);

const CT = '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>';
const RELS = '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>';
const W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"';
const docx = (body, extra = []) => writeZip([['[Content_Types].xml', CT], ['_rels/.rels', RELS],
  ['word/document.xml', `<?xml version="1.0"?><w:document ${W}><w:body>${body}</w:body></w:document>`], ...extra]);

test('Word: títulos, listas, tabla, imagen y metadatos', async () => {
  const d = await open('informe.docx');
  assert.equal(d.tipo, 'texto');
  assert.equal(d.formato, 'docx');
  assert.equal(d.titulo, 'Informe de prueba');
  assert.equal(d.blocks[0].lvl, 1);
  assert.ok(d.blocks.some((b) => b.list));
  const table = d.blocks.find((b) => b.t === 'table');
  assert.equal(table.rows.length, 3);
  assert.ok(d.blocks.some((b) => b.t === 'img' && b.ref));
  assert.ok(d.media.size >= 1);
  assert.match(allText(d), /cosecha de otoño/);
});

test('OpenDocument y RTF dan el mismo texto que Word', async () => {
  for (const f of ['informe.odt', 'informe.rtf']) {
    const d = await open(f);
    assert.equal(d.tipo, 'texto', f);
    assert.match(allText(d), /Informe del huerto escolar/, f);
    assert.match(allText(d), /cosecha de otoño/, f);
  }
});

test('Excel y Calc: varias hojas, números y celdas combinadas', async () => {
  for (const f of ['ventas.xlsx', 'ventas.ods']) {
    const d = await open(f);
    assert.equal(d.tipo, 'hoja', f);
    assert.ok(d.hojas.length >= 2, f);
    assert.equal(d.hojas[0].nombre, 'Ventas', f);
    assert.equal(d.hojas[0].filas[0][0].v, 'Mes', f);
    assert.ok(d.hojas[0].filas.flat().some((c) => c && c.num), f);
    assert.equal(sectionCount(d), d.hojas.length, f);
    const s = docSections(d, 1);
    assert.match(s[0].label, /^Hoja «/, f);
    assert.match(s[0].text, /^fila\tA\tB/, f);
  }
  const x = await open('ventas.xlsx');
  assert.ok((x.hojas[0].merges || []).length >= 1 || x.hojas.some((h) => (h.merges || []).length));
});

test('PowerPoint e Impress: diapositivas, notas e imágenes', async () => {
  for (const f of ['clase.pptx', 'clase.odp']) {
    const d = await open(f);
    assert.equal(d.tipo, 'diapos', f);
    assert.ok(d.diapos.length >= 3, f);
    assert.ok(d.diapos[0].w > d.diapos[0].h, f);
    const secs = docSections(d);
    assert.equal(secs.length, d.diapos.length, f);
    assert.match(secs[0].label, /^Diapositiva 1/, f);
    assert.match(allText(d), /Clase de ciencias/, f);
  }
  const p = await open('clase.pptx');
  assert.ok(p.diapos.some((s) => s.notas && s.notas.length), 'notas del orador');
  assert.ok(p.diapos.some((s) => s.items.some((it) => it.img && it.img.ref)), 'imagen');
});

test('TXT, CSV y Markdown', async () => {
  const t = await open('notas.txt');
  assert.match(allText(t), /canción/);
  const c = await open('datos.csv');
  assert.equal(c.tipo, 'hoja');
  assert.equal(c.hojas[0].filas[1][0].v, 'Ana; la de arriba');
  const m = await open('guia.md');
  assert.equal(m.blocks[0].lvl, 1);
  assert.ok(m.blocks[1].runs.some((r) => r.b));
  const txt = allText(m);
  assert.match(txt, /\[imagen bloqueada: img\]/);
  assert.match(txt, /<script>alert\(1\)<\/script>/, 'el HTML crudo queda como texto');
});

test('formatos antiguos, protegidos y dañados dan un mensaje claro', async () => {
  for (const f of ['informe.doc', 'ventas.xls', 'clase.ppt']) {
    let err;
    try { await open(f); } catch (e) { err = e; }
    assert.equal(err.code, 'legacy', f);
    assert.match(err.message, /guárdalo como \.(docx|xlsx|pptx)/, f);
  }
  assert.equal(await code(open('protegido.docx')), 'cifrado');
  assert.equal(await code(open('danado.docx')), 'danado');
  assert.equal(await code(openDocument(new Uint8Array(0), 'x.docx')), 'vacio');
  assert.equal(await code(openDocument(enc('%PDF-1.7 hola'), 'x.pdf')), 'formato');
  assert.equal(await code(openDocument(enc('hola'), 'x.exe')), 'formato');
  assert.equal(await code(openDocument(writeZip([['a.txt', 'x']]), 'x.zip')), 'formato');
  assert.equal(await code(openDocument(enc('basura que no es zip'), 'x.xlsx')), 'danado');
  assert.equal(await code(openDocument(enc('{\\rtf1 sin cerrar'), 'x.rtf')), 'ok');
});

test('XML: sin entidades externas ni expansión (XXE / billion laughs)', () => {
  const src = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd"><!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]><r>&x;&b;&amp;&#233;</r>';
  const r = parseXml(src);
  assert.equal(r.n, 'r');
  const t = textOf(r);
  assert.ok(!t.includes('root:'));
  assert.ok(!t.includes('aaaaaaaaaa'));
  assert.ok(t.endsWith('&é'));
});

test('Word hostil: enlaces e imágenes externas no se cargan', async () => {
  const rels = '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    + '<Relationship Id="rL" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://ejemplo.invalid/x" TargetMode="External"/>'
    + '<Relationship Id="rI" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="https://ejemplo.invalid/rastreo.png" TargetMode="External"/></Relationships>';
  const body = '<w:p><w:hyperlink r:id="rL"><w:r><w:t>enlace</w:t></w:r></w:hyperlink></w:p>'
    + '<w:p><w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"><wp:extent cx="100" cy="100"/><wp:docPr id="1" name="x"/>'
    + '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:blipFill><a:blip r:link="rI"/></pic:blipFill></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
    + '<w:p><w:r><w:t xml:space="preserve">&lt;script&gt;alert(1)&lt;/script&gt;</w:t></w:r></w:p>';
  const d = await openDocument(docx(body, [['word/_rels/document.xml.rels', rels]]), 'h.docx');
  const runs = d.blocks.flatMap((b) => b.runs || []);
  assert.ok(runs.some((r) => r.x === 'enlace' && r.href === 'https://ejemplo.invalid/x'));
  const imgs = JSON.stringify(d).match(/rastreo/g);
  assert.equal(imgs, null, 'la URL de la imagen externa no llega al modelo');
  assert.ok(d.avisos.some((a) => /externas/.test(a)));
  assert.equal(d.media.size, 0);
  assert.ok(runs.some((r) => r.x === '<script>alert(1)</script>'), 'texto literal');
});

test('ZIP: rutas raras y bombas de descompresión', async () => {
  const z = openZip(writeZip([['../../fuera.xml', '<x/>'], ['ok.xml', '<x/>']]));
  assert.ok(z.has('ok.xml'));
  // contenido declarado mayor que el límite: el lector lo rechaza
  const big = writeZip([['[Content_Types].xml', CT], ['word/document.xml', 'x']]);
  const dv = new DataView(big.buffer);
  // tamaño sin comprimir enorme en el directorio central
  for (let i = big.length - 22; i >= 0; i--) {
    if (dv.getUint32(i, true) === 0x02014b50 && new TextDecoder().decode(big.slice(i + 46, i + 46 + 17)) === 'word/document.xml') {
      dv.setUint32(i + 24, 0xfffffff0, true);
      break;
    }
  }
  const c = await code(openDocument(big, 'bomba.docx'));
  assert.ok(['grande', 'danado'].includes(c), c);
});

test('CSV: delimitador y comillas', () => {
  assert.equal(detectDelimiter('a;b;c\n1;2;3'), ';');
  assert.equal(detectDelimiter('a\tb\n1\t2'), '\t');
  const rows = parseCsvText('a,"b, con coma","c ""citado"""\n1,2,3', ',');
  assert.deepEqual(rows[0], ['a', 'b, con coma', 'c "citado"']);
});

test('Markdown: los enlaces se quedan como texto y el HTML no se interpreta', () => {
  const d = parseMd(enc('# T\n\n[clic](javascript:alert(1)) <img src=x onerror=alert(1)>\n'));
  const t = d.blocks.map(blockText).join('\n');
  assert.match(t, /clic/);
  assert.match(t, /<img src=x onerror=alert\(1\)>/);
  assert.ok(!d.blocks.flatMap((b) => b.runs || []).some((r) => /^javascript:/i.test(r.href || '') && !r.x));
});
