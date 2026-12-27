/**
 * Lector de documentos — modelo neutro de documento y utilidades comunes.
 *
 * doc = { tipo: 'texto'|'hoja'|'diapos', formato, titulo, avisos: [],
 *         blocks (texto) | hojas (hoja) | diapos (diapos), media: Map(ref → {bytes, mime}) }
 * bloque: { t:'p', runs, lvl (0 normal, 1-6 título), list: {marker, depth}, align, quote }
 *         { t:'table', rows: [[{ blocks, cs, rs }]] } · { t:'img', ref|blocked|unsupported, alt, w, h }
 *         { t:'hr' } · { t:'code', text }
 * run:    { x: texto, b, i, u, s, sup, sub, href }   (los enlaces NUNCA se vuelven clicables)
 * hoja:   { nombre, filas: [[{ v, num, b } | null]], nrows, ncols, merges: [{ r, c, rs, cs }], oculta, recortada }
 * diapo:  { w, h (pt), titulo, items: [{ x, y, w, h, blocks, img, title }], notas, oculta }
 */
export class DocError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

export const MAX_ROWS = 20000;
export const MAX_COLS = 256;
export const MAX_MEDIA = 300;
export const MAX_MEDIA_BYTES = 60 * 1024 * 1024;

const IMG_MIME = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', jpe: 'image/jpeg', gif: 'image/gif', bmp: 'image/bmp', webp: 'image/webp', svg: 'image/svg+xml', ico: 'image/x-icon' };
export const extOf = (name) => (/\.([a-z0-9]+)$/i.exec(String(name || ''))?.[1] || '').toLowerCase();
export const imageMime = (name) => IMG_MIME[extOf(name)] || null;

/** Sniff de bytes de imagen (por si la extensión miente). */
export function sniffImage(b) {
  if (!b || b.length < 4) return null;
  if (b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47) return 'image/png';
  if (b[0] === 0xff && b[1] === 0xd8) return 'image/jpeg';
  if (b[0] === 0x47 && b[1] === 0x49 && b[2] === 0x46) return 'image/gif';
  if (b[0] === 0x42 && b[1] === 0x4d) return 'image/bmp';
  if (b[0] === 0x52 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x46 && b[8] === 0x57) return 'image/webp';
  return null;
}

export function newDoc(tipo, formato) {
  return { tipo, formato, titulo: '', avisos: [], blocks: [], hojas: [], diapos: [], media: new Map() };
}

export function addWarning(doc, text) {
  if (!doc.avisos.includes(text)) doc.avisos.push(text);
}

/** Bloque de imagen a partir de una ruta del paquete; lo externo queda bloqueado. */
export function imageBlock(ref, { alt = '', w = 0, h = 0, external = false } = {}) {
  if (external) return { t: 'img', blocked: true, alt, w, h };
  const ext = extOf(ref);
  if (!imageMime(ref) && !['png', 'jpg', 'jpeg', 'gif'].includes(ext)) return { t: 'img', unsupported: (ext || 'desconocido').toUpperCase(), alt, w, h };
  return { t: 'img', ref, alt, w, h };
}

/** Carga los bytes de las imágenes citadas (con límites). */
export async function loadMedia(doc, zip, refs) {
  let total = 0;
  let n = 0;
  for (const ref of refs) {
    if (doc.media.has(ref)) continue;
    if (n >= MAX_MEDIA) { addWarning(doc, 'Hay demasiadas imágenes: algunas no se muestran.'); break; }
    const size = zip.size(ref);
    if (!size || total + size > MAX_MEDIA_BYTES) { if (size) addWarning(doc, 'Algunas imágenes son demasiado grandes y no se muestran.'); continue; }
    try {
      const bytes = await zip.bytes(ref);
      if (!bytes) continue;
      const mime = sniffImage(bytes) || imageMime(ref);
      if (!mime) continue;
      doc.media.set(ref, { bytes, mime });
      total += size;
      n++;
    } catch { /* imagen dañada: se omite */ }
  }
}

/** Recoge las referencias de imagen de un árbol de bloques. */
export function collectRefs(blocks, out = new Set()) {
  for (const b of blocks || []) {
    if (b.t === 'img' && b.ref) out.add(b.ref);
    if (b.t === 'table') for (const row of b.rows) for (const c of row) if (c) collectRefs(c.blocks, out);
  }
  return out;
}

// ------------------------------------------------------------ celdas
export function colName(i) {
  let s = '';
  let n = i + 1;
  while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26); }
  return s;
}
export function parseRef(ref) {
  const m = /^\$?([A-Za-z]{1,3})\$?(\d+)$/.exec(String(ref || ''));
  if (!m) return null;
  let c = 0;
  for (const ch of m[1].toUpperCase()) c = c * 26 + (ch.charCodeAt(0) - 64);
  return { r: Number(m[2]) - 1, c: c - 1 };
}

const nf = new Map();
export function fmtNumber(v, decimals = null, grouping = true) {
  const key = decimals + ':' + grouping;
  if (!nf.has(key)) {
    nf.set(key, new Intl.NumberFormat('es-CO', decimals == null
      ? { maximumFractionDigits: 10, useGrouping: grouping }
      : { minimumFractionDigits: decimals, maximumFractionDigits: decimals, useGrouping: grouping }));
  }
  if (!Number.isFinite(v)) return String(v);
  return nf.get(key).format(decimals == null ? Number(v.toPrecision(12)) : v);
}

const pad = (n) => String(n).padStart(2, '0');
/** Número de serie de Excel → texto de fecha (dd/mm/aaaa [hh:mm]). */
export function serialToDate(v, date1904 = false, withTime = false, onlyTime = false) {
  if (!Number.isFinite(v)) return String(v);
  let days = Math.floor(v);
  const frac = v - days;
  if (!date1904 && days < 60) days += 1; // error histórico del 29/02/1900
  const ms = Date.UTC(date1904 ? 1904 : 1899, date1904 ? 0 : 11, date1904 ? 1 : 30) + days * 86400000;
  const d = new Date(ms);
  const secs = Math.round(frac * 86400);
  const hm = pad(Math.floor(secs / 3600) % 24) + ':' + pad(Math.floor(secs / 60) % 60);
  if (onlyTime) return hm;
  const date = pad(d.getUTCDate()) + '/' + pad(d.getUTCMonth() + 1) + '/' + d.getUTCFullYear();
  return withTime && secs ? date + ' ' + hm : date;
}

/** Recorta filas y columnas vacías al final y calcula el tamaño. */
export function finishSheet(sheet) {
  let nrows = 0, ncols = 0;
  for (let r = 0; r < sheet.filas.length; r++) {
    const row = sheet.filas[r];
    if (!row) continue;
    let last = -1;
    for (let c = row.length - 1; c >= 0; c--) if (row[c] && row[c].v !== '') { last = c; break; }
    row.length = last + 1;
    if (last >= 0) { nrows = r + 1; ncols = Math.max(ncols, last + 1); } else sheet.filas[r] = null;
  }
  sheet.filas.length = nrows;
  sheet.merges = sheet.merges.filter((m) => m.r < nrows && m.c < Math.max(ncols, 1) && (m.rs > 1 || m.cs > 1));
  for (const m of sheet.merges) { m.rs = Math.min(m.rs, nrows - m.r); m.cs = Math.min(m.cs, Math.max(ncols, m.c + 1) - m.c); ncols = Math.max(ncols, m.c + m.cs); }
  sheet.nrows = nrows;
  sheet.ncols = ncols;
  return sheet;
}

/** Texto de unos runs. */
export const runsText = (runs) => (runs || []).map((r) => r.x).join('');

/** Junta runs contiguos con el mismo formato (menos nodos en pantalla). */
const FLAGS = ['b', 'i', 'u', 's', 'sup', 'sub', 'code'];
export function mergeRuns(runs) {
  const out = [];
  let lastKey = null;
  for (const r of runs) {
    if (!r || !r.x) continue;
    const c = { x: String(r.x) };
    for (const k of FLAGS) if (r[k]) c[k] = true;
    if (r.href) c.href = String(r.href);
    const key = FLAGS.map((k) => (c[k] ? 1 : 0)).join('') + (c.href || '');
    if (key === lastKey) out[out.length - 1].x += c.x;
    else { out.push(c); lastKey = key; }
  }
  return out;
}

/** Viñeta legible: las de fuentes Symbol/Wingdings (zona privada) pasan a '•'. */
export const bulletChar = (c) => (!c || /^[\uf000-\uf8ff]/.test(c) ? '•' : c.slice(0, 2));

/** Marcador de lista: '1.', 'a)', 'iv.', '•'. */
export function listMarker(kind, n) {
  switch (kind) {
    case 'decimal': return n + '.';
    case 'lowerLetter': return toLetters(n).toLowerCase() + ')';
    case 'upperLetter': return toLetters(n) + ')';
    case 'lowerRoman': return toRoman(n).toLowerCase() + '.';
    case 'upperRoman': return toRoman(n) + '.';
    case 'none': return '';
    default: return '•';
  }
}
function toLetters(n) { return colName(Math.max(0, n - 1)); }
function toRoman(n) {
  const t = [[1000, 'M'], [900, 'CM'], [500, 'D'], [400, 'CD'], [100, 'C'], [90, 'XC'], [50, 'L'], [40, 'XL'], [10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']];
  let s = '';
  let v = Math.max(1, Math.min(3999, n));
  for (const [k, r] of t) while (v >= k) { s += r; v -= k; }
  return s;
}
