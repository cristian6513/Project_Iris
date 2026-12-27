/**
 * Lector de documentos — analizador XML mínimo y seguro.
 * Sin DTD ni entidades externas (los <!DOCTYPE> se ignoran, nada se expande).
 * Los espacios de nombres se resuelven y se reescriben con un prefijo canónico
 * (w:, a:, p:, x:, r:, text:, table:…), así da igual qué prefijo use el archivo.
 * Nodo: { n: 'w:p', a: { 'w:val': '1' }, c: [nodos o strings] }.
 */
const NS = {
  'http://schemas.openxmlformats.org/wordprocessingml/2006/main': 'w',
  'http://purl.oclc.org/ooxml/wordprocessingml/main': 'w',
  'http://schemas.openxmlformats.org/officeDocument/2006/relationships': 'r',
  'http://purl.oclc.org/ooxml/officeDocument/relationships': 'r',
  'http://schemas.openxmlformats.org/package/2006/relationships': 'pr',
  'http://schemas.openxmlformats.org/drawingml/2006/main': 'a',
  'http://purl.oclc.org/ooxml/drawingml/main': 'a',
  'http://schemas.openxmlformats.org/presentationml/2006/main': 'p',
  'http://purl.oclc.org/ooxml/presentationml/main': 'p',
  'http://schemas.openxmlformats.org/spreadsheetml/2006/main': 'x',
  'http://purl.oclc.org/ooxml/spreadsheetml/main': 'x',
  'http://schemas.openxmlformats.org/drawingml/2006/picture': 'pic',
  'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing': 'wp',
  'http://schemas.microsoft.com/office/word/2010/wordprocessingShape': 'wps',
  'http://schemas.openxmlformats.org/markup-compatibility/2006': 'mc',
  'urn:schemas-microsoft-com:vml': 'v',
  'urn:schemas-microsoft-com:office:office': 'o',
  'urn:oasis:names:tc:opendocument:xmlns:office:1.0': 'office',
  'urn:oasis:names:tc:opendocument:xmlns:text:1.0': 'text',
  'urn:oasis:names:tc:opendocument:xmlns:table:1.0': 'table',
  'urn:oasis:names:tc:opendocument:xmlns:drawing:1.0': 'draw',
  'urn:oasis:names:tc:opendocument:xmlns:style:1.0': 'style',
  'urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0': 'fo',
  'urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0': 'svg',
  'urn:oasis:names:tc:opendocument:xmlns:presentation:1.0': 'presentation',
  'urn:oasis:names:tc:opendocument:xmlns:manifest:1.0': 'manifest',
  'http://www.w3.org/1999/xlink': 'xlink',
  'http://www.w3.org/XML/1998/namespace': 'xml',
};

const ENT = { lt: '<', gt: '>', amp: '&', quot: '"', apos: "'" };
function decodeEnt(s) {
  if (s.indexOf('&') < 0) return s;
  return s.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|[a-zA-Z]+);/g, (m, e) => {
    if (e[0] === '#') {
      const cp = e[1] === 'x' || e[1] === 'X' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      try { return cp > 0 && cp <= 0x10ffff ? String.fromCodePoint(cp) : ''; } catch { return ''; }
    }
    return ENT[e] ?? m;
  });
}

export class XmlError extends Error {}

const ATTR_RE = /([^\s=/>]+)\s*=\s*("([^"]*)"|'([^']*)')/g;

export function parseXml(src) {
  if (typeof src !== 'string') throw new XmlError('XML vacío');
  const root = { n: '#doc', a: {}, c: [] };
  const stack = [root];
  const nsStack = [{ xml: 'http://www.w3.org/XML/1998/namespace' }];
  let i = src.charCodeAt(0) === 0xfeff ? 1 : 0;
  const len = src.length;
  const canon = (qn, ns, isAttr) => {
    const k = qn.indexOf(':');
    if (k < 0) {
      if (isAttr) return qn;
      const uri = ns[''];
      const pre = uri ? NS[uri] : null;
      return pre ? pre + ':' + qn : qn;
    }
    const pre = qn.slice(0, k);
    if (pre === 'xmlns') return qn;
    const uri = ns[pre];
    const cp = uri ? NS[uri] : null;
    return (cp || (uri ? '' : pre)) ? (cp || pre) + ':' + qn.slice(k + 1) : qn.slice(k + 1);
  };
  while (i < len) {
    const lt = src.indexOf('<', i);
    if (lt < 0) { const t = src.slice(i); if (t.trim()) stack[stack.length - 1].c.push(decodeEnt(t)); break; }
    if (lt > i) stack[stack.length - 1].c.push(decodeEnt(src.slice(i, lt)));
    const c1 = src[lt + 1];
    if (c1 === '?') { const e = src.indexOf('?>', lt); i = e < 0 ? len : e + 2; continue; }
    if (c1 === '!') {
      if (src.startsWith('<!--', lt)) { const e = src.indexOf('-->', lt); i = e < 0 ? len : e + 3; continue; }
      if (src.startsWith('<![CDATA[', lt)) {
        const e = src.indexOf(']]>', lt);
        stack[stack.length - 1].c.push(src.slice(lt + 9, e < 0 ? len : e));
        i = e < 0 ? len : e + 3; continue;
      }
      // DOCTYPE: se salta entero (incluido un subconjunto interno) y no se expande nada
      let depth = 0, j = lt + 2;
      for (; j < len; j++) {
        if (src[j] === '[') depth++;
        else if (src[j] === ']') depth--;
        else if (src[j] === '>' && depth <= 0) break;
      }
      i = j + 1; continue;
    }
    if (c1 === '/') {
      const e = src.indexOf('>', lt);
      if (e < 0) throw new XmlError('Etiqueta sin cerrar');
      if (stack.length > 1) { stack.pop(); nsStack.pop(); }
      i = e + 1; continue;
    }
    // etiqueta de apertura: buscar '>' fuera de comillas
    let j = lt + 1, q = 0;
    for (; j < len; j++) {
      const ch = src.charCodeAt(j);
      if (q) { if (ch === q) q = 0; } else if (ch === 34 || ch === 39) q = ch; else if (ch === 62) break;
    }
    if (j >= len) throw new XmlError('Etiqueta sin cerrar');
    let body = src.slice(lt + 1, j);
    const selfClose = body.endsWith('/');
    if (selfClose) body = body.slice(0, -1);
    const sp = body.search(/[\s]/);
    const qn = sp < 0 ? body : body.slice(0, sp);
    const rawAttrs = [];
    if (sp >= 0) {
      ATTR_RE.lastIndex = 0;
      const rest = body.slice(sp);
      let m;
      while ((m = ATTR_RE.exec(rest))) rawAttrs.push([m[1], decodeEnt(m[3] ?? m[4] ?? '')]);
    }
    let ns = nsStack[nsStack.length - 1];
    for (const [k, v] of rawAttrs) {
      if (k === 'xmlns' || k.startsWith('xmlns:')) {
        if (ns === nsStack[nsStack.length - 1]) ns = Object.assign({}, ns);
        ns[k === 'xmlns' ? '' : k.slice(6)] = v;
      }
    }
    const a = {};
    for (const [k, v] of rawAttrs) if (k !== 'xmlns' && !k.startsWith('xmlns:')) a[canon(k, ns, true)] = v;
    const node = { n: canon(qn, ns, false), a, c: [] };
    stack[stack.length - 1].c.push(node);
    if (!selfClose) { stack.push(node); nsStack.push(ns); }
    i = j + 1;
  }
  const top = root.c.find((x) => typeof x === 'object');
  if (!top) throw new XmlError('XML sin elemento raíz');
  return top;
}

// ------------------------------------------------------------ utilidades
export const kids = (node, name) => (node?.c || []).filter((x) => typeof x === 'object' && (!name || x.n === name));
export const kid = (node, name) => (node?.c || []).find((x) => typeof x === 'object' && x.n === name) || null;
export function path(node, ...names) {
  let cur = node;
  for (const n of names) { cur = kid(cur, n); if (!cur) return null; }
  return cur;
}
/** Todos los descendientes con ese nombre (sin entrar en los que coinciden). */
export function findAll(node, name, out = []) {
  for (const x of node?.c || []) {
    if (typeof x !== 'object') continue;
    if (x.n === name) out.push(x); else findAll(x, name, out);
  }
  return out;
}
export function find(node, name) {
  for (const x of node?.c || []) {
    if (typeof x !== 'object') continue;
    if (x.n === name) return x;
    const r = find(x, name);
    if (r) return r;
  }
  return null;
}
/** Texto plano de un nodo (concatenado). */
export function textOf(node) {
  let s = '';
  for (const x of node?.c || []) s += typeof x === 'string' ? x : textOf(x);
  return s;
}
/** Resuelve una ruta relativa de un paquete (OOXML/ODF). */
export function resolvePath(base, target) {
  if (!target) return '';
  if (target.startsWith('/')) return target.slice(1);
  const parts = base.split('/');
  parts.pop();
  for (const seg of target.split('/')) {
    if (seg === '..') parts.pop();
    else if (seg && seg !== '.') parts.push(seg);
  }
  return parts.join('/');
}
