/**
 * Lector de documentos — texto plano (.txt), Markdown (.md), CSV/TSV y RTF.
 * El HTML que aparezca dentro de un Markdown se muestra como texto, nunca se interpreta.
 */
import { DocError, newDoc, addWarning, finishSheet, MAX_ROWS, MAX_COLS, mergeRuns } from './common.js';

export const MAX_TEXT_CHARS = 8 * 1024 * 1024;

/** Bytes → texto: BOM UTF-8/UTF-16, luego UTF-8 estricto y, si falla, Windows-1252. */
export function decodeText(bytes) {
  if (bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) return new TextDecoder('utf-8').decode(bytes.subarray(3));
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes.subarray(2));
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder('utf-16be').decode(bytes.subarray(2));
  try { return new TextDecoder('utf-8', { fatal: true }).decode(bytes); } catch {
    return new TextDecoder('windows-1252').decode(bytes);
  }
}

/** ¿Parece binario? (muchos NUL o caracteres de control). */
export function looksBinary(bytes) {
  const n = Math.min(bytes.length, 4096);
  let bad = 0;
  for (let i = 0; i < n; i++) { const c = bytes[i]; if (c === 0) return true; if (c < 9 || (c > 13 && c < 32)) bad++; }
  return n > 0 && bad / n > 0.1;
}

function clip(doc, text) {
  if (text.length > MAX_TEXT_CHARS) { addWarning(doc, 'El archivo es muy largo: se muestra el principio.'); return text.slice(0, MAX_TEXT_CHARS); }
  return text;
}

// ------------------------------------------------------------ TXT
export function parseTxt(bytes, formato = 'txt') {
  if (looksBinary(bytes)) throw new DocError('formato', 'Este archivo no es texto.');
  const doc = newDoc('texto', formato);
  const text = clip(doc, decodeText(bytes)).replace(/\r\n?/g, '\n');
  for (const para of text.split(/\n{2,}/)) {
    const x = para.replace(/\n+$/, '');
    if (x.trim()) doc.blocks.push({ t: 'p', runs: [{ x }], lvl: 0, pre: true });
  }
  if (!doc.blocks.length) addWarning(doc, 'El archivo está vacío.');
  return doc;
}

// ------------------------------------------------------------ CSV
export function detectDelimiter(text) {
  const sample = text.slice(0, 65536);
  let best = ',', bestScore = -1;
  for (const d of [',', ';', '\t', '|']) {
    const counts = [];
    let n = 0, q = false;
    for (let i = 0; i < sample.length && counts.length < 10; i++) {
      const ch = sample[i];
      if (ch === '"') q = !q;
      else if (!q && ch === d) n++;
      else if (!q && ch === '\n') { if (i > 0 && sample[i - 1] !== '\n') counts.push(n); n = 0; }
    }
    if (n) counts.push(n);
    if (!counts.length) continue;
    const min = Math.min(...counts);
    const score = min > 0 ? min * 10 + (counts.every((c) => c === counts[0]) ? 5 : 0) : 0;
    if (score > bestScore) { best = d; bestScore = score; }
  }
  return best;
}

export function parseCsvText(text, delim) {
  const rows = [];
  let row = [], field = '', q = false, i = 0;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    if (q) {
      if (ch === '"') { if (text[i + 1] === '"') { field += '"'; i += 2; continue; } q = false; i++; continue; }
      field += ch; i++; continue;
    }
    if (ch === '"' && field === '') { q = true; i++; continue; }
    if (ch === delim) { row.push(field); field = ''; i++; continue; }
    if (ch === '\r' || ch === '\n') {
      row.push(field); rows.push(row); row = []; field = '';
      if (ch === '\r' && text[i + 1] === '\n') i++;
      i++;
      if (rows.length > MAX_ROWS) break;
      continue;
    }
    field += ch; i++;
  }
  if (field !== '' || row.length) { row.push(field); rows.push(row); }
  return rows;
}

const NUM_RE = /^[-+]?(\d{1,3}([.,\s]\d{3})*|\d+)([.,]\d+)?%?$/;
export function parseCsv(bytes, formato = 'csv', nombre = 'Datos') {
  if (looksBinary(bytes)) throw new DocError('formato', 'Este archivo no es texto.');
  const doc = newDoc('hoja', formato);
  const text = clip(doc, decodeText(bytes));
  const delim = formato === 'tsv' ? '\t' : detectDelimiter(text);
  const rows = parseCsvText(text, delim);
  const sheet = { nombre: String(nombre).replace(/\.[^.]+$/, '').slice(0, 60) || 'Datos', filas: [], merges: [], oculta: false, recortada: rows.length > MAX_ROWS };
  for (let r = 0; r < Math.min(rows.length, MAX_ROWS); r++) {
    const cells = [];
    for (let c = 0; c < Math.min(rows[r].length, MAX_COLS); c++) {
      const v = rows[r][c];
      if (v !== '') cells[c] = { v, num: NUM_RE.test(v.trim()), b: false };
    }
    if (rows[r].length > MAX_COLS) sheet.recortada = true;
    sheet.filas[r] = cells;
  }
  doc.hojas.push(finishSheet(sheet));
  doc.delimitador = delim;
  if (sheet.recortada) addWarning(doc, 'Archivo muy grande: se muestran las primeras ' + MAX_ROWS.toLocaleString('es-CO') + ' filas.');
  return doc;
}

// ------------------------------------------------------------ Markdown
export function mdInline(text, base = {}) {
  const runs = [];
  let i = 0, buf = '';
  const flush = () => { if (buf) { runs.push({ x: buf, ...base }); buf = ''; } };
  while (i < text.length) {
    const ch = text[i];
    if (ch === '\\' && i + 1 < text.length && /[\\`*_{}[\]()#+\-.!~|>]/.test(text[i + 1])) { buf += text[i + 1]; i += 2; continue; }
    if (ch === '`') {
      const e = text.indexOf('`', i + 1);
      if (e > i) { flush(); runs.push({ x: text.slice(i + 1, e), ...base, code: true }); i = e + 1; continue; }
    }
    if (ch === '!' && text[i + 1] === '[') {
      const m = /^!\[([^\]]*)\]\(([^)\s]*)[^)]*\)/.exec(text.slice(i));
      if (m) { flush(); runs.push({ x: '[imagen bloqueada' + (m[1] ? ': ' + m[1] : '') + ']', ...base, i: true, blocked: m[2] }); i += m[0].length; continue; }
    }
    if (ch === '[') {
      const m = /^\[([^\]]+)\]\(([^)\s]*)[^)]*\)/.exec(text.slice(i));
      if (m) { flush(); runs.push(...mdInline(m[1], { ...base, href: m[2] })); i += m[0].length; continue; }
    }
    if ((ch === '*' || ch === '_') && text[i + 1] === ch) {
      const e = text.indexOf(ch + ch, i + 2);
      if (e > i + 2) { flush(); runs.push(...mdInline(text.slice(i + 2, e), { ...base, b: true })); i = e + 2; continue; }
    }
    if (ch === '~' && text[i + 1] === '~') {
      const e = text.indexOf('~~', i + 2);
      if (e > i + 2) { flush(); runs.push(...mdInline(text.slice(i + 2, e), { ...base, s: true })); i = e + 2; continue; }
    }
    if ((ch === '*' || ch === '_') && text[i + 1] && text[i + 1] !== ' ' && (ch === '*' || !/\w/.test(text[i - 1] || ''))) {
      const e = text.indexOf(ch, i + 1);
      if (e > i + 1 && text[e - 1] !== ' ') { flush(); runs.push(...mdInline(text.slice(i + 1, e), { ...base, i: true })); i = e + 1; continue; }
    }
    buf += ch; i++;
  }
  flush();
  return mergeRuns(runs.map((r) => { const o = { ...r }; delete o.blocked; return o; }));
}

const splitRow = (l) => l.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map((c) => c.trim());

export function parseMd(bytes, formato = 'md') {
  if (looksBinary(bytes)) throw new DocError('formato', 'Este archivo no es texto.');
  const doc = newDoc('texto', formato);
  const lines = clip(doc, decodeText(bytes)).replace(/\r\n?/g, '\n').split('\n');
  const B = doc.blocks;
  let para = [];
  const flush = () => { if (para.length) { B.push({ t: 'p', runs: mdInline(para.join(' ')), lvl: 0 }); para = []; } };
  const counters = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = /^\s*(```|~~~)/.exec(line);
    if (fence) {
      flush();
      const body = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) body.push(lines[i]);
      B.push({ t: 'code', text: body.join('\n') });
      continue;
    }
    if (!line.trim()) { flush(); counters.length = 0; continue; }
    let m;
    if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) { flush(); B.push({ t: 'p', runs: mdInline(m[2]), lvl: m[1].length }); continue; }
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); B.push({ t: 'hr' }); continue; }
    if (para.length && /^\s*(=+|-+)\s*$/.test(line)) { const t = para.join(' '); para = []; B.push({ t: 'p', runs: mdInline(t), lvl: line.includes('=') ? 1 : 2 }); continue; }
    if ((m = /^\s*>\s?(.*)$/.exec(line))) { flush(); B.push({ t: 'p', runs: mdInline(m[1]), lvl: 0, quote: true }); continue; }
    if ((m = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/.exec(line))) {
      flush();
      const depth = Math.min(6, Math.floor(m[1].replace(/\t/g, '    ').length / 2));
      counters.length = depth + 1;
      const ordered = /\d/.test(m[2]);
      if (ordered) counters[depth] = counters[depth] ? counters[depth] + 1 : Number(m[2].slice(0, -1));
      const task = /^\[( |x|X)\]\s+(.*)$/.exec(m[3]);
      B.push({ t: 'p', runs: mdInline(task ? task[2] : m[3]), lvl: 0, list: { marker: task ? (task[1] === ' ' ? '☐' : '☑') : ordered ? counters[depth] + '.' : '•', depth } });
      continue;
    }
    if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      flush();
      const rows = [splitRow(line).map((c) => ({ blocks: [{ t: 'p', runs: mdInline(c, { b: true }), lvl: 0 }], cs: 1, rs: 1 }))];
      for (i += 2; i < lines.length && lines[i].includes('|') && lines[i].trim(); i++) rows.push(splitRow(lines[i]).map((c) => ({ blocks: [{ t: 'p', runs: mdInline(c), lvl: 0 }], cs: 1, rs: 1 })));
      i--;
      B.push({ t: 'table', rows });
      continue;
    }
    if (/^ {4,}|\t/.test(line) && !para.length) { B.push({ t: 'code', text: line.replace(/^ {4}|\t/, ''), indent: true }); continue; }
    para.push(line.trim());
  }
  flush();
  // une bloques de código consecutivos con sangría
  for (let k = B.length - 1; k > 0; k--) if (B[k].t === 'code' && B[k - 1].t === 'code' && B[k].indent && B[k - 1].indent) { B[k - 1].text += '\n' + B[k].text; B.splice(k, 1); }
  for (const b of B) delete b.indent;
  if (!B.length) addWarning(doc, 'El archivo está vacío.');
  return doc;
}

// ------------------------------------------------------------ RTF
const SKIP_DEST = new Set(['fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'header', 'headerl', 'headerr', 'headerf', 'footer', 'footerl', 'footerr', 'footerf',
  'listtable', 'listoverridetable', 'rsidtbl', 'generator', 'xmlnstbl', 'datastore', 'themedata', 'colorschememapping', 'latentstyles', 'fldinst', 'object',
  'nonshppict', 'filetbl', 'revtbl', 'pgdsctbl', 'mmathPr', 'operator', 'author', 'company', 'title', 'subject', 'keywords', 'comment', 'doccomm', 'bkmkstart', 'bkmkend', 'shpinst', 'atnid', 'annotation', 'footnote']);

export function parseRtf(bytes, formato = 'rtf') {
  const src = new TextDecoder('latin1').decode(bytes);
  if (!src.startsWith('{\\rtf')) throw new DocError('danado', 'El archivo RTF no es válido.');
  const doc = newDoc('texto', formato);
  let cp = 'windows-1252';
  const mcp = /\\ansicpg(\d+)/.exec(src.slice(0, 2000));
  if (mcp) cp = { 1252: 'windows-1252', 1250: 'windows-1250', 1251: 'windows-1251', 1253: 'windows-1253', 1254: 'windows-1254', 65001: 'utf-8', 437: 'ibm866' }[mcp[1]] || 'windows-1252';
  // niveles de título desde la hoja de estilos (\sN … heading N; / Title;)
  const headStyles = new Map();
  const sheetAt = src.indexOf('{\\stylesheet');
  if (sheetAt >= 0) {
    const re = /\{\\s(\d+)[^{}]*?\s(heading\s*(\d)|title|t[íi]tulo\s*(\d)?)\s*;\}/gi;
    const sheetSrc = src.slice(sheetAt, sheetAt + 200000);
    let hm;
    while ((hm = re.exec(sheetSrc))) headStyles.set(Number(hm[1]), Math.min(6, Number(hm[3] || hm[4] || 1)));
  }
  let dec;
  try { dec = new TextDecoder(cp); } catch { dec = new TextDecoder('windows-1252'); }
  const st = { b: false, i: false, u: false, s: false, sup: false, sub: false, skip: false, uc: 1, lvl: 0, inTable: false };
  const stack = [];
  let runs = [];
  let cell = [];
  let rows = [];
  let row = [];
  let pendingHex = [];
  let skipChars = 0;
  let para = { lvl: 0, align: null, list: false };
  const flushHex = () => {
    if (pendingHex.length) { push(dec.decode(new Uint8Array(pendingHex))); pendingHex = []; }
  };
  const push = (x) => {
    if (st.skip || !x) return;
    runs.push({ x, b: st.b || undefined, i: st.i || undefined, u: st.u || undefined, s: st.s || undefined, sup: st.sup || undefined, sub: st.sub || undefined });
  };
  const target = () => (st.inTable ? cell : doc.blocks);
  const endPara = (force) => {
    flushHex();
    const clean = mergeRuns(runs.map((r) => Object.fromEntries(Object.entries(r).filter(([, v]) => v))));
    runs = [];
    if (!clean.length && !force) return;
    const txt = clean.map((r) => r.x).join('');
    const block = { t: 'p', runs: clean, lvl: para.lvl };
    if (para.align) block.align = para.align;
    const bm = /^\s*([•·\-–▪o§\uf000-\uf0ff]|\d+[.)]|[a-z][.)])\t/.exec(txt);
    if (bm && clean.length) { block.list = { marker: /[\d.)]$/.test(bm[1]) && /[.)]/.test(bm[1]) ? bm[1] : '•', depth: 0 }; clean[0].x = clean[0].x.slice(bm[0].length); }
    if (!st.inTable && rows.length) { doc.blocks.push({ t: 'table', rows }); rows = []; }
    if (clean.length || force) target().push(block);
  };
  let i = 0;
  const n = src.length;
  let depthCount = 0;
  while (i < n) {
    const ch = src[i];
    if (ch === '{') { flushHex(); stack.push({ ...st }); depthCount++; i++; if (depthCount > 200) throw new DocError('danado', 'El RTF tiene demasiados niveles.'); continue; }
    if (ch === '}') { flushHex(); const prev = stack.pop(); depthCount--; if (prev) { const inTable = st.inTable; Object.assign(st, prev); st.inTable = inTable; } i++; continue; }
    if (ch === '\r' || ch === '\n') { i++; continue; }
    if (ch !== '\\') {
      if (skipChars > 0) { skipChars--; i++; continue; }
      flushHex(); push(ch); i++; continue;
    }
    // palabra de control
    const nx = src[i + 1];
    if (nx === '\'') {
      const hex = src.substr(i + 2, 2);
      i += 4;
      if (skipChars > 0) { skipChars--; continue; }
      if (!st.skip) pendingHex.push(parseInt(hex, 16) || 0x3f);
      continue;
    }
    if (nx === '*') { st.skip = true; i += 2; continue; }
    if (nx && !/[a-zA-Z]/.test(nx)) {
      i += 2;
      flushHex();
      if (nx === '~') push('\u00a0');
      else if (nx === '_') push('‑');
      else if (nx === '\\' || nx === '{' || nx === '}') push(nx);
      else if (nx === '\n' || nx === '\r') endPara(false);
      continue;
    }
    const m = /^\\([a-zA-Z]{1,32})(-?\d{1,10})? ?/.exec(src.slice(i, i + 48));
    if (!m) { i++; continue; }
    i += m[0].length;
    const word = m[1];
    const arg = m[2] != null ? Number(m[2]) : null;
    if (word !== 'u') flushHex();
    if (SKIP_DEST.has(word)) { st.skip = true; continue; }
    if (skipChars > 0 && word !== 'u') { skipChars--; continue; }
    switch (word) {
      case 'par': case 'sect': endPara(true); break;
      case 'line': push('\n'); break;
      case 'tab': push('\t'); break;
      case 'emdash': push('—'); break;
      case 'endash': push('–'); break;
      case 'bullet': push('•'); break;
      case 'lquote': push('‘'); break;
      case 'rquote': push('’'); break;
      case 'ldblquote': push('“'); break;
      case 'rdblquote': push('”'); break;
      case 'b': st.b = arg !== 0; break;
      case 'i': st.i = arg !== 0; break;
      case 'ul': st.u = arg !== 0; break;
      case 'ulnone': st.u = false; break;
      case 'strike': st.s = arg !== 0; break;
      case 'super': st.sup = true; break;
      case 'sub': st.sub = true; break;
      case 'nosupersub': st.sup = st.sub = false; break;
      case 'plain': st.b = st.i = st.u = st.s = st.sup = st.sub = false; break;
      case 'pard': para = { lvl: 0, align: null }; st.inTable = false; break;
      case 'intbl': st.inTable = true; break;
      case 's': if (headStyles.has(arg)) para.lvl = headStyles.get(arg); break;
      case 'outlinelevel': para.lvl = arg != null && arg < 6 ? arg + 1 : 0; break;
      case 'qc': para.align = 'center'; break;
      case 'qr': para.align = 'right'; break;
      case 'qj': para.align = 'justify'; break;
      case 'uc': st.uc = arg ?? 1; break;
      case 'u': {
        flushHex();
        let c = arg ?? 63;
        if (c < 0) c += 65536;
        push(String.fromCharCode(c));
        skipChars = st.uc;
        break;
      }
      case 'cell': case 'nestcell':
        endPara(false);
        row.push({ blocks: cell, cs: 1, rs: 1 });
        cell = [];
        break;
      case 'row': case 'nestrow':
        if (cell.length || runs.length) { endPara(false); row.push({ blocks: cell, cs: 1, rs: 1 }); cell = []; }
        rows.push(row); row = [];
        st.inTable = false;
        break;
      case 'trowd':
        break;
      default: break;
    }
  }
  endPara(false);
  if (rows.length) doc.blocks.push({ t: 'table', rows });
  // quita párrafos vacíos repetidos
  doc.blocks = doc.blocks.filter((b, k, arr) => !(b.t === 'p' && !b.runs.length && arr[k - 1]?.t === 'p' && !arr[k - 1].runs.length));
  if (!doc.blocks.some((b) => b.t !== 'p' || b.runs.length)) addWarning(doc, 'El documento está vacío.');
  return doc;
}
