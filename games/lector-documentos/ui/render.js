/**
 * Lector de documentos — dibuja el modelo neutro (formats/common.js) con
 * createElement/textContent: nunca innerHTML, nunca scripts ni recursos externos.
 * Las imágenes del propio archivo se muestran con URL blob: (se revocan al cerrar).
 * Los enlaces se muestran como texto (con la dirección en el título), sin abrirse.
 */
import { colName, cellText, fold } from './model.js';

export function h(tag, props = {}, kids = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k === 'dataset') Object.assign(n.dataset, v);
    else if (k === 'style' && typeof v === 'object') { for (const [p, val] of Object.entries(v)) if (val != null) n.style.setProperty(p, String(val)); }
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else if (k === 'hidden' || k === 'disabled' || k === 'checked' || k === 'open') n[k] = Boolean(v);
    else if (k === 'value') n.value = v;
    else n.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of [].concat(kids)) if (c != null && c !== false) n.append(c);
  return n;
}

/** Gestor de URL blob para las imágenes del documento. */
export function createMediaUrls(media) {
  const urls = new Map();
  return {
    url(ref) {
      if (!ref || !media || !media.has(ref)) return '';
      if (!urls.has(ref)) {
        const m = media.get(ref);
        try { urls.set(ref, URL.createObjectURL(new Blob([m.bytes], { type: m.mime }))); } catch { urls.set(ref, ''); }
      }
      return urls.get(ref);
    },
    get count() { return urls.size; },
    revoke() { for (const u of urls.values()) if (u) { try { URL.revokeObjectURL(u); } catch { /* nada */ } } urls.clear(); },
  };
}

const ALIGN = { left: 'left', center: 'center', right: 'right', justify: 'justify', start: 'start', end: 'end' };

export function renderRuns(runs) {
  const out = [];
  for (const r of runs || []) {
    if (!r || !r.x) continue;
    let node = r.code ? h('code', { class: 'ld-code-i', text: r.x }) : document.createTextNode(r.x);
    if (r.sup) node = h('sup', {}, [node]);
    else if (r.sub) node = h('sub', {}, [node]);
    const cls = [r.b && 'ld-b', r.i && 'ld-i', r.u && 'ld-u', r.s && 'ld-s', r.href && 'ld-href'].filter(Boolean).join(' ');
    if (cls) node = h('span', { class: cls, title: r.href ? `Enlace (no se abre desde aquí): ${String(r.href).slice(0, 300)}` : null }, [node]);
    out.push(node);
  }
  return out;
}

function imgNode(b, urls, slide = false) {
  if (b.blocked) return h('div', { class: 'ld-imgph', role: 'img', 'aria-label': 'Imagen externa bloqueada' }, [h('span', { text: 'Imagen externa bloqueada' })]);
  if (b.unsupported) return h('div', { class: 'ld-imgph', role: 'img', 'aria-label': `Imagen ${b.unsupported} no compatible` }, [h('span', { text: `Imagen (${b.unsupported}) que no se puede mostrar` })]);
  const src = urls ? urls.url(b.ref) : '';
  if (!src) return h('div', { class: 'ld-imgph', role: 'img', 'aria-label': 'Imagen no disponible' }, [h('span', { text: b.alt ? `Imagen: ${b.alt}` : 'Imagen no disponible' })]);
  const style = !slide && b.w > 0 ? { width: `calc(${Math.round(b.w * 100) / 100}px * 1.3333 * var(--ld-z, 1))` } : null;
  return h('img', { class: slide ? 'ld-simg' : 'ld-img', src, alt: b.alt || '', draggable: 'false', decoding: 'async', loading: 'lazy', referrerpolicy: 'no-referrer', style });
}

/** Un bloque del modelo → nodo DOM. opts: { urls, slideW } (slideW en pt para tamaños relativos). */
export function renderBlock(b, opts = {}) {
  const { urls, slideW } = opts;
  switch (b.t) {
    case 'p': {
      const kids = renderRuns(b.runs);
      const style = {};
      if (b.align && ALIGN[b.align]) style['text-align'] = ALIGN[b.align];
      if (slideW && b.sz) style['font-size'] = `${Math.round((b.sz / slideW) * 100 * 1000) / 1000}cqw`;
      if (b.list) {
        style['--ld-depth'] = String(Math.min(8, b.list.depth || 0));
        return h('div', { class: 'ld-li', style }, [h('span', { class: 'ld-marker', 'aria-hidden': 'true', text: b.list.marker || '' }), h('span', { class: 'ld-li-t' }, kids.length ? kids : ['\u00a0'])]);
      }
      if (b.lvl && !slideW) {
        const lv = Math.min(6, Math.max(1, b.lvl));
        return h(`h${Math.min(6, lv + 1)}`, { class: `ld-h ld-h${lv}`, style }, kids);
      }
      if (b.quote) return h('blockquote', { class: 'ld-quote', style }, kids);
      return h('p', { class: b.pre ? 'ld-p ld-pre' : 'ld-p', style }, kids.length ? kids : ['\u00a0']);
    }
    case 'table': {
      const rows = b.rows.map((row) => h('tr', {}, row.map((c) => {
        const td = h('td', {}, (c.blocks || []).map((x) => renderBlock(x, opts)));
        if (c.cs > 1) td.colSpan = Math.min(1000, c.cs);
        if (c.rs > 1) td.rowSpan = Math.min(65534, c.rs);
        return td;
      })));
      return h('div', { class: 'ld-tablewrap' }, [h('table', { class: 'ld-table' }, [h('tbody', {}, rows)])]);
    }
    case 'img': return imgNode(b, urls, Boolean(slideW));
    case 'hr': return h('hr', { class: 'ld-hr' });
    case 'code': return h('pre', { class: 'ld-pre-b' }, [h('code', { text: b.text })]);
    default: return h('div', { class: 'ld-p' });
  }
}

/** Diapositiva: caja con proporción fija; posiciones en % y letra en cqw. */
export function renderSlide(s, i, opts = {}) {
  const W = s.w > 0 ? s.w : 720, H = s.h > 0 ? s.h : 540;
  const pct = (v, t) => `${Math.round((v / t) * 100000) / 1000}%`;
  const items = s.items.map((it) => {
    const style = { left: pct(it.x, W), top: pct(it.y, H), width: pct(Math.max(it.w, 1), W), height: pct(Math.max(it.h, 1), H) };
    if (it.img) return h('div', { class: 'ld-sitem ld-sitem-img', style }, [imgNode(it.img, opts.urls, true)]);
    return h('div', { class: `ld-sitem${it.title ? ' ld-stitle' : ''}`, style: { ...style, 'font-size': `${Math.round((18 / W) * 100000) / 1000}cqw` } },
      (it.blocks || []).map((b) => renderBlock(b, { urls: opts.urls, slideW: W })));
  });
  const box = h('div', { class: 'ld-slide', style: { 'aspect-ratio': `${W} / ${H}` }, role: 'group', 'aria-label': `Diapositiva ${i + 1}${s.titulo ? `: ${s.titulo}` : ''}` }, items);
  return h('section', { class: 'ld-slidewrap', dataset: { unit: String(i) } }, [
    h('div', { class: 'ld-slidehead' }, [h('span', { class: 'ld-slidenum', text: `${i + 1}` }), s.oculta ? h('span', { class: 'ld-tag', text: 'Oculta' }) : null]),
    box,
    s.notas && s.notas.trim() ? h('details', { class: 'ld-notes' }, [h('summary', { text: 'Notas del orador' }), h('p', { class: 'ld-pre', text: s.notas.trim() })]) : null,
  ]);
}

/** Índice de celdas combinadas: start "r,c" → {rs,cs}; covered: Set "r,c". */
export function mergeIndex(merges) {
  const starts = new Map(), covered = new Set();
  for (const m of merges || []) {
    starts.set(`${m.r},${m.c}`, m);
    for (let r = m.r; r < m.r + m.rs; r++) for (let c = m.c; c < m.c + m.cs; c++) if (r !== m.r || c !== m.c) covered.add(`${r},${c}`);
  }
  return { starts, covered };
}

/** Cabecera de una hoja (A, B, C…). */
export function sheetHead(sheet) {
  const n = Math.max(1, sheet.ncols || 0);
  return h('thead', {}, [h('tr', {}, [h('th', { class: 'ld-corner', scope: 'col', 'aria-label': 'Fila' }), ...Array.from({ length: n }, (_, c) => h('th', { scope: 'col', text: colName(c) }))])]);
}

/** Filas [from, to) de una hoja. */
export function sheetRows(sheet, from, to, idx) {
  const n = Math.max(1, sheet.ncols || 0);
  const out = [];
  for (let r = from; r < to; r++) {
    const row = sheet.filas[r] || [];
    const tds = [h('th', { scope: 'row', class: 'ld-rown', text: String(r + 1) })];
    for (let c = 0; c < n; c++) {
      const key = `${r},${c}`;
      if (idx.covered.has(key)) continue;
      const cell = row[c];
      const td = h('td', { class: [cell?.num && 'ld-num', cell?.b && 'ld-b'].filter(Boolean).join(' ') || null, text: cellText(cell) });
      const m = idx.starts.get(key);
      if (m) { if (m.cs > 1) td.colSpan = m.cs; if (m.rs > 1) td.rowSpan = m.rs; }
      tds.push(td);
    }
    out.push(h('tr', { dataset: { unit: String(r) } }, tds));
  }
  return out;
}

// ------------------------------------------------------------ resaltado
const HL = typeof CSS !== 'undefined' && CSS.highlights && typeof Highlight === 'function';
export const canHighlight = () => Boolean(HL);

/** Rangos de q en los nodos de texto de root (sin tildes ni mayúsculas). */
export function textRanges(root, query) {
  const q = fold(String(query || '').trim());
  const out = [];
  if (!root || q.length < 2) return out;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const t = node.nodeValue;
    if (!t || t.length < q.length) continue;
    const f = fold(t);
    if (f.length !== t.length) { if (f.includes(q)) { const r = document.createRange(); r.selectNodeContents(node); out.push(r); } continue; }
    let i = f.indexOf(q);
    while (i >= 0) {
      const r = document.createRange();
      r.setStart(node, i); r.setEnd(node, i + q.length);
      out.push(r);
      i = f.indexOf(q, i + q.length);
    }
  }
  return out;
}

/** Marca todas las coincidencias y la actual. Sin Highlight API: marca los elementos padre. */
export function paintHits(root, query, current) {
  clearHits(root);
  const ranges = textRanges(root, query);
  if (HL) {
    if (ranges.length) CSS.highlights.set('ld-hit', new Highlight(...ranges));
    if (current) CSS.highlights.set('ld-hit-cur', new Highlight(current));
  } else {
    for (const r of ranges) r.startContainer.parentElement?.classList.add('ld-hitbox');
  }
  return ranges;
}

export function clearHits(root) {
  if (HL) { CSS.highlights.delete('ld-hit'); CSS.highlights.delete('ld-hit-cur'); }
  for (const e of root?.querySelectorAll?.('.ld-hitbox') || []) e.classList.remove('ld-hitbox');
}
