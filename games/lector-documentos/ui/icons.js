/** Iconos SVG propios (trazos simples), sin fuentes ni recursos externos. */
const P = {
  logo: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 15.5h6M9 9h3',
  open: 'M3 7h6l2 2h10v10H3zM3 7V5h6',
  prev: 'M15 5l-7 7 7 7',
  next: 'M9 5l7 7-7 7',
  minus: 'M5 12h14',
  plus: 'M12 5v14M5 12h14',
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5 20 20',
  moon: 'M19 14.5A7.5 7.5 0 0 1 9.5 5 7.5 7.5 0 1 0 19 14.5z',
  iris: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM18 16l.8 2.2L21 19l-2.2.8L18 22l-.8-2.2L15 19l2.2-.8z',
  thumbs: 'M4 4h6v7H4zM4 14h6v6H4zM13 5h7M13 9h7M13 15h7M13 19h5',
  text: 'M5 6V4h14v2M12 4v16M9 20h6',
  trash: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13',
  close: 'M6 6l12 12M18 6 6 18',
  check: 'M5 12.5l4.5 4.5L19 7',
  quiz: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17v.1',
  sum: 'M5 6h14M5 10h14M5 14h9M5 18h6',
  copy: 'M8 8h11v12H8zM5 16V4h11',
  learn: 'M3 7l9-4 9 4-9 4zM7 9v5c0 1.7 2.2 3 5 3s5-1.3 5-3V9',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  sample: 'M6 3h8l4 4v14H6zM14 3v4h4M9 13l2 2 4-4',
  word: 'M6 3h8l4 4v14H6zM14 3v4h4M8.5 11l1.2 5 1.3-4 1.3 4 1.2-5',
  sheet: 'M4 4h16v16H4zM4 9h16M4 14h16M10 4v16',
  slides: 'M3 5h18v11H3zM12 16v4M8 20h8M7 9h6M7 12h4',
  letra: 'M3 18l4-11 4 11M4.5 14h5M14 18l3-8 3 8M15 15.5h4',
};

const NS = 'http://www.w3.org/2000/svg';
export function icon(name, cls = 'ld-ic') {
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
