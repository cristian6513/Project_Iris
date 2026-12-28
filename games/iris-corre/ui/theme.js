/** Tema a partir de los tokens del host (copiado de Memoria de Iris 0.1.0). */

// ------------------------------------------------------------------ tema
/** Color CSS → [r,g,b,a] 0..1 (hex, rgb[a], hsl[a], color(srgb…)); null si no se entiende. */
export function parseCssColorA(str) {
  if (typeof str !== 'string') return null;
  str = str.trim().toLowerCase();
  if (!str) return null;
  const hex = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(str);
  if (hex) {
    let hx = hex[1];
    if (hx.length <= 4) hx = [...hx].map((c) => c + c).join('');
    const n = (i) => parseInt(hx.slice(i, i + 2), 16) / 255;
    return [n(0), n(2), n(4), hx.length === 8 ? n(6) : 1];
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

/** Tema a partir de los tokens del host: manda el color del texto (claro → tema oscuro). Sin tokens: oscuro. */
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
