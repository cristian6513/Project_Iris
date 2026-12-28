/**
 * Lector de documentos — OpenDocument: texto (.odt), hoja (.ods) y presentación (.odp).
 */
import { parseXml, kids, kid, findAll, find, textOf } from './xml.js';
import {
  DocError, newDoc, addWarning, imageBlock, loadMedia, collectRefs, mergeRuns, listMarker,
  finishSheet, MAX_ROWS, MAX_COLS, runsText, bulletChar,
} from './common.js';

async function xmlOf(zip, name) {
  if (!zip.has(name)) return null;
  try { return parseXml(await zip.text(name)); } catch { throw new DocError('danado', 'Una parte del documento está dañada (' + name + ').'); }
}

/** ¿Cifrado? (ODF guarda los datos de cifrado en el manifiesto). */
export async function odfEncrypted(zip) {
  if (!zip.has('META-INF/manifest.xml')) return false;
  const s = await zip.text('META-INF/manifest.xml');
  return /encryption-data|encrypted-package/.test(s);
}

export async function odfKind(zip) {
  const mt = zip.has('mimetype') ? (await zip.text('mimetype')).trim() : '';
  if (/opendocument\.(text|text-template)/.test(mt)) return 'odt';
  if (/opendocument\.(spreadsheet|spreadsheet-template)/.test(mt)) return 'ods';
  if (/opendocument\.(presentation|presentation-template)/.test(mt)) return 'odp';
  return null;
}

/** Estilos automáticos y con nombre: nombre → { b, i, u, s, sup, sub, size, parent, family }. */
function readStyles(...roots) {
  const map = new Map();
  const lists = new Map();
  for (const root of roots) {
    if (!root) continue;
    for (const st of findAll(root, 'style:style')) {
      const tp = kid(st, 'style:text-properties');
      const f = { parent: st.a['style:parent-style-name'], family: st.a['style:family'], outline: st.a['style:default-outline-level'] };
      if (/^(title|t[ií]tulo)$/i.test(st.a['style:display-name'] || st.a['style:name'] || '')) f.outline = '1';
      if (tp) {
        if (tp.a['fo:font-weight']) f.b = /bold|[6-9]00/.test(tp.a['fo:font-weight']);
        if (tp.a['fo:font-style']) f.i = /italic|oblique/.test(tp.a['fo:font-style']);
        if (tp.a['style:text-underline-style']) f.u = tp.a['style:text-underline-style'] !== 'none';
        if (tp.a['style:text-line-through-style']) f.s = tp.a['style:text-line-through-style'] !== 'none';
        const pos = tp.a['style:text-position'];
        if (pos) { f.sup = /^super|^[1-9]/.test(pos); f.sub = /^sub|^-/.test(pos); }
        if (tp.a['fo:font-size'] && /pt$/.test(tp.a['fo:font-size'])) f.size = parseFloat(tp.a['fo:font-size']);
      }
      const pp = kid(st, 'style:paragraph-properties');
      const al = pp?.a['fo:text-align'];
      if (al) f.align = al === 'center' ? 'center' : al === 'end' || al === 'right' ? 'right' : al === 'justify' ? 'justify' : undefined;
      map.set(st.a['style:name'], f);
    }
    for (const ls of findAll(root, 'text:list-style')) {
      const levels = [];
      for (const l of ls.c) {
        if (typeof l !== 'object') continue;
        const n = Number(l.a['text:level'] || 1) - 1;
        if (l.n === 'text:list-level-style-number') levels[n] = { kind: fmtKind(l.a['style:num-format']), start: Number(l.a['text:start-value'] || 1) };
        else if (l.n === 'text:list-level-style-bullet') levels[n] = { kind: 'bullet', char: l.a['text:bullet-char'] || '•' };
        else levels[n] = { kind: 'none' };
      }
      lists.set(ls.a['style:name'], levels);
    }
  }
  return { map, lists };
}
const fmtKind = (f) => (f === 'a' ? 'lowerLetter' : f === 'A' ? 'upperLetter' : f === 'i' ? 'lowerRoman' : f === 'I' ? 'upperRoman' : !f ? 'none' : 'decimal');

function styleChain(styles, name, prop) {
  for (let i = 0, cur = name; cur && i < 20; i++) {
    const s = styles.map.get(cur);
    if (!s) return undefined;
    if (s[prop] !== undefined) return s[prop];
    cur = s.parent;
  }
  return undefined;
}
function fmtOf(styles, name, base) {
  const f = { ...base };
  for (const k of ['b', 'i', 'u', 's', 'sup', 'sub']) { const v = styleChain(styles, name, k); if (v !== undefined) f[k] = v; }
  return f;
}

// ------------------------------------------------------------ texto común
function odfRuns(node, ctx, base, href, extra) {
  const runs = [];
  for (const el of node.c) {
    if (typeof el === 'string') { runs.push({ x: el.replace(/[\r\n\t ]+/g, ' '), ...base, ...(href ? { href } : {}) }); continue; }
    switch (el.n) {
      case 'text:s': runs.push({ x: ' '.repeat(Math.min(200, Number(el.a['text:c'] || 1))), ...base }); break;
      case 'text:tab': runs.push({ x: '\t', ...base }); break;
      case 'text:line-break': runs.push({ x: '\n', ...base }); break;
      case 'text:span': runs.push(...odfRuns(el, ctx, fmtOf(ctx.styles, el.a['text:style-name'], base), href, extra)); break;
      case 'text:a': runs.push(...odfRuns(el, ctx, base, el.a['xlink:href'] || href, extra)); break;
      case 'text:note': case 'text:annotation': case 'office:annotation': case 'text:bookmark': case 'text:bookmark-start':
      case 'text:bookmark-end': case 'text:soft-page-break': case 'text:tracked-changes': case 'text:deletion': break;
      case 'draw:frame': case 'draw:a': case 'draw:custom-shape': case 'draw:rect': case 'draw:g':
        odfDrawing(el, ctx, extra); break;
      default: runs.push(...odfRuns(el, ctx, base, href, extra)); // campos, metadatos…
    }
  }
  return runs;
}

function odfDrawing(el, ctx, extra) {
  for (const img of findAll(el, 'draw:image')) {
    const href = img.a['xlink:href'] || '';
    const alt = textOf(kid(el, 'svg:title') || kid(el, 'svg:desc') || { c: [] }).slice(0, 200);
    const w = cssToPt(el.a['svg:width']) * 4 / 3, h = cssToPt(el.a['svg:height']) * 4 / 3;
    if (/^[a-z][a-z0-9+.-]*:/i.test(href)) { extra.push(imageBlock('', { external: true, alt, w, h })); addWarning(ctx.doc, 'Se bloquearon imágenes externas (enlaces a internet).'); } else if (href) extra.push(imageBlock(href.replace(/^\.\//, ''), { alt, w, h }));
    break; // la primera imagen (las siguientes suelen ser versiones alternativas)
  }
  for (const box of findAll(el, 'draw:text-box')) extra.push(...odfBlocks(box, ctx));
}

function odfParagraph(el, ctx, list) {
  const name = el.a['text:style-name'];
  const extra = [];
  const runs = mergeRuns(odfRuns(el, ctx, fmtOf(ctx.styles, name, {}), null, extra));
  // recorta espacios de los extremos
  if (runs.length) { runs[0].x = runs[0].x.replace(/^ +/, ''); runs[runs.length - 1].x = runs[runs.length - 1].x.replace(/ +$/, ''); }
  const block = { t: 'p', runs: runs.filter((r) => r.x), lvl: 0 };
  const ol = styleChain(ctx.styles, name, 'outline');
  if (el.n === 'text:h') block.lvl = Math.max(1, Math.min(6, Number(el.a['text:outline-level'] || ol || 1)));
  else if (ol && !list) block.lvl = Math.max(1, Math.min(6, Number(ol)));
  const al = styleChain(ctx.styles, name, 'align');
  if (al) block.align = al;
  const size = styleChain(ctx.styles, name, 'size')
    || findAll(el, 'text:span').map((sp) => styleChain(ctx.styles, sp.a['text:style-name'], 'size')).find(Boolean);
  if (size) block.sz = size;
  if (list) block.list = list;
  const out = [];
  if (block.runs.length || !extra.length) out.push(block);
  out.push(...extra);
  return out;
}

function odfBlocks(container, ctx, depth = -1, listStyle = null) {
  const out = [];
  for (const el of container?.c || []) {
    if (typeof el !== 'object') continue;
    switch (el.n) {
      case 'text:p': case 'text:h': out.push(...odfParagraph(el, ctx, null)); break;
      case 'text:list': out.push(...odfList(el, ctx, depth + 1, el.a['text:style-name'] || listStyle)); break;
      case 'table:table': out.push(odfTable(el, ctx)); break;
      case 'text:section': case 'text:index-body': case 'text:table-of-content': case 'text:alphabetical-index':
      case 'text:illustration-index': case 'text:bibliography': case 'office:text': case 'draw:text-box':
        out.push(...odfBlocks(el, ctx, depth, listStyle)); break;
      case 'draw:frame': case 'draw:custom-shape': case 'draw:g': { const ex = []; odfDrawing(el, ctx, ex); out.push(...ex); break; }
      default: break;
    }
  }
  return out;
}

function odfList(list, ctx, depth, styleName) {
  const out = [];
  const levels = ctx.styles.lists.get(styleName) || [];
  const lv = levels[depth] || { kind: 'bullet', char: '•' };
  let n = (lv.start || 1) - 1;
  if (list.a['text:continue-numbering'] === 'true' && ctx.listCounters.has(styleName + ':' + depth)) n = ctx.listCounters.get(styleName + ':' + depth);
  for (const item of kids(list).filter((k) => k.n === 'text:list-item' || k.n === 'text:list-header')) {
    if (item.n === 'text:list-item') n = item.a['text:start-value'] ? Number(item.a['text:start-value']) : n + 1;
    let first = true;
    for (const el of item.c) {
      if (typeof el !== 'object') continue;
      if (el.n === 'text:p' || el.n === 'text:h') {
        const marker = first && item.n === 'text:list-item' ? (lv.kind === 'bullet' ? bulletChar(lv.char) : listMarker(lv.kind, n)) : '';
        out.push(...odfParagraph(el, ctx, { marker, depth }));
        first = false;
      } else if (el.n === 'text:list') out.push(...odfList(el, ctx, depth + 1, el.a['text:style-name'] || styleName));
    }
  }
  ctx.listCounters.set(styleName + ':' + depth, n);
  return out;
}

function odfTable(tbl, ctx) {
  const rows = [];
  for (const tr of findAll(tbl, 'table:table-row')) {
    const row = [];
    for (const tc of kids(tr)) {
      if (tc.n !== 'table:table-cell') continue; // las celdas cubiertas se omiten
      row.push({ blocks: odfBlocks(tc, ctx), cs: Number(tc.a['table:number-columns-spanned'] || 1), rs: Number(tc.a['table:number-rows-spanned'] || 1) });
    }
    rows.push(row);
  }
  return { t: 'table', rows };
}

// ------------------------------------------------------------ ODT
export async function parseOdt(zip, formato = 'odt') {
  const doc = newDoc('texto', formato);
  const content = await xmlOf(zip, 'content.xml');
  if (!content) throw new DocError('danado', 'No se encuentra el contenido del documento.');
  const stylesXml = await xmlOf(zip, 'styles.xml');
  const ctx = { styles: readStyles(stylesXml, content), doc, listCounters: new Map() };
  const body = find(content, 'office:text');
  doc.blocks = odfBlocks(body, ctx);
  const meta = await xmlOf(zip, 'meta.xml');
  doc.titulo = meta ? textOf(find(meta, 'title') || { c: [] }).trim() : '';
  await loadMedia(doc, zip, collectRefs(doc.blocks));
  if (!doc.blocks.length) addWarning(doc, 'El documento está vacío.');
  return doc;
}

// ------------------------------------------------------------ ODS
export async function parseOds(zip, formato = 'ods') {
  const doc = newDoc('hoja', formato);
  const content = await xmlOf(zip, 'content.xml');
  const sheetRoot = find(content, 'office:spreadsheet');
  if (!sheetRoot) throw new DocError('danado', 'No se encuentra la hoja de cálculo.');
  const stylesXml = await xmlOf(zip, 'styles.xml');
  const styles = readStyles(stylesXml, content);
  for (const t of kids(sheetRoot, 'table:table')) {
    const sheet = { nombre: t.a['table:name'] || 'Hoja', filas: [], merges: [], oculta: false, recortada: false };
    let r = 0;
    const rows = findAll(t, 'table:table-row');
    for (const tr of rows) {
      const rep = Math.max(1, Number(tr.a['table:number-rows-repeated'] || 1));
      const cells = [];
      let c = 0;
      for (const tc of kids(tr)) {
        if (tc.n !== 'table:table-cell' && tc.n !== 'table:covered-table-cell') continue;
        const crep = Math.max(1, Number(tc.a['table:number-columns-repeated'] || 1));
        const ps = kids(tc, 'text:p');
        const text = ps.map((p) => runsText(odfRuns(p, { styles, doc }, {}, null, []))).join('\n').trim();
        if (tc.n === 'table:table-cell' && text) {
          const type = tc.a['office:value-type'];
          const b = Boolean(styleChain(styles, tc.a['table:style-name'], 'b'));
          for (let k = 0; k < Math.min(crep, 64) && c + k < MAX_COLS; k++) cells[c + k] = { v: text, num: ['float', 'percentage', 'currency'].includes(type), b };
          const cs = Number(tc.a['table:number-columns-spanned'] || 1), rs = Number(tc.a['table:number-rows-spanned'] || 1);
          if ((cs > 1 || rs > 1) && r < MAX_ROWS) sheet.merges.push({ r, c, rs, cs });
        } else if (tc.n === 'table:table-cell') {
          const cs = Number(tc.a['table:number-columns-spanned'] || 1), rs = Number(tc.a['table:number-rows-spanned'] || 1);
          if ((cs > 1 || rs > 1) && r < MAX_ROWS) sheet.merges.push({ r, c, rs, cs });
        }
        if (c + crep > MAX_COLS && text) sheet.recortada = true;
        c += crep;
      }
      const hasData = cells.some(Boolean);
      if (hasData) {
        for (let k = 0; k < Math.min(rep, 1000); k++) {
          if (r + k >= MAX_ROWS) { sheet.recortada = true; break; }
          sheet.filas[r + k] = k === 0 ? cells : cells.map((x) => (x ? { ...x } : x));
        }
      }
      r += rep;
      if (r >= MAX_ROWS && hasData) { sheet.recortada = sheet.recortada || r > MAX_ROWS; }
      if (r >= MAX_ROWS) break;
    }
    doc.hojas.push(finishSheet(sheet));
  }
  if (!doc.hojas.length) throw new DocError('danado', 'La hoja de cálculo no tiene hojas.');
  if (doc.hojas.some((h) => h.recortada)) addWarning(doc, 'Hojas muy grandes: se muestran las primeras ' + MAX_ROWS.toLocaleString('es-CO') + ' filas y ' + MAX_COLS + ' columnas.');
  const meta = await xmlOf(zip, 'meta.xml');
  doc.titulo = meta ? textOf(find(meta, 'title') || { c: [] }).trim() : '';
  return doc;
}

// ------------------------------------------------------------ ODP
export function cssToPt(v) {
  const m = /^(-?[\d.]+)\s*(cm|mm|in|pt|pc|px)?$/.exec(String(v || '').trim());
  if (!m) return 0;
  const n = parseFloat(m[1]);
  return ({ cm: 28.3465, mm: 2.83465, in: 72, pt: 1, pc: 12, px: 0.75 })[m[2] || 'pt'] * n;
}

export async function parseOdp(zip, formato = 'odp') {
  const doc = newDoc('diapos', formato);
  const content = await xmlOf(zip, 'content.xml');
  const presRoot = find(content, 'office:presentation');
  if (!presRoot) throw new DocError('danado', 'No se encuentra la presentación.');
  const stylesXml = await xmlOf(zip, 'styles.xml');
  const styles = readStyles(stylesXml, content);
  // tamaño de página: patrón de la primera diapositiva → page-layout
  const pages = kids(presRoot, 'draw:page');
  let W = 0, H = 0;
  const mpName = pages[0]?.a['draw:master-page-name'];
  const mp = findAll(stylesXml, 'style:master-page').find((m) => m.a['style:name'] === mpName);
  const pl = findAll(stylesXml, 'style:page-layout').find((p) => p.a['style:name'] === mp?.a['style:page-layout-name']);
  const plp = kid(pl, 'style:page-layout-properties');
  if (plp) { W = cssToPt(plp.a['fo:page-width']); H = cssToPt(plp.a['fo:page-height']); }
  if (!W || !H) { W = 960; H = 540; }
  const ctx = { styles, doc, listCounters: new Map() };
  const refs = new Set();
  for (const pg of pages) {
    const items = [];
    for (const el of pg.c) {
      if (typeof el !== 'object' || el.n === 'presentation:notes' || el.n === 'office:forms') continue;
      odpShape(el, ctx, items);
    }
    const t = items.find((i) => i.title);
    const notes = kid(pg, 'presentation:notes');
    const notas = notes ? findAll(notes, 'draw:frame').filter((f) => f.a['presentation:class'] === 'notes')
      .map((f) => odfBlocks(kid(f, 'draw:text-box'), ctx).map((b) => runsText(b.runs)).join('\n')).join('\n').trim() : '';
    const slide = { w: W, h: H, items, titulo: t ? t.blocks.map((b) => runsText(b.runs)).join(' ').trim().slice(0, 120) : '', notas, oculta: false };
    for (const it of items) { if (it.img?.ref) refs.add(it.img.ref); collectRefs(it.blocks, refs); }
    doc.diapos.push(slide);
  }
  if (!doc.diapos.length) addWarning(doc, 'La presentación no tiene diapositivas.');
  await loadMedia(doc, zip, refs);
  const meta = await xmlOf(zip, 'meta.xml');
  doc.titulo = meta ? textOf(find(meta, 'title') || { c: [] }).trim() : '';
  return doc;
}

function odpShape(el, ctx, items, dx = 0, dy = 0) {
  if (el.n === 'draw:g') { for (const k of kids(el)) odpShape(k, ctx, items, dx, dy); return; }
  if (!/^draw:(frame|custom-shape|rect|ellipse|polygon|path|caption)$/.test(el.n)) return;
  const box = { x: cssToPt(el.a['svg:x']) + dx, y: cssToPt(el.a['svg:y']) + dy, w: cssToPt(el.a['svg:width']), h: cssToPt(el.a['svg:height']) };
  const cls = el.a['presentation:class'];
  if (['page-number', 'date-time', 'footer', 'header'].includes(cls)) return;
  const title = cls === 'title';
  const img = kid(el, 'draw:image');
  const tb = kid(el, 'draw:text-box');
  const tbl = kid(el, 'table:table');
  if (img && !tb && !tbl && !findAll(img, 'text:p').some((p) => textOf(p).trim())) {
    const href = img.a['xlink:href'] || '';
    const external = /^[a-z][a-z0-9+.-]*:/i.test(href);
    if (external) addWarning(ctx.doc, 'Se bloquearon imágenes externas (enlaces a internet).');
    if (href) items.push({ ...box, img: imageBlock(external ? '' : href.replace(/^\.\//, ''), { external, alt: textOf(kid(el, 'svg:title') || kid(el, 'svg:desc') || { c: [] }).slice(0, 200) }) });
    return;
  }
  let blocks = [];
  if (tbl) blocks = [odfTable(tbl, ctx)];
  else if (tb) blocks = odfBlocks(tb, ctx);
  else blocks = odfBlocks(el, ctx);
  const def = title ? 36 : cls === 'outline' || cls === 'subtitle' ? 24 : 18;
  for (const b of blocks) if (b.t === 'p' && !b.sz) b.sz = def;
  if (!blocks.some((b) => b.t === 'table' || runsText(b.runs).trim())) return;
  items.push({ ...box, blocks, title });
}
