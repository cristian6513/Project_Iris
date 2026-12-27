/**
 * Lector PDF — exportar con pdf-lib: rellena el formulario, ordena/gira/une
 * páginas según el plan y dibuja las anotaciones. Sin DOM: se prueba en Node.
 *
 * sources: [Uint8Array] (0 = documento principal; el resto, PDF unidos).
 * plan: [{src, page, rot}] · annots: {"src:page": [anotación]} · form: {nombre: valor}
 * Anotaciones (espacio PDF de la página original, sin girar):
 *   {t:'hl'|'ul', rects:[[x1,y1,x2,y2]], color}
 *   {t:'ink'|'sig', paths:[[x,y,x,y…]], w, color}
 *   {t:'txt', x, y, size, text, rot, font:'helv'|'cursiva', color}
 *   {t:'note', x, y, text}
 */
import {
  PDFDocument, rgb, degrees, StandardFonts, PDFHexString, PDFTextField, PDFCheckBox, PDFDropdown,
  PDFRadioGroup, PDFOptionList, LineCapStyle, BlendMode,
} from './pdf-lib.min.js';
import { winAnsiSafe } from './model.js';

export class SaveError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

export function hexToRgb(hex, fallback = [1, 0.82, 0.25]) {
  const m = /^#([0-9a-f]{6})$/i.exec(String(hex || ''));
  const c = m ? [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255) : fallback;
  return rgb(c[0], c[1], c[2]);
}

async function load(bytes, i) {
  try {
    const pdf = await PDFDocument.load(bytes, { updateMetadata: false });
    if (!pdf.getPageCount()) throw new Error('sin páginas');
    return pdf;
  } catch (e) {
    if (/encrypt/i.test(e?.name || '') || /encrypt/i.test(e?.message || '')) {
      throw new SaveError('cifrado', i ? 'Uno de los PDF unidos está protegido y no se puede copiar.' : 'Este PDF está protegido: se puede leer, pero no guardar cambios.');
    }
    throw new SaveError('roto', i ? 'Uno de los PDF unidos está dañado.' : 'No se pudo leer el PDF para guardarlo.');
  }
}

/** Rellena los campos del formulario por nombre. Devuelve cuántos se cambiaron. */
export function fillForm(pdf, values) {
  let n = 0;
  if (!values || !Object.keys(values).length) return 0;
  let form;
  try { form = pdf.getForm(); } catch { return 0; }
  for (const [name, value] of Object.entries(values)) {
    const f = form.getFieldMaybe(name);
    if (!f) continue;
    try {
      if (f instanceof PDFTextField) {
        const s = winAnsiSafe(String(value ?? ''));
        const max = f.getMaxLength();
        f.setText(max ? s.slice(0, max) : s);
      } else if (f instanceof PDFCheckBox) {
        if (value) f.check(); else f.uncheck();
      } else if (f instanceof PDFDropdown || f instanceof PDFOptionList) {
        const opts = f.getOptions();
        const want = [].concat(value).filter((v) => opts.includes(v));
        if (want.length) f.select(f instanceof PDFDropdown ? want[0] : want); else f.clear();
      } else if (f instanceof PDFRadioGroup) {
        // pdf.js da el estado «encendido» del botón (p. ej. "1" cuando hay /Opt); pdf-lib quiere la opción.
        const opts = f.getOptions();
        let pick = opts.includes(value) ? value : null;
        if (pick == null && value) {
          const ons = f.acroField.getOnValues().map((n) => (n.decodeText ? n.decodeText() : String(n).replace(/^\//, '')));
          const i = ons.indexOf(String(value));
          if (i >= 0 && i < opts.length) pick = opts[i];
        }
        if (pick != null) f.select(pick); else if (!value) f.clear();
      } else continue;
      n += 1;
    } catch { /* campo raro: se deja como estaba */ }
  }
  return n;
}

function hasFields(pdf) {
  try { return pdf.getForm().getFields().length > 0; } catch { return false; }
}

function svgPath(flat) {
  let d = '';
  for (let i = 0; i + 1 < flat.length; i += 2) d += `${i ? 'L' : 'M'}${(+flat[i]).toFixed(2)} ${(-flat[i + 1]).toFixed(2)} `;
  return d.trim();
}

function drawNote(pdf, page, a) {
  const ctx = pdf.context;
  const dict = ctx.obj({
    Type: 'Annot', Subtype: 'Text', Rect: [a.x, a.y - 20, a.x + 20, a.y], Name: 'Comment', F: 4, Open: false,
    C: [1, 0.82, 0.25], Contents: PDFHexString.fromText(String(a.text || '')), T: PDFHexString.fromText('Lector PDF'),
  });
  page.node.addAnnot(ctx.register(dict));
}

async function drawAnnots(pdf, page, list, fonts) {
  for (const a of list || []) {
    const color = hexToRgb(a.color);
    if (a.t === 'hl') {
      for (const [x1, y1, x2, y2] of a.rects || []) {
        page.drawRectangle({ x: x1, y: y1, width: x2 - x1, height: y2 - y1, color, opacity: 0.35, blendMode: BlendMode.Multiply });
      }
    } else if (a.t === 'ul') {
      for (const [x1, y1, x2, y2] of a.rects || []) {
        const th = Math.max(0.8, (y2 - y1) * 0.07);
        const y = y1 + th;
        page.drawLine({ start: { x: x1, y }, end: { x: x2, y }, thickness: th, color });
      }
    } else if (a.t === 'ink' || a.t === 'sig') {
      for (const p of a.paths || []) {
        if (p.length < 4) continue;
        page.drawSvgPath(svgPath(p), { x: 0, y: 0, borderColor: color, borderWidth: a.w || 2, borderLineCap: LineCapStyle.Round });
      }
    } else if (a.t === 'txt') {
      const font = a.font === 'cursiva' ? await fonts('cursiva') : await fonts('helv');
      const size = a.size || 14;
      const rot = a.rot || 0;
      const rad = ((rot - 90) * Math.PI) / 180;
      winAnsiSafe(a.text || '').split('\n').forEach((line, i) => {
        if (!line) return;
        const off = i * size * 1.25;
        page.drawText(line, { x: a.x + off * Math.cos(rad), y: a.y + off * Math.sin(rad), size, font, color, rotate: degrees(rot) });
      });
    } else if (a.t === 'note') {
      drawNote(pdf, page, a);
    }
  }
}

/**
 * Construye el PDF. Devuelve Uint8Array.
 * Si el principal tiene formulario y todas las páginas vienen de él se
 * conserva el formulario (campos editables); si no, se copia página a página.
 */
export async function exportPdf({ sources, plan, annots = {}, form = {}, title = '' }) {
  if (!sources?.length || !plan?.length) throw new SaveError('vacio', 'No hay páginas que guardar.');
  const base = await load(sources[0], 0);
  fillForm(base, form);
  const onlyMain = plan.every((it) => it.src === 0);
  const keepForm = onlyMain && hasFields(base);
  let out;
  let pages;
  if (keepForm) {
    out = base;
    const orig = out.getPages();
    if (plan.some((it) => !orig[it.page])) throw new SaveError('roto', 'Falta una página en el PDF.');
    pages = plan.map((it) => orig[it.page]);
    for (let i = orig.length - 1; i >= 0; i--) out.removePage(i);
    pages.forEach((p) => out.addPage(p));
  } else {
    try { if (hasFields(base)) base.getForm().updateFieldAppearances(); } catch { /* sin fuentes: se queda igual */ }
    out = await PDFDocument.create({ updateMetadata: false });
    const docs = [base];
    for (let i = 1; i < sources.length; i++) docs.push(plan.some((it) => it.src === i) ? await load(sources[i], i) : null);
    pages = [];
    // copiar por documento conservando el orden del plan
    const copied = new Map();
    for (let s = 0; s < docs.length; s++) {
      if (docs[s] && plan.some((it) => it.src === s && !(it.page < docs[s].getPageCount()))) {
        throw new SaveError('roto', 'Falta una página en uno de los PDF.');
      }
      const idx = plan.filter((it) => it.src === s).map((it) => it.page);
      if (!idx.length) continue;
      const got = await out.copyPages(docs[s], idx);
      idx.forEach((p, k) => copied.set(`${s}:${p}`, got[k]));
    }
    for (const it of plan) {
      const p = copied.get(`${it.src}:${it.page}`);
      out.addPage(p);
      pages.push(p);
    }
  }
  const cache = {};
  const fonts = async (k) => (cache[k] ||= await out.embedFont(k === 'cursiva' ? StandardFonts.TimesRomanItalic : StandardFonts.Helvetica));
  for (let i = 0; i < plan.length; i++) {
    const it = plan[i];
    const page = pages[i];
    const r = (((page.getRotation().angle + (it.rot || 0)) % 360) + 360) % 360;
    page.setRotation(degrees(r));
    await drawAnnots(out, page, annots[`${it.src}:${it.page}`], fonts);
  }
  if (title) out.setTitle(title);
  out.setModificationDate(new Date());
  out.setProducer('Lector PDF (IRIS) con pdf-lib');
  return out.save({ useObjectStreams: true });
}

/** ¿Tiene /Encrypt el PDF? (mira el principio y el final, donde está el trailer). */
export function looksEncrypted(bytes) {
  const n = bytes.length;
  const scan = (a, b) => {
    let s = '';
    for (let i = a; i < b; i++) s += String.fromCharCode(bytes[i]);
    return /\/Encrypt\s*\d+\s+\d+\s+R|\/Encrypt\s*<</.test(s);
  };
  const W = 65536;
  return scan(0, Math.min(n, W)) || (n > W && scan(Math.max(W, n - W), n));
}

/** ¿Empieza como un PDF? */
export function looksPdf(bytes) {
  const head = String.fromCharCode(...bytes.subarray(0, Math.min(1024, bytes.length)));
  return head.includes('%PDF-');
}
