/**
 * Lector de documentos — Word (.docx), Excel (.xlsx) y PowerPoint (.pptx).
 * Solo se lee el XML del paquete; nada se ejecuta (ni macros ni fórmulas: se
 * muestra el último valor calculado que guardó Excel).
 */
import { parseXml, kids, kid, path, findAll, find, textOf, resolvePath } from './xml.js';
import {
  DocError, newDoc, addWarning, imageBlock, loadMedia, collectRefs, mergeRuns, listMarker,
  parseRef, fmtNumber, serialToDate, finishSheet, MAX_ROWS, MAX_COLS, runsText, bulletChar,
} from './common.js';

const EMU_PT = 12700;
const EMU_PX = 9525;
const REL_OFFICE = /\/officeDocument$/;

async function xmlOf(zip, name) {
  if (!name || !zip.has(name)) return null;
  const s = await zip.text(name);
  try { return parseXml(s); } catch { throw new DocError('danado', 'Una parte del documento está dañada (' + name + ').'); }
}

/** Relaciones de una parte: id → { target (ruta del paquete o URL), external, type }. */
async function relsOf(zip, part) {
  const i = part.lastIndexOf('/');
  const relPath = (i >= 0 ? part.slice(0, i + 1) : '') + '_rels/' + part.slice(i + 1) + '.rels';
  const x = await xmlOf(zip, relPath);
  const map = new Map();
  for (const r of kids(x, 'pr:Relationship').concat(kids(x, 'Relationship'))) {
    const external = r.a.TargetMode === 'External';
    map.set(r.a.Id, { target: external ? r.a.Target : resolvePath(part, r.a.Target), external, type: r.a.Type || '' });
  }
  return map;
}

async function mainPart(zip, fallback) {
  const rels = await relsOf(zip, '');
  for (const r of rels.values()) if (REL_OFFICE.test(r.type) && !r.external) return r.target;
  return fallback;
}

const on = (el, attr = 'w:val') => {
  if (!el) return false;
  const v = el.a[attr];
  return v == null || !['0', 'false', 'off', 'none'].includes(String(v).toLowerCase());
};

/** mc:AlternateContent → hijos de la opción moderna (o del Fallback). */
function altChildren(node) {
  const ch = kid(node, 'mc:Choice') || kid(node, 'mc:Fallback');
  return ch ? ch.c : [];
}

// ============================================================ DOCX
export async function parseDocx(zip, formato = 'docx') {
  const doc = newDoc('texto', formato);
  const main = await mainPart(zip, 'word/document.xml');
  const x = await xmlOf(zip, main);
  if (!x) throw new DocError('danado', 'No se encuentra el texto del documento Word.');
  const rels = await relsOf(zip, main);
  const styles = await docxStyles(zip, rels);
  const numbering = await docxNumbering(zip, rels);
  const ctx = { rels, styles, numbering, counters: new Map(), doc };
  const body = kid(x, 'w:body');
  doc.blocks = docxBlocks(body, ctx);
  // notas al pie y al final
  for (const [type, label] of [['footnotes', 'Notas al pie'], ['endnotes', 'Notas finales']]) {
    const rel = [...rels.values()].find((r) => r.type.endsWith('/' + type) && !r.external);
    const fx = rel ? await xmlOf(zip, rel.target) : null;
    if (!fx) continue;
    const notes = kids(fx, 'w:' + type.slice(0, -1)).filter((n) => Number(n.a['w:id']) > 0);
    const blocks = [];
    const nctx = { ...ctx, rels: await relsOf(zip, rel.target) };
    for (const n of notes) {
      const bs = docxBlocks(n, nctx);
      if (bs[0]?.t === 'p') bs[0].runs.unshift({ x: '[' + n.a['w:id'] + '] ' });
      blocks.push(...bs);
    }
    if (blocks.some((b) => b.t !== 'p' || runsText(b.runs).trim())) doc.blocks.push({ t: 'hr' }, { t: 'p', lvl: 3, runs: [{ x: label }] }, ...blocks);
  }
  const core = await xmlOf(zip, 'docProps/core.xml');
  doc.titulo = core ? textOf(find(core, 'title') || { c: [] }).trim() : '';
  await loadMedia(doc, zip, collectRefs(doc.blocks));
  if (!doc.blocks.length) addWarning(doc, 'El documento está vacío.');
  return doc;
}

async function docxStyles(zip, rels) {
  const rel = [...rels.values()].find((r) => r.type.endsWith('/styles') && !r.external);
  const x = await xmlOf(zip, rel?.target || 'word/styles.xml');
  const map = new Map();
  for (const s of kids(x, 'w:style')) {
    const id = s.a['w:styleId'];
    const name = (kid(s, 'w:name')?.a['w:val'] || '').toLowerCase();
    const ol = path(s, 'w:pPr', 'w:outlineLvl')?.a['w:val'];
    const rpr = kid(s, 'w:rPr');
    const numPr = path(s, 'w:pPr', 'w:numPr');
    map.set(id, {
      name, basedOn: kid(s, 'w:basedOn')?.a['w:val'], type: s.a['w:type'],
      lvl: /^heading (\d)$/.exec(name) ? Number(/^heading (\d)$/.exec(name)[1]) : name === 'title' ? 1 : ol != null && Number(ol) < 9 ? Number(ol) + 1 : null,
      title: name === 'title' || name === 'subtitle',
      quote: /quote|cita/.test(name),
      b: rpr ? (kid(rpr, 'w:b') ? on(kid(rpr, 'w:b')) : null) : null,
      i: rpr ? (kid(rpr, 'w:i') ? on(kid(rpr, 'w:i')) : null) : null,
      numId: numPr ? kid(numPr, 'w:numId')?.a['w:val'] : null,
      ilvl: numPr ? Number(kid(numPr, 'w:ilvl')?.a['w:val'] || 0) : 0,
    });
  }
  return map;
}

function styleProp(styles, id, prop) {
  for (let i = 0, cur = id; cur && i < 20; i++) {
    const s = styles.get(cur);
    if (!s) return null;
    if (s[prop] != null) return s[prop];
    cur = s.basedOn;
  }
  return null;
}

async function docxNumbering(zip, rels) {
  const rel = [...rels.values()].find((r) => r.type.endsWith('/numbering') && !r.external);
  const x = await xmlOf(zip, rel?.target);
  const abs = new Map();
  for (const a of kids(x, 'w:abstractNum')) {
    const lv = new Map();
    for (const l of kids(a, 'w:lvl')) lv.set(Number(l.a['w:ilvl']), { fmt: kid(l, 'w:numFmt')?.a['w:val'] || 'bullet', start: Number(kid(l, 'w:start')?.a['w:val'] || 1) });
    abs.set(a.a['w:abstractNumId'], lv);
  }
  const nums = new Map();
  for (const n of kids(x, 'w:num')) nums.set(n.a['w:numId'], abs.get(kid(n, 'w:abstractNumId')?.a['w:val']) || new Map());
  return nums;
}

function docxBlocks(container, ctx) {
  const out = [];
  for (const el of container?.c || []) {
    if (typeof el !== 'object') continue;
    if (el.n === 'w:p') out.push(...docxParagraph(el, ctx));
    else if (el.n === 'w:tbl') out.push(docxTable(el, ctx));
    else if (el.n === 'w:sdt') out.push(...docxBlocks(kid(el, 'w:sdtContent'), ctx));
    else if (el.n === 'w:customXml' || el.n === 'w:ins' || el.n === 'w:smartTag') out.push(...docxBlocks(el, ctx));
    else if (el.n === 'mc:AlternateContent') out.push(...docxBlocks({ c: altChildren(el) }, ctx));
  }
  return out;
}

function docxParagraph(p, ctx) {
  const ppr = kid(p, 'w:pPr');
  const styleId = path(ppr, 'w:pStyle')?.a['w:val'] || 'Normal';
  const { styles } = ctx;
  let lvl = styleProp(styles, styleId, 'lvl');
  const ol = path(ppr, 'w:outlineLvl')?.a['w:val'];
  if (ol != null && Number(ol) < 9) lvl = Number(ol) + 1;
  const base = { b: Boolean(styleProp(styles, styleId, 'b')), i: Boolean(styleProp(styles, styleId, 'i')) };
  const extra = [];
  const runs = mergeRuns(docxRuns(p, ctx, base, null, extra));
  const block = { t: 'p', runs, lvl: lvl ? Math.min(6, lvl) : 0 };
  const jc = path(ppr, 'w:jc')?.a['w:val'];
  if (jc === 'center' || jc === 'right' || jc === 'end' || jc === 'both') block.align = jc === 'end' ? 'right' : jc === 'both' ? 'justify' : jc;
  if (styleProp(styles, styleId, 'quote')) block.quote = true;
  // listas
  const numPr = path(ppr, 'w:numPr');
  const numId = numPr ? kid(numPr, 'w:numId')?.a['w:val'] : styleProp(styles, styleId, 'numId');
  if (numId && numId !== '0' && ctx.numbering.has(numId)) {
    const ilvl = Number((numPr ? kid(numPr, 'w:ilvl')?.a['w:val'] : styleProp(styles, styleId, 'ilvl')) || 0);
    const lv = ctx.numbering.get(numId).get(ilvl) || { fmt: 'bullet', start: 1 };
    const key = numId + ':' + ilvl;
    const n = ctx.counters.has(key) ? ctx.counters.get(key) + 1 : lv.start;
    ctx.counters.set(key, n);
    for (const k of [...ctx.counters.keys()]) { const [a, b] = k.split(':'); if (a === numId && Number(b) > ilvl) ctx.counters.delete(k); }
    if (!block.lvl) block.list = { marker: listMarker(lv.fmt, n), depth: ilvl };
  }
  const out = [];
  if (runs.length || !extra.length) out.push(block);
  out.push(...extra);
  return out;
}

function rprOf(rpr, base) {
  const f = { ...base };
  if (!rpr) return f;
  const b = kid(rpr, 'w:b'); if (b) f.b = on(b);
  const i = kid(rpr, 'w:i'); if (i) f.i = on(i);
  const u = kid(rpr, 'w:u'); if (u) f.u = on(u);
  const s = kid(rpr, 'w:strike') || kid(rpr, 'w:dstrike'); if (s) f.s = on(s);
  const va = kid(rpr, 'w:vertAlign')?.a['w:val'];
  if (va === 'superscript') f.sup = true;
  if (va === 'subscript') f.sub = true;
  if (kid(rpr, 'w:vanish') && on(kid(rpr, 'w:vanish'))) f.hidden = true;
  return f;
}

function docxRuns(node, ctx, base, href, extra) {
  const runs = [];
  for (const el of node.c) {
    if (typeof el !== 'object') continue;
    switch (el.n) {
      case 'w:r': {
        const f = rprOf(kid(el, 'w:rPr'), base);
        if (f.hidden) break;
        delete f.hidden;
        for (const c of el.c) {
          if (typeof c !== 'object') continue;
          let x = null;
          if (c.n === 'w:t') x = textOf(c);
          else if (c.n === 'w:tab' || c.n === 'w:ptab') x = '\t';
          else if (c.n === 'w:br' || c.n === 'w:cr') x = '\n';
          else if (c.n === 'w:noBreakHyphen') x = '‑';
          else if (c.n === 'w:sym') x = '•';
          else if (c.n === 'w:drawing' || c.n === 'w:pict' || c.n === 'w:object' || c.n === 'mc:AlternateContent') docxDrawing(c, ctx, extra);
          if (x != null) runs.push({ x, ...f, ...(href ? { href } : {}) });
        }
        break;
      }
      case 'w:hyperlink': {
        const rel = ctx.rels.get(el.a['r:id']);
        const h = rel?.external ? rel.target : el.a['w:anchor'] ? '#' + el.a['w:anchor'] : href;
        runs.push(...docxRuns(el, ctx, base, h, extra));
        break;
      }
      case 'w:ins': case 'w:smartTag': case 'w:customXml': case 'w:fldSimple': case 'w:bdo': case 'w:dir':
        runs.push(...docxRuns(el, ctx, base, href, extra));
        break;
      case 'w:sdt':
        runs.push(...docxRuns(kid(el, 'w:sdtContent') || { c: [] }, ctx, base, href, extra));
        break;
      case 'mc:AlternateContent':
        runs.push(...docxRuns({ c: altChildren(el) }, ctx, base, href, extra));
        break;
      default: break; // w:del, w:proofErr, marcadores…
    }
  }
  return runs;
}

/** Dibujos dentro de un run: imágenes y cuadros de texto (van después del párrafo). */
function docxDrawing(node, ctx, extra) {
  for (const box of findAll(node, 'w:txbxContent')) extra.push(...docxBlocks(box, ctx));
  const blips = findAll(node, 'a:blip');
  const ext = find(node, 'wp:extent');
  const dp = find(node, 'wp:docPr');
  const alt = (dp?.a.descr || dp?.a.title || '').slice(0, 200);
  const w = ext ? Math.round(Number(ext.a.cx) / EMU_PX) : 0;
  const h = ext ? Math.round(Number(ext.a.cy) / EMU_PX) : 0;
  for (const b of blips) {
    const id = b.a['r:embed'] || b.a['r:link'];
    const rel = ctx.rels.get(id);
    if (!rel) continue;
    if (rel.external || (!b.a['r:embed'] && b.a['r:link'])) { extra.push(imageBlock('', { alt, w, h, external: true })); addWarning(ctx.doc, 'Se bloquearon imágenes externas (enlaces a internet).'); } else extra.push(imageBlock(rel.target, { alt, w, h }));
  }
  if (!blips.length) {
    for (const im of findAll(node, 'v:imagedata')) {
      const rel = ctx.rels.get(im.a['r:id']);
      if (rel) extra.push(rel.external ? imageBlock('', { external: true }) : imageBlock(rel.target, { alt: im.a['o:title'] || '' }));
    }
  }
}

function docxTable(tbl, ctx) {
  const rows = [];
  const open = new Map(); // columna de cuadrícula → celda con vMerge abierto
  for (const tr of kids(tbl, 'w:tr').concat(findAll({ c: kids(tbl, 'w:sdt') }, 'w:tr'))) {
    const row = [];
    let col = 0;
    const cells = [];
    for (const el of tr.c) {
      if (typeof el !== 'object') continue;
      if (el.n === 'w:tc') cells.push(el);
      else if (el.n === 'w:sdt') cells.push(...findAll(el, 'w:tc'));
    }
    for (const tc of cells) {
      const pr = kid(tc, 'w:tcPr');
      const cs = Math.max(1, Number(path(pr, 'w:gridSpan')?.a['w:val'] || 1));
      const vm = path(pr, 'w:vMerge');
      if (vm && vm.a['w:val'] !== 'restart') {
        const prev = open.get(col);
        if (prev) { prev.rs++; col += cs; continue; }
      }
      const cell = { blocks: docxBlocks(tc, ctx), cs, rs: 1 };
      if (vm) open.set(col, cell); else open.delete(col);
      row.push(cell);
      col += cs;
    }
    rows.push(row);
  }
  return { t: 'table', rows };
}

// ============================================================ XLSX
const DATE_IDS = new Set([14, 15, 16, 17, 18, 19, 20, 21, 22, 27, 30, 36, 45, 46, 47, 50, 57]);
const TIME_IDS = new Set([18, 19, 20, 21, 45, 46, 47]);
const BUILTIN = { 1: '0', 2: '0.00', 3: '#,##0', 4: '#,##0.00', 9: '0%', 10: '0.00%', 11: '0.00E+00', 37: '#,##0', 38: '#,##0', 39: '#,##0.00', 40: '#,##0.00' };

function fmtInfo(id, code) {
  const c = String(code || BUILTIN[id] || '').replace(/"[^"]*"|\\.|\[[^\]]*\]/g, '');
  const isDate = DATE_IDS.has(id) || (/[dmyhs]/i.test(c) && !/^[#0.,%E+-]*$/.test(c));
  const decimals = /\.(0+)/.exec(c.split(';')[0])?.[1].length ?? (c ? 0 : null);
  return {
    date: isDate,
    time: TIME_IDS.has(id) || /h/i.test(c),
    onlyTime: isDate && !/[dy]/i.test(c) && /h/i.test(c),
    pct: c.includes('%'),
    sci: /E\+/i.test(c),
    decimals: c && c !== 'General' ? decimals : null,
    grouping: c.includes(','),
  };
}

export function formatCellNumber(v, info, date1904 = false) {
  if (!info) return fmtNumber(v);
  if (info.date) return serialToDate(v, date1904, info.time, info.onlyTime);
  if (info.pct) return fmtNumber(v * 100, info.decimals ?? 0, false) + ' %';
  if (info.sci) return v.toExponential(info.decimals ?? 2).replace('e', 'E');
  return fmtNumber(v, info.decimals, info.grouping || info.decimals == null);
}

export async function parseXlsx(zip, formato = 'xlsx') {
  const doc = newDoc('hoja', formato);
  const wbPath = await mainPart(zip, 'xl/workbook.xml');
  const wb = await xmlOf(zip, wbPath);
  if (!wb) throw new DocError('danado', 'No se encuentra el libro de Excel.');
  const rels = await relsOf(zip, wbPath);
  const date1904 = ['1', 'true'].includes(String(kid(wb, 'x:workbookPr')?.a.date1904));
  const relOf = (t) => [...rels.values()].find((r) => r.type.endsWith('/' + t) && !r.external)?.target;
  // cadenas compartidas
  const sst = [];
  const ss = await xmlOf(zip, relOf('sharedStrings'));
  for (const si of kids(ss, 'x:si')) {
    const t = kid(si, 'x:t');
    sst.push(t ? textOf(t) : kids(si, 'x:r').map((r) => textOf(kid(r, 'x:t'))).join(''));
  }
  // estilos
  const st = await xmlOf(zip, relOf('styles'));
  const customFmt = new Map(kids(kid(st, 'x:numFmts'), 'x:numFmt').map((f) => [Number(f.a.numFmtId), f.a.formatCode]));
  const fonts = kids(kid(st, 'x:fonts'), 'x:font').map((f) => Boolean(kid(f, 'x:b') && on(kid(f, 'x:b'), 'val')));
  const xfs = kids(kid(st, 'x:cellXfs'), 'x:xf').map((xf) => {
    const id = Number(xf.a.numFmtId || 0);
    return { info: id === 0 ? null : fmtInfo(id, customFmt.get(id)), b: fonts[Number(xf.a.fontId || 0)] || false };
  });
  const sheets = kids(kid(wb, 'x:sheets'), 'x:sheet');
  if (!sheets.length) throw new DocError('danado', 'El libro no tiene hojas.');
  for (const sh of sheets) {
    const rel = rels.get(sh.a['r:id']);
    const sheet = { nombre: sh.a.name || 'Hoja', filas: [], merges: [], oculta: sh.a.state === 'hidden' || sh.a.state === 'veryHidden', recortada: false };
    if (!rel || rel.external || !/worksheet$/.test(rel.type)) {
      if (rel && /chartsheet$/.test(rel.type)) sheet.aviso = 'Esta hoja es un gráfico: no se puede mostrar.';
      doc.hojas.push(finishSheet(sheet));
      continue;
    }
    const x = await xmlOf(zip, rel.target);
    const data = kid(x, 'x:sheetData');
    let rIdx = -1;
    for (const row of kids(data, 'x:row')) {
      rIdx = row.a.r ? Number(row.a.r) - 1 : rIdx + 1;
      if (rIdx >= MAX_ROWS) { sheet.recortada = true; break; }
      const cells = [];
      let cIdx = -1;
      for (const c of kids(row, 'x:c')) {
        const ref = parseRef(c.a.r);
        cIdx = ref ? ref.c : cIdx + 1;
        if (cIdx >= MAX_COLS) { sheet.recortada = true; continue; }
        const t = c.a.t || 'n';
        const v = kid(c, 'x:v');
        const xf = xfs[Number(c.a.s || 0)] || null;
        let text = '';
        let num = false;
        if (t === 's') text = sst[Number(textOf(v))] ?? '';
        else if (t === 'inlineStr') text = findAll(kid(c, 'x:is'), 'x:t').map(textOf).join('');
        else if (t === 'b') text = textOf(v) === '1' ? 'VERDADERO' : 'FALSO';
        else if (t === 'e' || t === 'str') text = textOf(v);
        else if (t === 'd') text = textOf(v).replace(/T00:00:00(\.0+)?Z?$/, '');
        else if (v) {
          const n = Number(textOf(v));
          if (Number.isFinite(n)) { text = formatCellNumber(n, xf?.info, date1904); num = true; } else text = textOf(v);
        }
        if (text === '') continue;
        cells[cIdx] = { v: text, num, b: Boolean(xf?.b) };
      }
      if (cells.length) sheet.filas[rIdx] = cells;
    }
    for (const m of kids(kid(x, 'x:mergeCells'), 'x:mergeCell')) {
      const [a, b] = String(m.a.ref || '').split(':').map(parseRef);
      if (a && b && a.r < MAX_ROWS && a.c < MAX_COLS) sheet.merges.push({ r: a.r, c: a.c, rs: b.r - a.r + 1, cs: b.c - a.c + 1 });
    }
    const srels = await relsOf(zip, rel.target);
    if ([...srels.values()].some((r) => /\/drawing$/.test(r.type))) addWarning(doc, 'Los gráficos e imágenes de las hojas no se muestran; solo las celdas.');
    doc.hojas.push(finishSheet(sheet));
  }
  if (doc.hojas.some((h) => h.recortada)) addWarning(doc, 'Hojas muy grandes: se muestran las primeras ' + MAX_ROWS.toLocaleString('es-CO') + ' filas y ' + MAX_COLS + ' columnas.');
  if (zip.names.some((n) => /vbaProject\.bin$/i.test(n))) addWarning(doc, 'El libro tiene macros: no se ejecutan (solo se leen las celdas).');
  const core = await xmlOf(zip, 'docProps/core.xml');
  doc.titulo = core ? textOf(find(core, 'title') || { c: [] }).trim() : '';
  return doc;
}

// ============================================================ PPTX
export async function parsePptx(zip, formato = 'pptx') {
  const doc = newDoc('diapos', formato);
  const presPath = await mainPart(zip, 'ppt/presentation.xml');
  const pres = await xmlOf(zip, presPath);
  if (!pres) throw new DocError('danado', 'No se encuentra la presentación.');
  const rels = await relsOf(zip, presPath);
  const sz = kid(pres, 'p:sldSz');
  const W = Number(sz?.a.cx || 12192000) / EMU_PT;
  const H = Number(sz?.a.cy || 6858000) / EMU_PT;
  const ids = kids(kid(pres, 'p:sldIdLst'), 'p:sldId');
  const phCache = new Map();
  const refs = new Set();
  for (const sid of ids) {
    const rel = rels.get(sid.a['r:id']);
    if (!rel || rel.external) continue;
    const sx = await xmlOf(zip, rel.target);
    if (!sx) continue;
    const srels = await relsOf(zip, rel.target);
    const layoutPath = [...srels.values()].find((r) => r.type.endsWith('/slideLayout'))?.target;
    const layout = await placeholders(zip, layoutPath, phCache);
    const master = layout.master;
    const ctx = { rels: srels, layout, master, doc };
    const items = [];
    pptShapes(path(sx, 'p:cSld', 'p:spTree'), ctx, items, null);
    const slide = { w: W, h: H, items, titulo: '', notas: '', oculta: sx.a.show === '0' };
    const t = items.find((i) => i.title && i.blocks?.length);
    slide.titulo = t ? t.blocks.map((b) => runsText(b.runs)).join(' ').trim().slice(0, 120) : '';
    const notesRel = [...srels.values()].find((r) => r.type.endsWith('/notesSlide') && !r.external);
    if (notesRel) {
      const nx = await xmlOf(zip, notesRel.target);
      const body = findAll(path(nx, 'p:cSld', 'p:spTree'), 'p:sp').filter((sp) => find(sp, 'p:ph')?.a.type === 'body');
      slide.notas = body.map((sp) => pptText(kid(sp, 'p:txBody'), 12).map((b) => runsText(b.runs)).join('\n')).join('\n').trim();
    }
    for (const it of items) { if (it.img?.ref) refs.add(it.img.ref); collectRefs(it.blocks, refs); }
    doc.diapos.push(slide);
  }
  if (!doc.diapos.length) addWarning(doc, 'La presentación no tiene diapositivas.');
  await loadMedia(doc, zip, refs);
  const core = await xmlOf(zip, 'docProps/core.xml');
  doc.titulo = core ? textOf(find(core, 'title') || { c: [] }).trim() : '';
  return doc;
}

/** Marcadores de posición de un diseño (y su patrón): clave → xfrm en pt. */
async function placeholders(zip, part, cache) {
  if (!part) return { byIdx: new Map(), byType: new Map(), master: { byIdx: new Map(), byType: new Map() } };
  if (cache.has(part)) return cache.get(part);
  const x = await xmlOf(zip, part);
  const res = { byIdx: new Map(), byType: new Map(), master: null };
  for (const sp of findAll(path(x, 'p:cSld', 'p:spTree'), 'p:sp')) {
    const ph = find(kid(sp, 'p:nvSpPr'), 'p:ph');
    const xf = xfrmOf(kid(sp, 'p:spPr'));
    if (!ph || !xf) continue;
    if (ph.a.idx != null && !res.byIdx.has(ph.a.idx)) res.byIdx.set(ph.a.idx, xf);
    const type = phType(ph.a.type);
    if (!res.byType.has(type)) res.byType.set(type, xf);
  }
  cache.set(part, res);
  const rels = await relsOf(zip, part);
  const next = [...rels.values()].find((r) => r.type.endsWith('/slideMaster'))?.target;
  res.master = next ? await placeholders(zip, next, cache) : { byIdx: new Map(), byType: new Map() };
  return res;
}
const phType = (t) => (t === 'ctrTitle' ? 'title' : !t || t === 'subTitle' || t === 'obj' ? 'body' : t);

function xfrmOf(spPr) {
  const xf = kid(spPr, 'a:xfrm') || kid(spPr, 'p:xfrm');
  const off = kid(xf, 'a:off'), ext = kid(xf, 'a:ext');
  if (!off || !ext) return null;
  return { x: Number(off.a.x) / EMU_PT, y: Number(off.a.y) / EMU_PT, w: Number(ext.a.cx) / EMU_PT, h: Number(ext.a.cy) / EMU_PT };
}

function phXfrm(ph, ctx) {
  const type = phType(ph.a.type);
  for (const src of [ctx.layout, ctx.master]) {
    if (!src) continue;
    if (ph.a.idx != null && src.byIdx.has(ph.a.idx)) return src.byIdx.get(ph.a.idx);
    if (src.byType.has(type)) return src.byType.get(type);
  }
  return null;
}

function applyGroup(xf, g) {
  if (!g) return xf;
  const sx = g.chW ? g.w / g.chW : 1, sy = g.chH ? g.h / g.chH : 1;
  return { x: g.x + (xf.x - g.chX) * sx, y: g.y + (xf.y - g.chY) * sy, w: xf.w * sx, h: xf.h * sy };
}

function pptShapes(tree, ctx, items, group) {
  for (const el of tree?.c || []) {
    if (typeof el !== 'object') continue;
    if (el.n === 'mc:AlternateContent') { pptShapes({ c: altChildren(el) }, ctx, items, group); continue; }
    if (el.n === 'p:grpSp') {
      const xf = kid(kid(el, 'p:grpSpPr'), 'a:xfrm');
      const g0 = xfrmOf(kid(el, 'p:grpSpPr'));
      const chOff = kid(xf, 'a:chOff'), chExt = kid(xf, 'a:chExt');
      let g = g0 && chOff && chExt ? { ...g0, chX: Number(chOff.a.x) / EMU_PT, chY: Number(chOff.a.y) / EMU_PT, chW: Number(chExt.a.cx) / EMU_PT, chH: Number(chExt.a.cy) / EMU_PT } : null;
      if (g && group) { const t = applyGroup(g, group); g = { ...g, ...t }; }
      pptShapes(el, ctx, items, g || group);
      continue;
    }
    const nv = kid(el, 'p:nvSpPr') || kid(el, 'p:nvPicPr') || kid(el, 'p:nvGraphicFramePr');
    const ph = nv ? find(nv, 'p:ph') : null;
    let xf = el.n === 'p:graphicFrame' ? xfrmOf(el) : xfrmOf(kid(el, 'p:spPr'));
    if (!xf && ph) xf = phXfrm(ph, ctx);
    if (xf) xf = applyGroup(xf, group);
    const isTitle = Boolean(ph && phType(ph.a.type) === 'title');
    const defSize = isTitle ? 40 : ph ? 24 : 18;
    const bullets = Boolean(ph && phType(ph.a.type) === 'body' && ph.a.type !== 'subTitle' && ph.a.type !== 'ctrTitle');
    if (el.n === 'p:sp') {
      const blocks = pptText(kid(el, 'p:txBody'), defSize, bullets);
      if (!blocks.some((b) => runsText(b.runs).trim())) continue;
      items.push({ ...(xf || { x: 36, y: 36 + items.length * 40, w: 600, h: 40 }), blocks, title: isTitle });
    } else if (el.n === 'p:pic') {
      const blip = find(kid(el, 'p:blipFill'), 'a:blip');
      const rel = ctx.rels.get(blip?.a['r:embed'] || blip?.a['r:link']);
      if (!rel || !xf) continue;
      const alt = (find(nv, 'p:cNvPr')?.a.descr || '').slice(0, 200);
      if (rel.external || !blip.a['r:embed']) addWarning(ctx.doc, 'Se bloquearon imágenes externas (enlaces a internet).');
      items.push({ ...xf, img: imageBlock(rel.external ? '' : rel.target, { alt, external: rel.external || !blip.a['r:embed'] }) });
    } else if (el.n === 'p:graphicFrame') {
      const tbl = find(el, 'a:tbl');
      if (tbl && xf) {
        const rows = kids(tbl, 'a:tr').map((tr) => kids(tr, 'a:tc').filter((tc) => !['1', 'true'].includes(tc.a.hMerge) && !['1', 'true'].includes(tc.a.vMerge))
          .map((tc) => ({ blocks: pptText(kid(tc, 'a:txBody'), 14), cs: Number(tc.a.gridSpan || 1), rs: Number(tc.a.rowSpan || 1) })));
        items.push({ ...xf, blocks: [{ t: 'table', rows }] });
      } else if (xf && findAll(el, 'a:graphicData').some((g) => /chart/.test(g.a.uri || ''))) {
        items.push({ ...xf, blocks: [{ t: 'p', runs: [{ x: '[Gráfico: no se puede mostrar]', i: true }] }] });
      }
    }
  }
}

function pptText(body, defSize, bullets = false) {
  const out = [];
  if (!body) return out;
  const counters = [];
  for (const p of kids(body, 'a:p')) {
    const ppr = kid(p, 'a:pPr');
    const lvl = Number(ppr?.a.lvl || 0);
    const runs = [];
    let size = 0;
    for (const el of p.c) {
      if (typeof el !== 'object') continue;
      if (el.n === 'a:r' || el.n === 'a:fld') {
        const pr = kid(el, 'a:rPr');
        if (!size && pr?.a.sz) size = Number(pr.a.sz) / 100;
        const href = path(pr, 'a:hlinkClick') ? '(enlace)' : undefined;
        runs.push({ x: textOf(kid(el, 'a:t')), b: pr?.a.b === '1' || pr?.a.b === 'true', i: pr?.a.i === '1' || pr?.a.i === 'true', u: Boolean(pr?.a.u && pr.a.u !== 'none'), s: Boolean(pr?.a.strike && pr.a.strike !== 'noStrike'), sup: Number(pr?.a.baseline || 0) > 0, sub: Number(pr?.a.baseline || 0) < 0, ...(href ? { href } : {}) });
      } else if (el.n === 'a:br') runs.push({ x: '\n' });
    }
    if (!size) { const e = kid(p, 'a:endParaRPr'); if (e?.a.sz) size = Number(e.a.sz) / 100; }
    const block = { t: 'p', runs: mergeRuns(runs.map((r) => Object.fromEntries(Object.entries(r).filter(([, v]) => v !== false)))), lvl: 0, sz: size || defSize };
    const algn = ppr?.a.algn;
    if (algn === 'ctr' || algn === 'r' || algn === 'just') block.align = algn === 'ctr' ? 'center' : algn === 'r' ? 'right' : 'justify';
    const bu = kid(ppr, 'a:buChar'), an = kid(ppr, 'a:buAutoNum');
    counters.length = lvl + 1;
    if (an) {
      counters[lvl] = (counters[lvl] || Number(an.a.startAt || 1) - 1) + 1;
      const kind = /^alphaLc/.test(an.a.type) ? 'lowerLetter' : /^alphaUc/.test(an.a.type) ? 'upperLetter' : /^romanLc/.test(an.a.type) ? 'lowerRoman' : /^romanUc/.test(an.a.type) ? 'upperRoman' : 'decimal';
      block.list = { marker: listMarker(kind, counters[lvl]), depth: lvl };
    } else if (bu) block.list = { marker: bulletChar(bu.a.char), depth: lvl };
    else if (bullets && !kid(ppr, 'a:buNone') && runs.length) block.list = { marker: '•', depth: lvl };
    else if (lvl > 0) block.list = { marker: '', depth: lvl };
    out.push(block);
  }
  // quita párrafos vacíos del final
  while (out.length && !runsText(out[out.length - 1].runs).trim()) out.pop();
  return out;
}
