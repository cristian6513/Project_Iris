/**
 * Lector PDF — lógica pura (sin DOM ni PDF.js): tema, texto para Iris,
 * mensajes de askIris, quiz y apuntes, plan de páginas, trazos y nombres.
 * Se prueba en Node (tests/js/model.test.mjs).
 */
import { ASK_DATA_MAX, ASK_TEXT_MAX, askProblem, clip, isPlainObject, sdkJsonBytes } from './sdk.js';

export const APP_ID = 'lector-pdf';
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

// ------------------------------------------------------------ texto del PDF
/** Texto de una página a partir de los items de getTextContent(). */
export function pageText(items) {
  let out = '';
  for (const it of items || []) {
    if (typeof it?.str !== 'string') continue;
    out += it.str;
    if (it.hasEOL) out += '\n';
  }
  return out.replace(/[ \t\u00a0]+/g, ' ').replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n').trim();
}

export const PART_CHARS = 7600;
export const PART_BYTES = 14000;
export const MAX_PARTS = 24;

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

/**
 * Parte el texto (una cadena por página) en trozos para subir_texto.
 * Cada trozo empieza con «[pág. n]» y una página larga ocupa varios trozos.
 * Devuelve { parts: [{desde, hasta, texto}], recortado, chars }.
 */
export function makeParts(pages, opts = {}) {
  const maxChars = opts.maxChars || PART_CHARS;
  const maxBytes = opts.maxBytes || PART_BYTES;
  const maxParts = opts.maxParts || MAX_PARTS;
  const parts = [];
  let cur = null;
  let recortado = false;
  let chars = 0;
  const flush = () => { if (cur && cur.texto) parts.push(cur); cur = null; };
  for (let i = 0; i < pages.length && !recortado; i++) {
    const n = i + 1;
    let rest = String(pages[i] || '').trim();
    if (!rest) continue;
    let head = `[pág. ${n}]\n`;
    while (rest) {
      if (!cur) cur = { desde: n, hasta: n, texto: '' };
      const sep = cur.texto ? '\n\n' : '';
      const room = fitString(sep + head + rest, maxChars - cur.texto.length, maxBytes - sdkJsonBytes(cur.texto) + 2);
      if (room.length < (sep + head + rest).length && room.length <= sep.length + head.length + 200 && cur.texto) { // no cabe un trozo útil: trozo nuevo
        flush();
        if (parts.length >= maxParts) { recortado = true; break; }
        continue;
      }
      let take = room;
      if (take.length < (sep + head + rest).length) {
        // cortar en un espacio si se puede
        const sp = take.lastIndexOf(' ');
        if (sp > take.length - 200 && sp > sep.length + head.length) take = take.slice(0, sp);
      }
      cur.texto += take;
      cur.hasta = n;
      const used = take.length - sep.length - head.length;
      chars += used;
      rest = rest.slice(used).trim();
      head = `[pág. ${n}, sigue]\n`;
      if (rest) {
        flush();
        if (parts.length >= maxParts) { recortado = true; break; }
      }
    }
  }
  if (!recortado) flush();
  if (parts.length > maxParts) { parts.length = maxParts; recortado = true; }
  return { parts, recortado, chars };
}

// --------------------------------------------------------------- askIris
export function newPedido(now = Date.now(), rnd = Math.random) {
  const r = Math.floor(rnd() * 36 ** 4).toString(36).padStart(4, '0');
  return `L${now.toString(36)}${r}`.slice(0, 40);
}

export const MAX_SELECCION = 2000;
export const QUIZ_SIZES = [5, 8, 10];

/**
 * Mensaje para askIris. tipo: resumen | explicacion | quiz.
 * opts: { pedido, doc, nombre, paginas, pagina, seleccion, cantidad, recortado }.
 * Devuelve { text, data, kept } o null si falta algo.
 */
export function buildAsk(tipo, opts = {}) {
  const nombre = clip(String(opts.nombre || 'documento.pdf').replace(/[\u0000-\u001f]/g, ' '), 60);
  const base = { app: APP_ID, pedido: String(opts.pedido || ''), tipo, doc: String(opts.doc || ''), nombre,
    paginas: Number(opts.paginas) || 0 };
  let text;
  let data;
  let kept = 0;
  if (!base.pedido || !base.doc) return null;
  if (tipo === 'resumen') {
    text = `Resume el PDF «${nombre}» que tengo abierto en Lector PDF y guarda el resumen en la app.`;
    data = { ...base, leer: 'leer_texto(doc, parte) hasta siguiente = -1', guardar: 'guardar_respuesta(pedido, tipo="resumen", texto)' };
    if (opts.recortado) data.aviso = 'El texto subido está recortado: el PDF es muy largo.';
  } else if (tipo === 'explicacion') {
    const sel = String(opts.seleccion || '').replace(/\r\n?/g, '\n').trim();
    if (!sel) return null;
    const pag = Number(opts.pagina) || 0;
    text = `Explícame este fragmento de «${nombre}»${pag ? ` (página ${pag})` : ''} y guarda la explicación en la app.`;
    data = { ...base, pagina: pag, guardar: 'guardar_respuesta(pedido, tipo="explicacion", texto)', seleccion: '' };
    const room = ASK_DATA_MAX - sdkJsonBytes(data) - 8;
    data.seleccion = fitString(clip(sel, MAX_SELECCION), MAX_SELECCION, room);
    kept = data.seleccion.length;
  } else if (tipo === 'quiz') {
    const n = QUIZ_SIZES.includes(opts.cantidad) ? opts.cantidad : 5;
    text = `Hazme un quiz de ${n} preguntas sobre el PDF «${nombre}» y guárdalo en la app.`;
    data = { ...base, cantidad: n, formato: '{enunciado, opciones (2-4), correcta (índice desde 0), explicacion}',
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
  const lines = [`Apuntes de «${clip(nombre || 'documento', 80)}» (Lector PDF)`];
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
  const t = String(tema || '').trim() || String(nombre || '').replace(/\.pdf$/i, '').replace(/[_]+/g, ' ');
  return clip(t.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim(), 60) || 'Mis apuntes';
}

// ----------------------------------------------------- plan de páginas
/** «1 página», «5 páginas». */
export const paginas = (n) => (n === 1 ? '1 página' : `${n} páginas`);

/** Plan inicial: una entrada por página del documento src. */
export function planFrom(n, src = 0, startId = 0) {
  return Array.from({ length: n }, (_, i) => ({ id: startId + i + 1, src, page: i, rot: 0 }));
}

export const pageKey = (item) => `${item.src}:${item.page}`;

export function rotatePlan(plan, ids, delta) {
  const set = new Set(ids);
  return plan.map((it) => (set.has(it.id) ? { ...it, rot: (((it.rot + delta) % 360) + 360) % 360 } : it));
}

/** Mueve las páginas ids para que la primera quede en la posición `to` del plan resultante. */
export function movePlan(plan, ids, to) {
  const set = new Set(ids);
  const moving = plan.filter((it) => set.has(it.id));
  const rest = plan.filter((it) => !set.has(it.id));
  const at = Math.max(0, Math.min(rest.length, to));
  return [...rest.slice(0, at), ...moving, ...rest.slice(at)];
}

/** Quita páginas; nunca deja el documento vacío (devuelve null). */
export function removeFromPlan(plan, ids) {
  const set = new Set(ids);
  const out = plan.filter((it) => !set.has(it.id));
  return out.length ? out : null;
}

/** Divide en dos tras la posición `at` (1..n-1). */
export function splitPlan(plan, at) {
  if (!(at >= 1 && at < plan.length)) return null;
  return [plan.slice(0, at), plan.slice(at)];
}

/** «1-3, 5» → índices 0-based válidos (sin repetir, en orden de aparición). */
export function parseRange(text, n) {
  const out = [];
  for (const chunk of String(text || '').split(/[,;\s]+/).filter(Boolean)) {
    const m = /^(\d+)(?:-(\d+))?$/.exec(chunk);
    if (!m) return null;
    let a = Number(m[1]), b = m[2] ? Number(m[2]) : a;
    if (a > b) [a, b] = [b, a];
    if (a < 1 || b > n) return null;
    for (let i = a; i <= b; i++) if (!out.includes(i - 1)) out.push(i - 1);
  }
  return out.length ? out : null;
}

// ----------------------------------------------------------- geometría
export function normRect(x1, y1, x2, y2) {
  return [Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2)];
}

/** Une rectángulos de la misma línea que se tocan (selecciones de texto). */
export function mergeRects(rects, tol = 2) {
  const rs = rects.map((r) => normRect(...r)).filter((r) => r[2] - r[0] > 0.5 && r[3] - r[1] > 0.5)
    .sort((a, b) => (b[3] - a[3]) || (a[0] - b[0]));
  const out = [];
  for (const r of rs) {
    const last = out[out.length - 1];
    if (last && Math.abs(last[1] - r[1]) <= tol && Math.abs(last[3] - r[3]) <= tol && r[0] <= last[2] + tol * 2) {
      last[2] = Math.max(last[2], r[2]);
      last[0] = Math.min(last[0], r[0]);
    } else if (!out.some((o) => o[0] <= r[0] && o[1] <= r[1] && o[2] >= r[2] && o[3] >= r[3])) out.push(r.slice());
  }
  return out;
}

/** Ramer–Douglas–Peucker sobre [x,y,x,y,…]. */
export function simplify(flat, tol) {
  const n = flat.length / 2;
  if (n <= 2) return flat.slice();
  const keep = new Uint8Array(n);
  keep[0] = keep[n - 1] = 1;
  const stack = [[0, n - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    const ax = flat[2 * a], ay = flat[2 * a + 1], bx = flat[2 * b], by = flat[2 * b + 1];
    const dx = bx - ax, dy = by - ay;
    const len = Math.hypot(dx, dy) || 1;
    let best = -1, bi = -1;
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs(dy * flat[2 * i] - dx * flat[2 * i + 1] + bx * ay - by * ax) / len;
      if (d > best) { best = d; bi = i; }
    }
    if (best > tol) { keep[bi] = 1; stack.push([a, bi], [bi, b]); }
  }
  const out = [];
  for (let i = 0; i < n; i++) if (keep[i]) out.push(flat[2 * i], flat[2 * i + 1]);
  return out;
}

export const FIRMA_MAX_BYTES = 8500;

/**
 * Firma dibujada: trazos en píxeles del lienzo (w × h) → trazos 0..1000 que
 * caben en el backend (≤ 128 números por trazo, ≤ 60 trazos, ≤ 8500 bytes).
 */
export function firmaFromStrokes(strokes, w, h) {
  const scale = 1000 / Math.max(w, h, 1);
  let tol = 1.5;
  for (let round = 0; round < 12; round++) {
    const trazos = [];
    for (const s of strokes.slice(0, 60)) {
      const pts = simplify(s.map((v) => Math.round(Math.max(0, Math.min(1000, v * scale)))), tol);
      let p = pts.slice(0, 128);
      if (p.length >= 4) trazos.push(p);
      else if (pts.length === 2) trazos.push([pts[0], pts[1], pts[0] + 1, pts[1]]);
    }
    if (!trazos.length) return null;
    const firma = { tipo: 'dibujo', trazos, ancho: Math.max(1, Math.round(w * scale)), alto: Math.max(1, Math.round(h * scale)) };
    if (sdkJsonBytes(firma) <= FIRMA_MAX_BYTES) return firma;
    tol *= 1.6;
  }
  return null;
}

// --------------------------------------------------------- texto PDF
const CP1252 = '€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ';
/** Deja solo lo que Helvetica/Times (WinAnsi) pueden dibujar; lo demás → «?». */
export function winAnsiSafe(text) {
  let out = '';
  for (const ch of String(text).replace(/\t/g, '    ')) {
    const c = ch.codePointAt(0);
    if (ch === '\n' || (c >= 0x20 && c <= 0x7e) || (c >= 0xa0 && c <= 0xff) || CP1252.includes(ch)) out += ch;
    else if (c === 0x2010 || c === 0x2011) out += '-';
    else if (c >= 0x0300 && c <= 0x036f) continue;
    else out += '?';
  }
  return out;
}

// ------------------------------------------------------------ nombres
export function baseName(name) {
  const s = String(name || '').replace(/\\/g, '/').split('/').pop().trim() || 'documento.pdf';
  return s;
}

export function copyName(name, suffix = 'copia') {
  const b = baseName(name).replace(/\.pdf$/i, '');
  const clean = b.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_').slice(0, 100) || 'documento';
  return `${clean} (${suffix}).pdf`;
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

/** Busca en el texto de cada página (sin tildes ni mayúsculas). */
export function findMatches(pages, query, max = 200) {
  const q = fold(String(query || '').trim());
  const out = [];
  if (q.length < 2) return out;
  pages.forEach((txt, p) => {
    if (out.length >= max || !txt) return;
    const raw = String(txt).replace(/\s+/g, ' ');
    // fold() conserva la longitud con NFD+quitar marcas si el texto ya viene en NFC
    const f = fold(raw);
    let i = f.indexOf(q);
    while (i >= 0 && out.length < max) {
      const a = Math.max(0, i - 40), b = Math.min(raw.length, i + q.length + 40);
      out.push({ page: p, index: i, before: (a > 0 ? '…' : '') + raw.slice(a, i), match: raw.slice(i, i + q.length),
        after: raw.slice(i + q.length, b) + (b < raw.length ? '…' : '') });
      i = f.indexOf(q, i + q.length);
    }
  });
  return out;
}

// -------------------------------------------------------------- zoom
export const ZOOMS = [0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
export function stepZoom(z, dir) {
  if (dir > 0) return ZOOMS.find((v) => v > z + 0.001) ?? ZOOMS[ZOOMS.length - 1];
  return [...ZOOMS].reverse().find((v) => v < z - 0.001) ?? ZOOMS[0];
}

// ------------------------------------------------- widget y setBrief
export function widgetSummary(state) {
  const r = state?.recientes?.[0];
  const ready = (state?.pedidos || []).filter((p) => p.estado === 'listo').length;
  if (!r) return { empty: true, title: 'Sin PDF recientes', detail: 'Abre un PDF en Lector PDF', sig: 'empty' };
  const title = clip(r.nombre, 40);
  const detail = r.paginas ? `Página ${r.pagina} de ${r.paginas}` : `Página ${r.pagina}`;
  const extra = ready ? `${ready} respuesta${ready === 1 ? '' : 's'} de Iris` : '';
  return { empty: false, doc: r.doc, title, detail, extra, sig: JSON.stringify([r.doc, r.pagina, r.paginas, title, ready]) };
}

export function briefText(doc) {
  if (!doc) return 'Lector PDF: ningún PDF abierto.';
  return clip(`Lector PDF: «${doc.nombre}», página ${doc.pagina} de ${doc.paginas}${doc.texto ? '; texto listo para Iris (leer_texto)' : ''}.`, 280);
}

export { clip, isPlainObject };
