// Iconos propios de Lector PDF (SVG 24×24, trazo de 1.7, currentColor).
const P = {
  logo: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 15.5h6M9 9h3',
  open: 'M3 7h6l2 2h10v10H3zM3 7V5h6',
  save: 'M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6',
  read: 'M3 5.5C6 4 9 4 12 6c3-2 6-2 9-.5V19c-3-1.5-6-1.5-9 .5-3-2-6-2-9-.5zM12 6v13.5',
  edit: 'M4 20l1-4L16 5l3 3L8 19zM14 7l3 3',
  pages: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  prev: 'M15 5l-7 7 7 7',
  next: 'M9 5l7 7-7 7',
  minus: 'M5 12h14',
  plus: 'M12 5v14M5 12h14',
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5 20 20',
  moon: 'M19 14.5A7.5 7.5 0 0 1 9.5 5 7.5 7.5 0 1 0 19 14.5z',
  iris: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM18 16l.8 2.2L21 19l-2.2.8L18 22l-.8-2.2L15 19l2.2-.8z',
  thumbs: 'M4 4h6v7H4zM4 14h6v6H4zM13 5h7M13 9h7M13 15h7M13 19h5',
  cursor: 'M6 3l12 9-5.5 1L15 19l-2.5 1.2-2.6-5.9L6 18z',
  hl: 'M5 19h14M7 15l7-9 4 3-7 9H7z',
  ul: 'M7 4v7a5 5 0 0 0 10 0V4M5 20h14',
  note: 'M5 4h14v11l-5 5H5zM14 20v-5h5M8 9h8M8 12.5h5',
  pen: 'M4 18c3-6 5-10 7-10s0 8 3 8 3-6 6-6',
  text: 'M5 6V4h14v2M12 4v16M9 20h6',
  sign: 'M3 18c2 0 3-8 5-8s0 7 2 7 2-4 4-4 1 3 2 3 2-1 5-1M3 21h18',
  eraser: 'M8 20h12M5 15l8-9 6 5-7 9H9z',
  undo: 'M9 7 4 12l5 5M4 12h11a5 5 0 0 1 0 10h-2',
  redo: 'M15 7l5 5-5 5M20 12H9a5 5 0 0 0 0 10h2',
  rotl: 'M4 9a8 8 0 1 1 1.5 7.5M4 4v5h5',
  rotr: 'M20 9a8 8 0 1 0-1.5 7.5M20 4v5h-5',
  trash: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13',
  merge: 'M6 3h6l3 3v6M9 9h6l3 3v9H9zM4 3v9',
  split: 'M4 4h7v16H4zM13 4h7v16h-7z',
  up: 'M12 19V5M6 11l6-6 6 6',
  down: 'M12 5v14M6 13l6 6 6-6',
  left: 'M19 12H5M11 6l-6 6 6 6',
  right: 'M5 12h14M13 6l6 6-6 6',
  close: 'M6 6l12 12M18 6 6 18',
  check: 'M5 12.5l4.5 4.5L19 7',
  quiz: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17v.1',
  sum: 'M5 6h14M5 10h14M5 14h9M5 18h6',
  copy: 'M8 8h11v12H8zM5 16V4h11',
  fit: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
  extract: 'M6 3h8l4 4v6M14 3v4h4M6 3v18h6M15 17h7M19 14l3 3-3 3',
  learn: 'M3 7l9-4 9 4-9 4zM7 9v5c0 1.7 2.2 3 5 3s5-1.3 5-3V9',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  sample: 'M6 3h8l4 4v14H6zM14 3v4h4M9 13l2 2 4-4',
};

const NS = 'http://www.w3.org/2000/svg';
export function icon(name, cls = 'lp-ic') {
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', cls);
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  const p = document.createElementNS(NS, 'path');
  p.setAttribute('d', P[name] || P.file);
  p.setAttribute('fill', 'none');
  p.setAttribute('stroke', 'currentColor');
  p.setAttribute('stroke-width', '1.7');
  p.setAttribute('stroke-linecap', 'round');
  p.setAttribute('stroke-linejoin', 'round');
  svg.append(p);
  return svg;
}
export const ICONS = Object.keys(P);
