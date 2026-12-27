/**
 * Dibujos originales de Huerto de Iris, hechos con formas SVG simples.
 * Nada de imágenes externas ni innerHTML: todo se crea con createElementNS.
 */
import { CROP_COLORS, STAGE_INDEX } from './model.js';

const NS = 'http://www.w3.org/2000/svg';

function el(tag, attrs = {}, kids = []) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  for (const k of kids) if (k) n.appendChild(k);
  return n;
}

const LEAF = '#5fbf72';
const LEAF_DARK = '#3f9a57';

function starPath(cx, cy, r, inner, points) {
  let d = '';
  for (let i = 0; i < points * 2; i++) {
    const a = (Math.PI / points) * i - Math.PI / 2;
    const rr = i % 2 ? inner : r;
    d += `${i ? 'L' : 'M'}${(cx + rr * Math.cos(a)).toFixed(1)} ${(cy + rr * Math.sin(a)).toFixed(1)}`;
  }
  return d + 'Z';
}

function leaf(x, y, angle, len = 14, color = LEAF) {
  return el('ellipse', {
    cx: x, cy: y - len / 2, rx: len / 3.2, ry: len / 2, fill: color,
    transform: `rotate(${angle} ${x} ${y})`,
  });
}

function stem(x1, y1, x2, y2, w = 3) {
  return el('path', {
    d: `M${x1} ${y1} Q${x1 + (x2 - x1) * 0.2 - 3} ${(y1 + y2) / 2} ${x2} ${y2}`,
    stroke: LEAF_DARK, 'stroke-width': w, fill: 'none', 'stroke-linecap': 'round',
  });
}

function sparkles(color) {
  return el('g', { class: 'hi-sparkles', fill: color }, [
    el('path', { d: starPath(20, 22, 5, 1.6, 4) }),
    el('path', { d: starPath(82, 30, 4, 1.3, 4) }),
    el('path', { d: starPath(76, 12, 3, 1, 4) }),
  ]);
}

// ----------------------------------------------------------- cultivo maduro

const FULL = {
  azucena(c) {
    return el('g', {}, [stem(50, 88, 50, 38), leaf(50, 75, -60, 18), leaf(50, 67, 50, 14),
      ...Array.from({ length: 6 }, (_, i) => el('ellipse', { cx: 50, cy: 26, rx: 7, ry: 18, fill: c, transform: `rotate(${i * 60} 50 40)` })),
      el('circle', { cx: 50, cy: 40, r: 7, fill: '#fff1a8' })]);
  },
  aurora(c) {
    return el('g', {}, [stem(50, 90, 50, 22),
      ...Array.from({ length: 5 }, (_, i) => el('g', {}, [
        leaf(50, 78 - i * 10, -65, 25 - i * 3, i % 2 ? LEAF : c),
        leaf(50, 78 - i * 10, 65, 25 - i * 3, i % 2 ? c : LEAF),
      ])), el('circle', { cx: 50, cy: 23, r: 4, fill: '#e9e1ff' })]);
  },
  chispa(c) {
    return el('g', {}, [
      stem(50, 86, 50, 42),
      leaf(50, 74, -50, 14), leaf(50, 66, 48, 12),
      el('path', { d: starPath(50, 36, 17, 6, 4), fill: c }),
      el('path', { d: starPath(50, 36, 9, 3, 4), fill: '#fff6c9', transform: 'rotate(45 50 36)' }),
      el('circle', { cx: 50, cy: 36, r: 4.5, fill: '#bdf2ff', stroke: '#ffffff', 'stroke-width': 1 }),
    ]);
  },
  lunabaya(c) {
    const berry = (x, y, r, rot) => el('path', {
      d: `M${x} ${y - r} A${r} ${r} 0 1 0 ${x} ${y + r} A${r * 0.72} ${r} 0 1 1 ${x} ${y - r}Z`,
      fill: c, transform: `rotate(${rot} ${x} ${y})`,
    });
    return el('g', {}, [
      el('ellipse', { cx: 50, cy: 66, rx: 30, ry: 20, fill: LEAF_DARK }),
      el('ellipse', { cx: 38, cy: 58, rx: 16, ry: 13, fill: LEAF }),
      el('ellipse', { cx: 62, cy: 58, rx: 16, ry: 13, fill: LEAF }),
      el('ellipse', { cx: 50, cy: 50, rx: 15, ry: 12, fill: LEAF }),
      berry(36, 55, 7, -20), berry(52, 46, 7, 10), berry(64, 60, 7, 30), berry(46, 66, 6, -5), berry(30, 70, 5, 15),
    ]);
  },
  nubecilla(c) {
    return el('g', {}, [
      stem(50, 86, 50, 50),
      leaf(50, 78, -55, 13), leaf(50, 72, 55, 13),
      el('circle', { cx: 38, cy: 42, r: 13, fill: c }),
      el('circle', { cx: 62, cy: 42, r: 13, fill: c }),
      el('circle', { cx: 50, cy: 32, r: 15, fill: '#ffe4f2' }),
      el('circle', { cx: 50, cy: 46, r: 12, fill: '#fff4fa' }),
      el('circle', { cx: 44, cy: 30, r: 4, fill: '#ffffff', opacity: 0.85 }),
    ]);
  },
  campanilla(c) {
    const bell = (x, y) => el('g', {}, [
      el('path', { d: `M${x - 8} ${y + 10} Q${x - 8} ${y - 6} ${x} ${y - 6} Q${x + 8} ${y - 6} ${x + 8} ${y + 10} Q${x} ${y + 6} ${x - 8} ${y + 10}Z`, fill: c }),
      el('path', { d: starPath(x, y + 12, 3.6, 1.3, 5), fill: '#ffe27a' }),
    ]);
    return el('g', {}, [
      el('path', { d: 'M46 88 Q40 50 56 22 Q70 16 76 30', stroke: LEAF_DARK, 'stroke-width': 3, fill: 'none', 'stroke-linecap': 'round' }),
      leaf(44, 78, -60, 15), leaf(45, 64, 50, 12),
      el('path', { d: 'M52 40 L36 40 M60 26 L60 34 M76 30 L76 40', stroke: LEAF_DARK, 'stroke-width': 2, 'stroke-linecap': 'round' }),
      bell(34, 46), bell(60, 40), bell(76, 46),
    ]);
  },
  cristalina(c) {
    const prism = (x, y, w, h, rot) => el('g', { transform: `rotate(${rot} ${x} ${y + h})` }, [
      el('path', { d: `M${x - w} ${y + h} L${x - w} ${y + 8} L${x} ${y} L${x + w} ${y + 8} L${x + w} ${y + h}Z`, fill: c, opacity: 0.9 }),
      el('path', { d: `M${x} ${y} L${x + w} ${y + 8} L${x + w} ${y + h} L${x} ${y + h}Z`, fill: '#ffffff', opacity: 0.28 }),
      el('path', { d: `M${x - w * 0.5} ${y + 12} L${x - w * 0.5} ${y + h - 6}`, stroke: '#ffffff', 'stroke-width': 1.5, opacity: 0.7 }),
    ]);
    return el('g', {}, [
      el('ellipse', { cx: 50, cy: 84, rx: 22, ry: 5, fill: LEAF_DARK }),
      prism(36, 46, 7, 38, -18),
      prism(64, 44, 7, 40, 16),
      prism(50, 22, 9, 62, 0),
    ]);
  },
};

// ---------------------------------------------------------------- etapas

function seedStage(c) {
  return el('g', {}, [
    el('ellipse', { cx: 50, cy: 82, rx: 9, ry: 5, fill: '#8a5f3d' }),
    el('circle', { cx: 50, cy: 78, r: 3.5, fill: c }),
  ]);
}

function sproutStage(c) {
  return el('g', {}, [
    stem(50, 86, 50, 66, 2.5),
    leaf(50, 68, -55, 14), leaf(50, 68, 55, 14),
    el('circle', { cx: 50, cy: 64, r: 2.5, fill: c }),
  ]);
}

function growingStage(c) {
  return el('g', {}, [
    stem(50, 88, 50, 46),
    leaf(50, 80, -60, 16), leaf(50, 72, 55, 16), leaf(50, 60, -45, 12),
    el('circle', { cx: 50, cy: 44, r: 6, fill: c, opacity: 0.85 }),
  ]);
}

/**
 * SVG de un cultivo en una etapa. `crop` vacío dibuja tierra lista.
 * Devuelve un <svg> con aria-hidden: el texto accesible va en la tarjeta.
 */
export function plantSvg(crop, stage) {
  const svg = el('svg', { viewBox: '0 0 100 100', class: 'hi-plant', 'aria-hidden': 'true', focusable: 'false' });
  const idx = STAGE_INDEX[stage] ?? -1;
  if (!crop || !FULL[crop] || idx < 0) {
    svg.appendChild(el('g', { class: 'hi-furrows', stroke: '#8a5f3d', 'stroke-width': 2.5, 'stroke-linecap': 'round', opacity: 0.55 }, [
      el('path', { d: 'M26 80 Q50 74 74 80' }), el('path', { d: 'M30 88 Q50 83 70 88' }),
    ]));
    return svg;
  }
  const c = CROP_COLORS[crop];
  let body;
  if (idx === 0) body = seedStage(c);
  else if (idx === 1) body = sproutStage(c);
  else if (idx === 2) body = growingStage(c);
  else body = FULL[crop](c);
  const g = el('g', { class: 'hi-sway' }, [body]);
  if (idx === 3) g.setAttribute('transform', 'translate(50 90) scale(0.82) translate(-50 -90)');
  svg.appendChild(g);
  if (idx === 4) svg.appendChild(sparkles(c));
  return svg;
}

/** Icono pequeño del cultivo maduro (tienda, cesta, widget). */
export function cropIcon(crop) {
  const svg = el('svg', { viewBox: '10 10 80 80', class: 'hi-icon', 'aria-hidden': 'true', focusable: 'false' });
  if (FULL[crop]) svg.appendChild(FULL[crop](CROP_COLORS[crop]));
  return svg;
}

/** Iconos de la interfaz (moneda, gota, hoja). */
export function uiIcon(name) {
  const svg = el('svg', { viewBox: '0 0 24 24', class: `hi-ui-icon hi-ui-${name}`, 'aria-hidden': 'true', focusable: 'false' });
  if (name === 'coin') {
    svg.append(el('circle', { cx: 12, cy: 12, r: 9, fill: '#f2c94c' }), el('circle', { cx: 12, cy: 12, r: 6, fill: 'none', stroke: '#c99a1e', 'stroke-width': 1.6 }));
  } else if (name === 'drop') {
    svg.append(el('path', { d: 'M12 3 C8 9 6 12 6 15 a6 6 0 0 0 12 0 C18 12 16 9 12 3Z', fill: '#6fc3ff' }));
  } else if (name === 'spark') {
    svg.append(el('path', { d: starPath(12, 12, 10, 3.5, 4), fill: 'currentColor' }));
  } else {
    svg.append(el('path', { d: 'M5 19 C5 9 11 4 20 4 C20 13 15 19 5 19Z', fill: LEAF }), el('path', { d: 'M5 19 L14 10', stroke: LEAF_DARK, 'stroke-width': 1.8 }));
  }
  return svg;
}
