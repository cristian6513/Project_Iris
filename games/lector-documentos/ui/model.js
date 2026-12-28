/**
 * Lector de documentos — lógica pura (sin DOM): tema, texto para Iris,
 * mensajes de askIris, quiz y apuntes, búsqueda, widget y nombres.
 * Se prueba en Node (tests/js/model.test.mjs).
 */
import { ASK_DATA_MAX, ASK_TEXT_MAX, askProblem, clip, isPlainObject, sdkJsonBytes } from './sdk.js';

export const APP_ID = 'lector-documentos';
export const APRENDE_ID = 'aprende-con-iris';

// ------------------------------------------------------------------ tema
/** Color CSS → [r,g,b,a] 0..1 (hex, rgb[a], hsl[a], color(srgb…)); null si no se entiende. */
export function parseCssColorA(str) {
  if (typeof str !== 'string') return null;
  str = str.trim().toLowerCase();
  if (!str) return null;
  const hex = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(str);
  if (hex) {
    let h = hex[1];
    if (h.length <= 4) h = [...h].map((c) => c + c).join('');
    const n = (i) => parseInt(h.slice(i, i + 2), 16) / 255;
    return [n(0), n(2), n(4), h.length === 8 ? n(6) : 1];
  }
  const fn = /^(rgba?|hsla?|color)\(\s*([^)]*)\)$/.exec(str);
  if (!fn) return null;
  let body = fn[2];
  let space = '';
  if (fn[1] === 'color') {
    const m = /^(srgb|srgb-linear|display-p3)\s+(.*)$/.exec(body);
    if (!m) return null;
    space = m[1]; body = m[2];
  }
  const parts = body.split(/\s*[,/]\s*|\s+/).filter(Boolean);
  if (parts.length < 3) return null;
  const num = (t, scale) => {
    const v = parseFloat(t);
    if (!Number.isFinite(v)) return NaN;
    return t.endsWith('%') ? v / 100 : v / scale;
  };
  const alpha = parts.length > 3 ? num(parts[3], 1) : 1;
  let rgb;
  if (fn[1].startsWith('rgb')) rgb = parts.slice(0, 3).map((t) => num(t, 255));
  else if (fn[1].startsWith('hsl')) {
    const hdeg = parseFloat(parts[0]);
    const sat = num(parts[1], 100), li = num(parts[2], 100);
    if (![hdeg, sat, li].every(Number.isFinite)) return null;
    const k = (n) => (n + hdeg / 30) % 12;
    const a = sat * Math.min(li, 1 - li);
    rgb = [0, 8, 4].map((n) => li - a * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1)));
  } else {
    rgb = parts.slice(0, 3).map((t) => num(t, 1));
    if (space === 'srgb-linear') rgb = rgb.map((v) => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055));
  }
  if (![...rgb, alpha].every(Number.isFinite)) return null;
  const cl = (v) => Math.min(1, Math.max(0, v));
  return [cl(rgb[0]), cl(rgb[1]), cl(rgb[2]), cl(alpha)];
}

export function luminance(c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; }

const DARK_BASE = [0.08, 0.10, 0.14];
const LIGHT_BASE = [0.94, 0.95, 0.97];

/** Tema a partir de los tokens del host: manda el color del texto (claro → tema oscuro). */
export function themeFromTokens(panelStr, textStr) {
  const panel = parseCssColorA(panelStr);
  const text = parseCssColorA(textStr);
  let dark;
  if (text && text[3] >= 0.5) dark = luminance(text) > 0.5;
  else if (panel && panel[3] >= 0.5) dark = luminance(panel) < 0.45;
  else dark = true;
  const base = dark ? DARK_BASE : LIGHT_BASE;
  const vis = panel ? base.map((v, i) => v * (1 - panel[3]) + panel[i] * panel[3]) : base.slice();
  return { dark, panel: vis, text: text ? text.slice(0, 3) : (dark ? [0.92, 0.94, 0.96] : [0.12, 0.14, 0.18]) };
}

// --------------------------------------------------------- formatos
export const FORMAT_LABEL = Object.freeze({
  docx: 'Word', xlsx: 'Excel', pptx: 'PowerPoint', odt: 'Texto OpenDocument', ods: 'Hoja OpenDocument',
  odp: 'Presentación OpenDocument', rtf: 'RTF', txt: 'Texto', csv: 'CSV', md: 'Markdown',
});
export const formatLabel = (f) => FORMAT_LABEL[f] || 'Documento';

/** Cuántas «secciones» tiene: párrafos/bloques, hojas o diapositivas. */
export function sectionCount(doc) {
  if (!doc) return 0;
  if (doc.tipo === 'hoja') return doc.hojas.length;
  if (doc.tipo === 'diapos') return doc.diapos.length;
  return doc.blocks.length;
}

// ------------------------------------------------------- texto plano
const oneLine = (s) => String(s).replace(/[\t\r\n\u000b\u000c]+/g, ' ').replace(/ {2,}/g, ' ').trim();

export function runsPlain(runs) {
  let out = '';
  for (const r of runs || []) out += r.x;
  return out;
}

/** Texto de un bloque (párrafo, tabla, imagen, código…) tal como lo leería una persona. */
export function blockText(b) {
  if (!b) return '';
  switch (b.t) {
    case 'p': {
      const t = runsPlain(b.runs);
      const ind = b.list ? '  '.repeat(b.list.depth || 0) + (b.list.marker ? b.list.marker + ' ' : '') : '';
      const head = b.lvl ? '#'.repeat(Math.min(6, b.lvl)) + ' ' : '';
      return t.trim() ? head + ind + (b.quote ? '> ' : '') + t : '';
    }
    case 'table':
      return b.rows.map((row) => row.map((c) => oneLine(c.blocks.map(blockText).filter(Boolean).join(' '))).join(' | ')).join('\n');
    case 'img': return b.alt ? `[imagen: ${oneLine(b.alt)}]` : '[imagen]';
    case 'code': return b.text;
    case 'hr': return '———';
    default: return '';
  }
}

/** Texto visible de un bloque sin marcas (para buscar). */
export function blockSearchText(b) {
  if (!b) return '';
  if (b.t === 'p') return runsPlain(b.runs);
  if (b.t === 'table') return b.rows.map((row) => row.map((c) => c.blocks.map(blockSearchText).join(' ')).join(' ')).join(' ');
  if (b.t === 'code') return b.text;
  if (b.t === 'img') return b.alt || '';
  return '';
}

export function slideText(s) {
  const lines = [];
  const items = s.items.slice().sort((a, b) => (b.title ? 1 : 0) - (a.title ? 1 : 0) || a.y - b.y || a.x - b.x);
  for (const it of items) {
    if (it.img) { if (it.img.alt) lines.push(`[imagen: ${oneLine(it.img.alt)}]`); continue; }
    const t = (it.blocks || []).map(blockText).filter(Boolean).join('\n').replace(/^#+ /gm, '');
    if (t.trim()) lines.push(it.title ? `Título: ${t}` : t);
  }
  if (s.notas && s.notas.trim()) lines.push(`Notas del orador: ${s.notas.trim()}`);
  return lines.join('\n');
}

export function slideSearchText(s) {
  return s.items.map((it) => (it.img ? it.img.alt || '' : (it.blocks || []).map(blockSearchText).join(' '))).join(' ')
    + (s.notas ? ' ' + s.notas : '');
}

export function cellText(c) { return c && c.v != null ? String(c.v) : ''; }

/** Una fila de hoja como «n<TAB>a<TAB>b…» (sin columnas vacías al final). */
export function rowLine(row, r) {
  const cells = [];
  for (let c = 0; c < (row ? row.length : 0); c++) cells[c] = oneLine(cellText(row[c]));
  while (cells.length && !cells[cells.length - 1]) cells.pop();
  return cells.length ? `${r + 1}\t${cells.join('\t')}` : '';
}

export function colName(c) {
  let s = '';
  c += 1;
  while (c > 0) { const m = (c - 1) % 26; s = String.fromCharCode(65 + m) + s; c = Math.floor((c - 1) / 26); }
  return s;
}

// --------------------------------------------------- texto para Iris
export const PART_CHARS = 7600;
export const PART_BYTES = 14000;
export const MAX_PARTS = 24;
const SHEET_BLOCK_CHARS = 6000;

/** Corta s para que quepa en maxChars y maxBytes (JSON ensure_ascii), sin partir emojis. */
export function fitString(s, maxChars, maxBytes) {
  s = String(s);
  if (s.length <= maxChars && sdkJsonBytes(s) <= maxBytes) return s;
  let lo = 0, hi = Math.min(s.length, maxChars);
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (sdkJsonBytes(s.slice(0, mid)) <= maxBytes) lo = mid; else hi = mid - 1;
  }
  let cut = lo;
  if (cut > 0 && cut < s.length && /[\ud800-\udbff]/.test(s[cut - 1])) cut -= 1;
  return s.slice(0, cut);
}

/** Bloques de filas de una hoja: [{label, text}], cada uno con la fila de columnas delante. */
export function sheetSections(sheet) {
  const out = [];
  const name = clip(oneLine(sheet.nombre || 'Hoja'), 40);
  const head = 'fila\t' + Array.from({ length: Math.min(sheet.ncols || 0, 256) }, (_, i) => colName(i)).join('\t');
  let lines = [], first = -1, last = -1, size = 0;
  const flush = () => {
    if (!lines.length) return;
    out.push({ label: `Hoja «${name}», filas ${first + 1}–${last + 1}`, text: head + '\n' + lines.join('\n') });
    lines = []; size = 0; first = -1;
  };
  for (let r = 0; r < sheet.filas.length; r++) {
    let line = rowLine(sheet.filas[r], r);
    if (!line) continue;
    if (line.length > SHEET_BLOCK_CHARS) line = clip(line, SHEET_BLOCK_CHARS);
    if (size + line.length + 1 > SHEET_BLOCK_CHARS) flush();
    if (first < 0) first = r;
    last = r;
    lines.push(line);
    size += line.length + 1;
  }
  flush();
  if (!out.length) out.push({ label: `Hoja «${name}»`, text: '(hoja vacía)' });
  return out;
}

/**
 * Secciones de texto del documento para subir a Iris: [{label, text}].
 * Hojas: la activa primero y luego las demás visibles. Diapositivas: una por diapositiva.
 * Texto: se corta por títulos.
 */
export function docSections(doc, activeSheet = 0) {
  if (!doc) return [];
  if (doc.tipo === 'hoja') {
    const order = doc.hojas.map((_, i) => i).filter((i) => i !== activeSheet && !doc.hojas[i].oculta);
    if (doc.hojas[activeSheet]) order.unshift(activeSheet);
    return order.flatMap((i) => sheetSections(doc.hojas[i]));
  }
  if (doc.tipo === 'diapos') {
    return doc.diapos.map((s, i) => {
      const t = slideText(s);
      return { label: `Diapositiva ${i + 1}${s.titulo ? ': ' + clip(oneLine(s.titulo), 50) : ''}${s.oculta ? ' (oculta)' : ''}`, text: t || '(sin texto)' };
    });
  }
  const out = [];
  let cur = null;
  for (const b of doc.blocks) {
    const t = blockText(b);
    if (b.t === 'p' && b.lvl && b.lvl <= 2 && t) {
      cur = { label: clip(oneLine(runsPlain(b.runs)), 70) || 'Sección', text: '' };
      out.push(cur);
    }
    if (!t) continue;
    if (!cur) { cur = { label: 'Inicio', text: '' }; out.push(cur); }
    cur.text += (cur.text ? '\n' : '') + t;
  }
  return out.filter((s) => s.text.trim());
}

/**
 * Empaqueta secciones en partes para subir_texto: { parts: [{etiqueta, texto}], recortado, chars }.
 * Cada sección empieza con «[etiqueta]»; una sección larga ocupa varias partes («[etiqueta, sigue]»).
 */
export function makeParts(sections, opts = {}) {
  const maxChars = opts.maxChars || PART_CHARS;
  const maxBytes = opts.maxBytes || PART_BYTES;
  const maxParts = opts.maxParts || MAX_PARTS;
  const parts = [];
  let cur = null;
  let recortado = false;
  let chars = 0;
  const flush = () => { if (cur && cur.texto) parts.push(cur); cur = null; };
  for (const sec of sections) {
    if (recortado) break;
    let rest = String(sec.text || '').trim();
    if (!rest) continue;
    const label = clip(oneLine(sec.label || ''), 70);
    let head = `[${label}]\n`;
    while (rest) {
      if (!cur) { if (parts.length >= maxParts) { recortado = true; break; } cur = { etiqueta: label, texto: '', labels: [label] }; }
      const sep = cur.texto ? '\n\n' : '';
      const want = sep + head + rest;
      const room = fitString(want, maxChars - cur.texto.length, maxBytes - sdkJsonBytes(cur.texto) + 2);
      if (room.length < want.length && room.length <= sep.length + head.length + 200 && cur.texto) { flush(); continue; }
      let take = room;
      if (take.length < want.length) {
        const nl = take.lastIndexOf('\n');
        const sp = take.lastIndexOf(' ');
        const cutAt = nl > take.length - 1500 && nl > sep.length + head.length ? nl : sp > take.length - 200 && sp > sep.length + head.length ? sp : -1;
        if (cutAt > 0) take = take.slice(0, cutAt);
      }
      if (cur.texto && !cur.labels.includes(label)) cur.labels.push(label);
      cur.texto += take;
      const used = take.length - sep.length - head.length;
      chars += used;
      rest = rest.slice(used).replace(/^\s+/, '');
      head = `[${label}, sigue]\n`;
      if (rest) flush();
    }
  }
  if (!recortado) flush();
  for (const p of parts) {
    const ls = p.labels;
    p.etiqueta = clip(ls.length > 1 ? `${ls[0]} … ${ls[ls.length - 1]}` : ls[0] || '', 80);
    delete p.labels;
  }
  return { parts, recortado, chars };
}

/** Descripción corta para subir_texto (≤ 300). */
export function docDetail(doc, activeSheet = 0) {
  if (!doc) return '';
  const f = formatLabel(doc.formato);
  let d;
  if (doc.tipo === 'hoja') {
    const act = doc.hojas[activeSheet];
    d = `${f} · ${doc.hojas.length} hoja${doc.hojas.length === 1 ? '' : 's'}${act ? `; activa «${clip(oneLine(act.nombre), 40)}» (${act.nrows} filas × ${act.ncols} columnas). Filas como «número<TAB>celdas»` : ''}`;
  } else if (doc.tipo === 'diapos') d = `${f} · ${doc.diapos.length} diapositiva${doc.diapos.length === 1 ? '' : 's'}`;
  else d = `${f}${doc.titulo ? ` · «${clip(oneLine(doc.titulo), 60)}»` : ''}`;
  return clip(d, 300);
}

// --------------------------------------------------------------- askIris
export function newPedido(now = Date.now(), rnd = Math.random) {
  const r = Math.floor(rnd() * 36 ** 4).toString(36).padStart(4, '0');
  return `D${now.toString(36)}${r}`.slice(0, 40);
}

export const MAX_SELECCION = 2000;
export const QUIZ_SIZES = [5, 8, 10];
const KIND = { texto: 'el documento', hoja: 'la hoja de cálculo', diapos: 'la presentación' };

/**
 * Mensaje para askIris. tipo: resumen | explicacion | quiz.
 * opts: { pedido, doc, nombre, formato, tipoDoc, donde, seleccion, cantidad, recortado }.
 * Devuelve { text, data, kept } o null si falta algo.
 */
export function buildAsk(tipo, opts = {}) {
  const nombre = clip(String(opts.nombre || 'documento').replace(/[\u0000-\u001f]/g, ' '), 60);
  const que = KIND[opts.tipoDoc] || 'el documento';
  const base = { app: APP_ID, pedido: String(opts.pedido || ''), tipo, doc: String(opts.doc || ''), nombre,
    formato: String(opts.formato || '') };
  let text;
  let data;
  let kept = 0;
  if (!base.pedido || !base.doc) return null;
  if (tipo === 'resumen') {
    text = `Resume ${que} «${nombre}» que tengo abierto en Lector de documentos y guarda el resumen en la app.`;
    data = { ...base, leer: 'leer_texto(doc, parte) hasta siguiente = -1', guardar: 'guardar_respuesta(pedido, tipo="resumen", texto)' };
    if (opts.tipoDoc === 'hoja') data.nota = 'Es una hoja de cálculo: resume qué datos hay, totales y tendencias.';
    if (opts.recortado) data.aviso = 'El texto subido está recortado: el documento es muy largo.';
  } else if (tipo === 'explicacion') {
    const sel = String(opts.seleccion || '').replace(/\r\n?/g, '\n').trim();
    if (!sel) return null;
    const donde = clip(oneLine(opts.donde || ''), 60);
    text = `Explícame este fragmento de «${nombre}»${donde ? ` (${donde})` : ''} y guarda la explicación en la app.`;
    data = { ...base, donde, guardar: 'guardar_respuesta(pedido, tipo="explicacion", texto)', seleccion: '' };
    const room = ASK_DATA_MAX - sdkJsonBytes(data) - 8;
    data.seleccion = fitString(clip(sel, MAX_SELECCION), MAX_SELECCION, room);
    kept = data.seleccion.length;
  } else if (tipo === 'quiz') {
    const n = QUIZ_SIZES.includes(opts.cantidad) ? opts.cantidad : 5;
    text = `Hazme un quiz de ${n} preguntas sobre ${que} «${nombre}» y guárdalo en la app.`;
    data = { ...base, cantidad: n, formato_pregunta: '{enunciado, opciones (2-4), correcta (índice desde 0), explicacion}',
      leer: 'leer_texto(doc, parte) hasta siguiente = -1', guardar: 'guardar_quiz(pedido, tema, preguntas)' };
  } else return null;
  if (text.length > ASK_TEXT_MAX) text = clip(text, ASK_TEXT_MAX);
  if (askProblem({ text, data })) return null;
  return { text, data, kept };
}
/**
 * Qué decir tras context.askIris(). IRIS devuelve { sent, reason } y, cuando
 * rechaza, puede traer su propio texto: se muestra tal cual en lugar del código.
 * (Copiado de Aprende con Iris 0.1.0.)
 */
export const ASK_SENT_TEXT = 'Enviado a Iris. Su respuesta aparecerá aquí.';
export const ASK_OFFLINE_TEXT = 'Iris no está conectada ahora; revisa el chat.';
const ASK_REASON_TEXT = Object.freeze({
  refused: 'Iris no aceptó el mensaje; mira el chat para saber por qué.',
  gesture: 'Hace falta pulsar el botón otra vez para enviarlo.',
  disabled: 'Los mensajes de esta app a Iris están desactivados en Administrar aplicaciones.',
  busy: 'Iris está ocupada con otra cosa; inténtalo en un momento.',
});

function irisText(v) {
  if (typeof v !== 'string') return '';
  const t = v.replace(/\s+/g, ' ').trim();
  return t.length > 160 ? `${t.slice(0, 159)}…` : t;
}

export function askOutcome(result) {
  if (result && result.sent === true) return { kind: 'sent', text: ASK_SENT_TEXT };
  const reason = typeof result?.reason === 'string' ? result.reason : '';
  if (reason === 'cancelled') return { kind: 'cancelled', text: 'Envío cancelado.' };
  if (reason === 'offline') return { kind: 'offline', text: ASK_OFFLINE_TEXT };
  const detail = irisText(result?.message) || irisText(result?.detail) || irisText(result?.error) || irisText(result?.reason_text);
  if (detail) return { kind: 'error', text: `Iris no lo aceptó: ${detail}` };
  if (ASK_REASON_TEXT[reason]) return { kind: 'error', text: ASK_REASON_TEXT[reason] };
  return { kind: 'error', text: reason ? `No se pudo enviar (${irisText(reason)}).` : 'No se pudo enviar.' };
}

export function askErrorOutcome(error) {
  const text = irisText(error?.message) || irisText(typeof error === 'string' ? error : '');
  return { kind: 'error', text: text ? `No se pudo enviar: ${text}` : 'No se pudo enviar.' };
}

// ------------------------------------------------------- quiz y apuntes
export function quizScore(preguntas, respuestas) {
  let ok = 0, done = 0;
  (preguntas || []).forEach((q, i) => {
    const r = respuestas?.[i];
    if (r == null) return;
    done += 1;
    if (r === q.correcta) ok += 1;
  });
  return { ok, done, total: (preguntas || []).length };
}

export const NOTES_MAX = 3800;

/**
 * Bloque de apuntes para pegar en Aprende con Iris («Desde mis apuntes»):
 * el resumen (si hay) y las ideas del quiz como frases. Máx. 3800 caracteres
 * (Aprende envía como mucho 4 KB de apuntes a Iris).
 */
export function notesBlock({ nombre = '', resumen = '', preguntas = [] } = {}) {
  const lines = [`Apuntes de «${clip(nombre || 'documento', 80)}» (Lector de documentos)`];
  if (resumen) lines.push('', 'Resumen:', String(resumen).trim());
  if (preguntas.length) {
    lines.push('', 'Ideas clave:');
    for (const q of preguntas) {
      const ans = q.opciones?.[q.correcta];
      if (!ans) continue;
      lines.push(`- ${q.enunciado} → ${ans}.${q.explicacion ? ` ${q.explicacion}` : ''}`);
    }
  }
  let out = lines.join('\n');
  if (out.length > NOTES_MAX) out = clip(out, NOTES_MAX);
  return out;
}

/** Tema para Aprende (sin extensión, guiones bajos ni saltos), máx. 60. */
export function topicFromName(nombre, tema) {
  const t = String(tema || '').trim() || String(nombre || '').replace(/\.[a-z0-9]{1,8}$/i, '').replace(/[_]+/g, ' ');
  return clip(t.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim(), 60) || 'Mis apuntes';
}

// ------------------------------------------------------------ nombres
export function baseName(name) {
  return String(name || '').replace(/\\/g, '/').split('/').pop().trim() || 'documento';
}

export function formatBytes(n) {
  if (!(n > 0)) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1).replace('.', ',')} MB`;
}

export function timeAgo(ms, now = Date.now()) {
  const s = Math.max(0, Math.round((now - ms) / 1000));
  if (!ms) return '';
  if (s < 60) return 'ahora';
  if (s < 3600) return `hace ${Math.floor(s / 60)} min`;
  if (s < 86400) return `hace ${Math.floor(s / 3600)} h`;
  const d = Math.floor(s / 86400);
  return d === 1 ? 'ayer' : `hace ${d} días`;
}

// ------------------------------------------------------------- búsqueda
export function fold(s) {
  return String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

/**
 * Unidades buscables: texto → bloques; hoja → filas (de todas las hojas); diapos → diapositivas.
 * Devuelve [{sheet, unit, text}].
 */
export function searchUnits(doc) {
  if (!doc) return [];
  if (doc.tipo === 'hoja') {
    const out = [];
    doc.hojas.forEach((h, s) => h.filas.forEach((row, r) => {
      if (!row) return;
      const t = row.map(cellText).filter(Boolean).join('  ');
      if (t) out.push({ sheet: s, unit: r, text: t });
    }));
    return out;
  }
  if (doc.tipo === 'diapos') return doc.diapos.map((s, i) => ({ sheet: -1, unit: i, text: slideSearchText(s) }));
  return doc.blocks.map((b, i) => ({ sheet: -1, unit: i, text: blockSearchText(b) }));
}

/** Coincidencias sin tildes ni mayúsculas: [{sheet, unit, before, match, after}]. */
export function findMatches(units, query, max = 300) {
  const q = fold(String(query || '').trim());
  const out = [];
  if (q.length < 2) return out;
  for (const u of units) {
    if (out.length >= max) break;
    if (!u.text) continue;
    const raw = String(u.text).replace(/\s+/g, ' ');
    const f = fold(raw);
    if (f.length !== raw.length) { // texto con caracteres que cambian de largo al plegar: sin contexto exacto
      let i = f.indexOf(q);
      while (i >= 0 && out.length < max) { out.push({ sheet: u.sheet, unit: u.unit, before: '', match: clip(raw, 80), after: '' }); i = f.indexOf(q, i + q.length); }
      continue;
    }
    let i = f.indexOf(q);
    while (i >= 0 && out.length < max) {
      const a = Math.max(0, i - 40), b = Math.min(raw.length, i + q.length + 40);
      out.push({ sheet: u.sheet, unit: u.unit, before: (a > 0 ? '…' : '') + raw.slice(a, i), match: raw.slice(i, i + q.length),
        after: raw.slice(i + q.length, b) + (b < raw.length ? '…' : '') });
      i = f.indexOf(q, i + q.length);
    }
  }
  return out;
}

/** Rangos [inicio, fin) de q dentro de un texto (sin tildes ni mayúsculas) para resaltar. */
export function matchRanges(text, query) {
  const q = fold(String(query || '').trim());
  const out = [];
  if (q.length < 2) return out;
  const f = fold(text);
  if (f.length !== text.length) return out;
  let i = f.indexOf(q);
  while (i >= 0) { out.push([i, i + q.length]); i = f.indexOf(q, i + q.length); }
  return out;
}

// -------------------------------------------------------------- zoom
export const ZOOMS = [0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3];
export function stepZoom(z, dir) {
  if (dir > 0) return ZOOMS.find((v) => v > z + 0.001) ?? ZOOMS[ZOOMS.length - 1];
  return [...ZOOMS].reverse().find((v) => v < z - 0.001) ?? ZOOMS[0];
}

// ------------------------------------------------- posición y widget
/** Texto de «por dónde vas» de una entrada de recientes. */
export function whereText(r) {
  if (!r) return '';
  if (r.tipo === 'diapos') return r.secciones ? `Diapositiva ${Math.min(r.posicion + 1, r.secciones)} de ${r.secciones}` : `Diapositiva ${r.posicion + 1}`;
  if (r.tipo === 'hoja') return r.hoja ? `Hoja «${clip(r.hoja, 30)}»` : `${r.secciones} hoja${r.secciones === 1 ? '' : 's'}`;
  const pct = Math.round((r.posicion || 0) / 10);
  return pct > 0 ? `Vas por el ${Math.min(100, pct)} %` : 'Al principio';
}

export function widgetSummary(state) {
  const r = state?.recientes?.[0];
  const ready = (state?.pedidos || []).filter((p) => p.estado === 'listo').length;
  if (!r) return { empty: true, title: 'Sin documentos recientes', detail: 'Abre un documento en Lector de documentos', sig: 'empty' };
  const title = clip(r.nombre, 40);
  const detail = whereText(r);
  const extra = ready ? `${ready} respuesta${ready === 1 ? '' : 's'} de Iris` : '';
  return { empty: false, doc: r.doc, title, detail, extra, formato: r.formato, sig: JSON.stringify([r.doc, detail, title, ready]) };
}

export function briefText(cur) {
  if (!cur) return 'Lector de documentos: ningún documento abierto.';
  return clip(`Lector de documentos: «${cur.nombre}» (${formatLabel(cur.formato)}), ${whereText(cur)}${cur.texto ? '; texto listo para Iris (leer_texto)' : ''}. Solo lectura.`, 280);
}

export { clip, isPlainObject };
