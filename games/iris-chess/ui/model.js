/** Utilidades de la interfaz: tema IRIS, etiquetas y helpers de jugadas. */
import { parseCssColor, parseCssColorA, luminance } from './board3d.js';

export const APP_ID = 'iris-chess';

export const PIECE_STYLES = [
  { id: 'iris', label: 'Iris' },
  { id: 'cristal', label: 'Cristal' },
  { id: 'neon', label: 'Neón' },
  { id: 'facetas', label: 'Facetas' },
];
export const BOARD_STYLES = [
  { id: 'tema', label: 'Tema' },
  { id: 'madera', label: 'Madera' },
  { id: 'noche', label: 'Noche' },
];
export const OPPONENTS = [
  { id: 'builtin', label: 'Rival integrado' },
  { id: 'iris', label: 'Iris (chat)' },
  { id: 'humano', label: 'Dos personas' },
];

export const PROMO_OPTIONS = [
  { id: 'q', label: 'Dama' },
  { id: 'r', label: 'Torre' },
  { id: 'b', label: 'Alfil' },
  { id: 'n', label: 'Caballo' },
];

const DARK_BASE = [0.08, 0.10, 0.14];
const LIGHT_BASE = [0.94, 0.95, 0.97];

/**
 * Tema a partir de los tokens del host (cadenas CSS, pueden faltar).
 * El texto manda: si --os-text es claro, el tema es oscuro, aunque el panel
 * sea un cristal blanco translúcido («rgba(255,255,255,.06)»). En 0.3.1 se
 * miraba solo el RGB del panel e ignoraba su alfa, así que ese cristal se
 * leía como tema claro. Sin tokens legibles: oscuro.
 */
export function themeFromTokens(panelStr, textStr) {
  const panel = parseCssColorA(panelStr);
  const text = parseCssColorA(textStr);
  let dark;
  if (text && text[3] >= 0.5) dark = luminance(text) > 0.5;
  else if (panel && panel[3] >= 0.5) dark = luminance(panel) < 0.45;
  else dark = true;
  const base = dark ? DARK_BASE : LIGHT_BASE;
  // Panel visible: el token compuesto sobre una base del tema (el alfa cuenta).
  const vis = panel
    ? base.map((v, i) => v * (1 - panel[3]) + panel[i] * panel[3])
    : base.slice();
  return {
    dark,
    panel: vis,
    text: text ? text.slice(0, 3) : (dark ? [0.92, 0.94, 0.96] : [0.12, 0.14, 0.18]),
  };
}

export function readTheme(el) {
  const cs = getComputedStyle(el || document.documentElement);
  const accent = parseCssColor(cs.getPropertyValue('--iris-os-accent'), [0.18, 0.9, 1]);
  const accent2 = parseCssColor(cs.getPropertyValue('--iris-os-accent-2'), [1, 0.25, 0.82]);
  const t = themeFromTokens(cs.getPropertyValue('--os-panel'), cs.getPropertyValue('--os-text'));
  return { accent, accent2, ...t };
}

export function statusLabel(st, control, sideToPlay, canAsk = false) {
  if (!st) return '…';
  if (st.over) {
    const map = { mate: 'Jaque mate', ahogado: 'Ahogado', '50_jugadas': 'Tablas (50 jugadas)', material: 'Tablas (material)', repeticion: 'Tablas (repetición)', rendicion: 'Rendición' };
    return (map[st.reason] || 'Fin') + (st.result && st.result !== '*' ? ` · ${st.result}` : '');
  }
  const ask = canAsk ? 'pulsa «Avisar a Iris»' : 'escríbele en el chat: «te toca»';
  if (st.check) {
    if (sideToPlay === 'ia') return `Jaque · turno de Iris · ${ask}`;
    if (sideToPlay === 'builtin') return 'Jaque · mueve el rival';
    return 'Jaque · tu turno';
  }
  if (control === 'ia' && sideToPlay === 'ia') return `Turno de Iris · ${ask}`;
  if (sideToPlay === 'builtin') return 'Mueve el rival';
  return st.to_move === 'w' ? 'Turno de las blancas' : 'Turno de las negras';
}

/** Parsea legal_uci ("e2e4 e7e8q …") a objetos {uci,from,to,promo}. */
export function parseLegalUci(legalUci) {
  if (!legalUci) return [];
  return String(legalUci).trim().split(/\s+/).filter(Boolean).map((uci) => ({
    uci,
    from: uci.slice(0, 2),
    to: uci.slice(2, 4),
    promo: uci.length > 4 ? uci[4] : '',
  }));
}

export function historyLine(history) {
  const parts = [];
  for (let i = 0; i < history.length; i++) {
    if (i % 2 === 0) parts.push(`${(i / 2 | 0) + 1}.`);
    parts.push(history[i].san || history[i].uci);
  }
  return parts.join(' ');
}

export function errorText(code) {
  return ({
    jugada_ilegal: 'Esa jugada no es legal.',
    partida_terminada: 'La partida ya terminó.',
    humano_jugando: 'La persona tiene el control.',
    nada_que_deshacer: 'No hay jugadas para deshacer.',
    sin_jugadas: 'No hay jugadas disponibles.',
    turno_iris: 'Es el turno de Iris.',
    no_es_turno_ia: 'No le toca a Iris.',
    origen_no_coincide: 'La jugada no corresponde a quien la envía.',
  })[code] || 'No se pudo completar la acción.';
}

/*
 * Resultado de context.askIris → texto para la persona. Nunca muestra el
 * motivo crudo («(refused)»): si IRIS da una explicación se enseña tal cual;
 * no se sabe aún en qué campo llega, así que se prueban message, detail,
 * error y reason_text, en ese orden.
 */
export const ASK_SENT_TEXT = 'Mensaje enviado a Iris.';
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

/** Texto para un askIris que lanza una excepción (el mensaje lo pone IRIS). */
export function askErrorOutcome(error) {
  const text = irisText(error?.message) || irisText(typeof error === 'string' ? error : '');
  return { kind: 'error', text: text ? `No se pudo enviar: ${text}` : 'No se pudo enviar.' };
}

/* ── 0.4.0: lo que enseña el panel lateral ─────────────────────────────────────────── */

const SAN_ES = { K: 'R', Q: 'D', R: 'T', B: 'A', N: 'C' };

/** SAN en notación española: Rey, Dama, Torre, Alfil, Caballo (las casillas no cambian). */
export function spanishSan(san) {
  return String(san || '').replace(/[KQRBN]/g, (c) => SAN_ES[c]);
}

/** La pista con las mismas letras que la lista de jugadas (Cf3, no Nf3) y dicha con casillas. */
export function hintText(r) {
  const uci = String(r?.uci || '');
  return `Pista: ${spanishSan(r?.san || '')}, de ${uci.slice(0, 2)} a ${uci.slice(2, 4)}`;
}

/**
 * Filas de la lista de jugadas desde `moves_san` («1. e4 e5 2. Nf3 …», puede venir recortada
 * por delante): [{ n, white, black, whitePly, blackPly }], con el ply de cada media jugada.
 */
export function moveRows(movesSan) {
  const tokens = String(movesSan || '').trim().split(/\s+/).filter(Boolean);
  const rows = [];
  let row = null;
  for (const t of tokens) {
    const num = /^(\d+)\.(\.\.)?$/.exec(t);
    if (num) { row = { n: Number(num[1]), white: '', black: '' }; rows.push(row); continue; }
    if (!row) { row = { n: 0, white: '', black: '' }; rows.push(row); } // recortada: sin número
    if (!row.white) row.white = t;
    else row.black = t;
  }
  return rows.filter((r) => r.n > 0).map((r) => ({
    ...r, whitePly: (r.n - 1) * 2, blackPly: r.white || r.black ? (r.n - 1) * 2 + 1 : -1,
  }));
}

const START = { P: 8, N: 2, B: 2, R: 2, Q: 1 };
export const PIECE_VALUE = { P: 1, N: 3, B: 3, R: 5, Q: 9 };
export const PIECE_GLYPH = { P: '♟', N: '♞', B: '♝', R: '♜', Q: '♛' };

/**
 * Lo que cada bando ha capturado, mirando la posición: `white` son las piezas negras que
 * faltan, `black` las blancas. Con una coronación sobran piezas: no cuentan como capturas.
 * `diff` es el material de las blancas menos el de las negras.
 */
export function capturedFrom(fen) {
  const board = String(fen || '').split(/\s+/)[0] || '';
  const count = { w: { P: 0, N: 0, B: 0, R: 0, Q: 0 }, b: { P: 0, N: 0, B: 0, R: 0, Q: 0 } };
  for (const ch of board) {
    const up = ch.toUpperCase();
    if (!(up in START)) continue;
    count[ch === up ? 'w' : 'b'][up] += 1;
  }
  const missing = (side) => Object.keys(START).flatMap((k) => Array(Math.max(0, START[k] - count[side][k])).fill(k));
  const material = (side) => Object.keys(START).reduce((sum, k) => sum + count[side][k] * PIECE_VALUE[k], 0);
  return { white: missing('b'), black: missing('w'), diff: material('w') - material('b') };
}

const PIECE_WORD = { P: 'peón', N: 'caballo', B: 'alfil', R: 'torre', Q: 'dama', K: 'rey' };
const FEMALE = 'RQ';

/** Lo que hay en una casilla, en palabras: «peón blanco», «dama negra» o «vacía». */
export function pieceName(fen, square) {
  const row = (String(fen || '').split(/\s+/)[0] || '').split('/')[8 - Number(square?.[1])] || '';
  const want = 'abcdefgh'.indexOf(square?.[0]);
  let f = 0;
  for (const ch of row) {
    if (/\d/.test(ch)) { f += Number(ch); continue; }
    if (f === want) {
      const up = ch.toUpperCase();
      const color = ch === up ? 'blanc' : 'negr';
      return `${PIECE_WORD[up]} ${color}${FEMALE.includes(up) ? 'a' : 'o'}`;
    }
    f += 1;
  }
  return 'vacía';
}

/** Casilla vecina con una flecha del teclado, según el lado desde el que se mira. */
export function moveCursor(square, key, black = false) {
  const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[key];
  if (!step) return null;
  const clamp = (v) => Math.max(0, Math.min(7, v));
  const s = black ? -1 : 1;
  const file = clamp('abcdefgh'.indexOf(square[0]) + step[0] * s);
  const rank = clamp(Number(square[1]) - 1 + step[1] * s);
  return 'abcdefgh'[file] + (rank + 1);
}

/** Casilla del rey de un color ('w' | 'b') en la posición, o null. */
export function kingSquare(fen, color) {
  const rows = (String(fen || '').split(/\s+/)[0] || '').split('/');
  const king = color === 'w' ? 'K' : 'k';
  for (let r = 0; r < rows.length; r++) {
    let f = 0;
    for (const ch of rows[r]) {
      if (/\d/.test(ch)) { f += Number(ch); continue; }
      if (ch === king) return 'abcdefgh'[f] + (8 - r);
      f += 1;
    }
  }
  return null;
}

/** Título y frase del final para quien juega: { title, text } o null si sigue. */
export function resultText(state) {
  const st = state?.status;
  if (!st?.over) return null;
  const reason = { mate: 'Jaque mate', ahogado: 'Ahogado', '50_jugadas': 'Tablas por 50 jugadas',
    material: 'Tablas por material', repeticion: 'Tablas por repetición' }[st.reason] || 'Fin de la partida';
  if (st.reason === 'rendicion') {
    const winner = st.result === '1-0' ? 'blancas' : 'negras';
    if (state.opponent === 'humano') return { title: 'Rendición', text: `Ganan las ${winner}.` };
    return { title: 'Te rendiste', text: `Ganó ${state.opponent === 'iris' ? 'Iris' : 'el rival'}.` };
  }
  if (st.result === '1/2-1/2' || st.reason !== 'mate') return { title: reason, text: 'La partida termina en tablas.' };
  const whiteWon = st.result === '1-0';
  const humanWhite = state.human_side === 'blancas';
  const rival = state.opponent === 'iris' ? 'Iris' : 'el rival';
  if (state.opponent === 'humano') return { title: reason, text: `Ganan las ${whiteWon ? 'blancas' : 'negras'}.` };
  return { title: reason, text: whiteWon === humanWhite ? '¡Ganaste!' : `Ganó ${rival}.` };
}

/** ¿Las dos lecturas son la misma partida en el mismo punto? */
export function sameGame(a, b) {
  if (!a || !b) return false;
  return ['game_id', 'restarts', 'ply', 'fen', 'control', 'opponent', 'human_side', 'difficulty',
    'style_pieces', 'style_board', 'last_comment', 'resigned'].every((key) => a[key] === b[key]);
}
