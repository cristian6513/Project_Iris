/**
 * Lector de documentos — lectura de ZIP sin bibliotecas.
 * Lee el directorio central y descomprime con DecompressionStream('deflate-raw')
 * (nativo en WebView2/Chromium y en Node 18+). Solo lectura; con límites contra
 * «bombas zip». También escribe ZIP sin comprimir (para los ejemplos de la app).
 */
export const ZIP_LIMITS = { entries: 4000, entryBytes: 80 * 1024 * 1024, totalBytes: 300 * 1024 * 1024 };

export class ZipError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

const u16 = (b, o) => b[o] | (b[o + 1] << 8);
const u32 = (b, o) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;

export const isZip = (b) => b.length >= 4 && b[0] === 0x50 && b[1] === 0x4b && (b[2] === 3 || b[2] === 5) && (b[3] === 4 || b[3] === 6);

function decodeName(bytes, utf8) {
  try { return new TextDecoder(utf8 ? 'utf-8' : 'utf-8', { fatal: !utf8 }).decode(bytes); } catch {
    return Array.from(bytes, (c) => String.fromCharCode(c)).join('');
  }
}

/** Abre un ZIP. Devuelve { names, has(name), bytes(name), text(name), size(name) }. */
export function openZip(buf) {
  const b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let eocd = -1;
  for (let i = b.length - 22; i >= Math.max(0, b.length - 22 - 65535); i--) {
    if (b[i] === 0x50 && b[i + 1] === 0x4b && b[i + 2] === 5 && b[i + 3] === 6) { eocd = i; break; }
  }
  if (eocd < 0) throw new ZipError('danado', 'No es un ZIP válido (falta el directorio central).');
  let count = u16(b, eocd + 10);
  let cdOff = u32(b, eocd + 16);
  if (count === 0xffff || cdOff === 0xffffffff) {
    // ZIP64: localizador justo antes del EOCD
    const loc = eocd - 20;
    if (loc >= 0 && u32(b, loc) === 0x07064b50) {
      const z = Number(u32(b, loc + 8)) + u32(b, loc + 12) * 2 ** 32;
      if (z + 56 <= b.length && u32(b, z) === 0x06064b50) {
        count = Number(u32(b, z + 32)) + u32(b, z + 36) * 2 ** 32;
        cdOff = Number(u32(b, z + 48)) + u32(b, z + 52) * 2 ** 32;
      }
    }
  }
  if (count > ZIP_LIMITS.entries) throw new ZipError('grande', 'El archivo tiene demasiadas partes internas.');
  const entries = new Map();
  let p = cdOff;
  for (let n = 0; n < count; n++) {
    if (p + 46 > b.length || u32(b, p) !== 0x02014b50) throw new ZipError('danado', 'El directorio del ZIP está dañado.');
    const flags = u16(b, p + 8);
    const method = u16(b, p + 10);
    let csize = u32(b, p + 20);
    let usize = u32(b, p + 24);
    const nlen = u16(b, p + 28), xlen = u16(b, p + 30), clen = u16(b, p + 32);
    let local = u32(b, p + 42);
    const name = decodeName(b.subarray(p + 46, p + 46 + nlen), (flags & 0x800) !== 0);
    // extra ZIP64
    let x = p + 46 + nlen;
    const xe = x + xlen;
    while (x + 4 <= xe) {
      const id = u16(b, x), sz = u16(b, x + 2);
      if (id === 1) {
        let q = x + 4;
        const rd = () => { const v = u32(b, q) + u32(b, q + 4) * 2 ** 32; q += 8; return v; };
        if (usize === 0xffffffff) usize = rd();
        if (csize === 0xffffffff) csize = rd();
        if (local === 0xffffffff) local = rd();
      }
      x += 4 + sz;
    }
    entries.set(name, { name, flags, method, csize, usize, local });
    p = xe + clen;
  }
  let total = 0;
  for (const e of entries.values()) total += e.usize;
  if (total > ZIP_LIMITS.totalBytes) throw new ZipError('grande', 'El documento descomprimido es demasiado grande.');

  function dataOf(e) {
    const l = e.local;
    if (l + 30 > b.length || u32(b, l) !== 0x04034b50) throw new ZipError('danado', 'Una parte del ZIP está dañada.');
    const start = l + 30 + u16(b, l + 26) + u16(b, l + 28);
    if (start + e.csize > b.length) throw new ZipError('danado', 'El ZIP está cortado.');
    return b.subarray(start, start + e.csize);
  }
  const find = (name) => entries.get(name) || entries.get(String(name).replace(/^\/+/, ''))
    || [...entries.values()].find((e) => e.name.toLowerCase() === String(name).replace(/^\/+/, '').toLowerCase());

  async function bytes(name) {
    const e = find(name);
    if (!e) return null;
    if (e.flags & 1) throw new ZipError('cifrado', 'El documento está protegido con contraseña.');
    if (e.usize > ZIP_LIMITS.entryBytes) throw new ZipError('grande', 'Una parte del documento es demasiado grande.');
    const raw = dataOf(e);
    if (e.method === 0) return raw.slice();
    if (e.method !== 8) throw new ZipError('danado', 'El ZIP usa una compresión no compatible.');
    return inflateRaw(raw, e.usize);
  }
  async function text(name) {
    const v = await bytes(name);
    return v == null ? null : new TextDecoder('utf-8').decode(v);
  }
  return {
    names: [...entries.keys()],
    has: (name) => Boolean(find(name)),
    size: (name) => find(name)?.usize ?? 0,
    bytes,
    text,
  };
}

export async function inflateRaw(raw, expected = 0) {
  if (typeof DecompressionStream !== 'function') throw new ZipError('navegador', 'Este visor no puede descomprimir documentos (falta DecompressionStream).');
  const ds = new DecompressionStream('deflate-raw');
  const writer = ds.writable.getWriter();
  writer.write(raw).catch(() => {});
  writer.close().catch(() => {});
  const reader = ds.readable.getReader();
  const out = [];
  let n = 0;
  const cap = Math.max(expected, 1) + 1024 * 1024; // margen; corta bombas que mienten en el tamaño
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      out.push(value);
      n += value.length;
      if (n > cap || n > ZIP_LIMITS.entryBytes) { reader.cancel().catch(() => {}); throw new ZipError('grande', 'Una parte del documento es demasiado grande.'); }
    }
  } catch (e) {
    if (e instanceof ZipError) throw e;
    throw new ZipError('danado', 'Una parte del documento está dañada y no se puede descomprimir.');
  }
  const res = new Uint8Array(n);
  let o = 0;
  for (const c of out) { res.set(c, o); o += c.length; }
  return res;
}

// ------------------------------------------------------------ escritura (sin comprimir)
let CRC = null;
export function crc32(bytes) {
  if (!CRC) {
    CRC = new Uint32Array(256);
    for (let i = 0; i < 256; i++) { let c = i; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; CRC[i] = c >>> 0; }
  }
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** files: [[name, string|Uint8Array]]. Devuelve Uint8Array (método 0, UTF-8). */
export function writeZip(files) {
  const enc = new TextEncoder();
  const parts = [], central = [];
  let off = 0;
  const w16 = (a, o, v) => { a[o] = v & 255; a[o + 1] = (v >>> 8) & 255; };
  const w32 = (a, o, v) => { w16(a, o, v & 0xffff); w16(a, o + 2, (v >>> 16) & 0xffff); };
  for (const [name, content] of files) {
    const nb = enc.encode(name);
    const data = typeof content === 'string' ? enc.encode(content) : content;
    const crc = crc32(data);
    const lh = new Uint8Array(30 + nb.length);
    w32(lh, 0, 0x04034b50); w16(lh, 4, 20); w16(lh, 6, 0x800); w16(lh, 8, 0);
    w32(lh, 14, crc); w32(lh, 18, data.length); w32(lh, 22, data.length); w16(lh, 26, nb.length);
    lh.set(nb, 30);
    const ch = new Uint8Array(46 + nb.length);
    w32(ch, 0, 0x02014b50); w16(ch, 4, 20); w16(ch, 6, 20); w16(ch, 8, 0x800);
    w32(ch, 16, crc); w32(ch, 20, data.length); w32(ch, 24, data.length); w16(ch, 28, nb.length); w32(ch, 42, off);
    ch.set(nb, 46);
    parts.push(lh, data);
    central.push(ch);
    off += lh.length + data.length;
  }
  const cdSize = central.reduce((s, c) => s + c.length, 0);
  const end = new Uint8Array(22);
  w32(end, 0, 0x06054b50); w16(end, 8, files.length); w16(end, 10, files.length); w32(end, 12, cdSize); w32(end, 16, off);
  const all = [...parts, ...central, end];
  const out = new Uint8Array(all.reduce((s, c) => s + c.length, 0));
  let o = 0;
  for (const c of all) { out.set(c, o); o += c.length; }
  return out;
}
