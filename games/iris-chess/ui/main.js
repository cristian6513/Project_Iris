/** Iris Chess — ventana principal (SDK 2). */
import { createBoard3D } from './board3d.js';
import {
  APP_ID, PIECE_STYLES, BOARD_STYLES, OPPONENTS, PROMO_OPTIONS, PIECE_GLYPH,
  readTheme, statusLabel, parseLegalUci, errorText, askOutcome, askErrorOutcome,
  spanishSan, hintText, moveRows, capturedFrom, kingSquare, resultText, pieceName, moveCursor, sameGame,
} from './model.js';
import { askProblem, clip, isPlainObject } from './sdk.js';

function el(tag, cls, text, attrs = {}) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'dataset') Object.assign(n.dataset, v);
    else if (v != null) n.setAttribute(k, v);
  }
  return n;
}
function button(cls, text, onClick) {
  const b = el('button', cls, text, { type: 'button' });
  b.addEventListener('click', onClick);
  return b;
}
function select(options, value, onChange) {
  const s = el('select');
  for (const o of options) {
    const opt = el('option', null, o.label, { value: o.id });
    if (o.id === value) opt.selected = true;
    s.append(opt);
  }
  s.addEventListener('change', () => onChange && onChange(s.value));
  return s;
}
function labeled(label, control) {
  const wrap = el('label', 'ic-field');
  wrap.append(el('span', 'ic-field-label', label), control);
  return wrap;
}
function group(title, ...kids) {
  const g = el('div', 'ic-group');
  if (title) g.append(el('span', 'ic-group-label', title));
  const row = el('div', 'ic-group-row');
  kids.forEach((k) => row.append(k));
  g.append(row);
  return g;
}

/** Lo que acepta navigate(): { view: 'game' } o { action: 'new_game', opponent? }. */
export function parseNavigate(payload) {
  if (!isPlainObject(payload)) return null;
  const keys = Object.keys(payload);
  if (!keys.length || keys.some((k) => !['view', 'action', 'opponent'].includes(k))) return null;
  if ('view' in payload && payload.view !== 'game') return null;
  if ('action' in payload && payload.action !== 'new_game') return null;
  if (!('view' in payload) && !('action' in payload)) return null;
  if ('opponent' in payload) {
    if (payload.action !== 'new_game' || !OPPONENTS.some((o) => o.id === payload.opponent)) return null;
  }
  return payload.action === 'new_game'
    ? { action: 'new_game', opponent: payload.opponent || '' }
    : { view: 'game' };
}

/** Texto y datos de «Avisar a Iris», preparados antes del clic (≤300 / ≤4096 bytes). */
export function buildAsk(state) {
  if (!state) return null;
  const irisColor = state.human_side === 'blancas' ? 'negras' : 'blancas';
  const tail = state.history_tail || [];
  const last = tail.length ? tail[tail.length - 1] : null;
  const lastTxt = last ? ` Última jugada: ${spanishSan(last.san || last.uci)} (${last.uci}).` : ' Abres tú la partida.';
  const text = clip(`Te toca en Iris Chess: juegas con ${irisColor}.${lastTxt}${state.check ? ' Estás en jaque.' : ''}`, 300);
  let data = {
    app: 'iris-chess',
    ply: Number(state.ply) || 0,
    fen: String(state.fen || ''),
    iris_color: irisColor,
    side_to_play: String(state.side_to_play || ''),
    control: String(state.control || ''),
    last_move_uci: last ? String(last.uci) : '',
    last_move_san: last ? String(last.san || last.uci) : '',
    check: Boolean(state.check),
    legal_count: Number(state.legal_count) || 0,
  };
  if (askProblem({ text, data })) data = { app: 'iris-chess', ply: Number(state.ply) || 0 };
  return askProblem({ text, data }) ? null : { text, data };
}

/** Ventana para avisar a Iris tras «Reiniciar partida»: el gesto de IRIS caduca a los 3 s. */
export const RESTART_ASK_WINDOW_MS = 2500;

/** ¿Hay una partida empezada y sin terminar? (pedir confirmación antes de reiniciar) */
export function gameInProgress(state) {
  return Boolean(state && Number(state.ply) > 0 && !(state.status && state.status.over));
}

/** Texto y datos para contarle a Iris que la partida se reinició (≤300 / ≤4096 bytes). */
export function buildRestartAsk(state) {
  if (!state || state.opponent !== 'iris') return null;
  const irisColor = state.human_side === 'blancas' ? 'negras' : 'blancas';
  const turn = state.side_to_play === 'ia' ? ' Te toca abrir.' : ' Abro yo.';
  const text = clip(`Reinicié la partida de ajedrez; empezamos de nuevo. Juegas con ${irisColor}.${turn}`, 300);
  let data = {
    app: 'iris-chess',
    event: 'restart',
    game_id: Number(state.game_id) || 0,
    restarts: Number(state.restarts) || 0,
    ply: Number(state.ply) || 0,
    fen: String(state.fen || ''),
    iris_color: irisColor,
    side_to_play: String(state.side_to_play || ''),
    control: String(state.control || ''),
    difficulty: Number(state.difficulty) || 0,
  };
  if (askProblem({ text, data })) data = { app: 'iris-chess', event: 'restart', game_id: Number(state.game_id) || 0 };
  return askProblem({ text, data }) ? null : { text, data };
}

/** Texto y datos para contarle a Iris que la persona se rindió. Null si no se juega contra ella. */
export function buildResignAsk(state) {
  if (!state || state.opponent !== 'iris') return null;
  const data = {
    app: 'iris-chess',
    event: 'resign',
    game_id: Number(state.game_id) || 0,
    ply: Number(state.ply) || 0,
    iris_color: state.human_side === 'blancas' ? 'negras' : 'blancas',
    result: String(state.status?.result || ''),
  };
  const text = 'Me rindo: ganaste la partida de ajedrez.';
  return askProblem({ text, data }) ? null : { text, data };
}

/**
 * Contrato de IRIS OS: createApp(context) devuelve el controlador
 * { mount(root), refresh(), setVisibility({ visible }), navigate(payload), dispose() }.
 * dispose() libera timers, observadores, el bucle de dibujo y WebGL.
 */
export function createApp(context = {}) {
  let root = null;
  let state = null;
  let board = null;
  let selected = null;
  let busy = false;
  let disposed = false;
  let visible = false;
  let pollTimer = null;
  let themeTimer = null;
  let mo = null;
  let gen = 0; // lecturas viejas o en vuelo tras dispose/ocultar se descartan
  let legalCache = [];
  // Preferencias de «Nueva partida» — no se pisan al refrescar el estado.
  const prefs = { opponent: 'builtin', side: 'blancas', difficulty: '3' };
  let pendingPromo = null; // { from, to, options }
  let pendingNav = null; // navigate() antes de mount()
  let pendingAsk = null; // { text, data } listo antes del clic
  let askPly = -1;
  let askBusy = false;
  let askedPly = -1; // ply en que se avisó a Iris: «está pensando» hasta que juegue
  let overDismissed = -1; // partida cuya tarjeta final cerró la persona
  const canAsk = () => typeof context.askIris === 'function';

  const ui = {};
  async function call(action, args) {
    if (typeof context.call !== 'function') throw new Error('Esta app necesita una versión más nueva de IRIS.');
    return context.call(action, args);
  }
  function build() {
  const wrap = el('div', 'ic-root');

  const brand = el('div', 'ic-brand');
  brand.append(logoSvg(), el('span', null, 'Iris Chess'));
  ui.badge = el('span', 'ic-badge', 'Juegas tú', { role: 'status', 'aria-live': 'polite' });

  ui.toggle = button(null, 'Dejar jugar a Iris', async () => {
    const mode = state?.control === 'ia' ? 'humano' : 'ia';
    await act('set_control', { mode });
  });

  ui.opponent = select(OPPONENTS, prefs.opponent, (v) => { prefs.opponent = v; });
  ui.side = select([
    { id: 'blancas', label: 'Blancas' },
    { id: 'negras', label: 'Negras' },
    { id: 'aleatorio', label: 'Aleatorio' },
  ], prefs.side, (v) => { prefs.side = v; });
  ui.diff = select(
    [1, 2, 3, 4, 5].map((n) => ({ id: String(n), label: 'Nivel ' + n })),
    prefs.difficulty,
    (v) => { prefs.difficulty = v; },
  );
  ui.newGame = button('ic-primary', 'Empezar', async () => {
    await act('new_game', {
      opponent: prefs.opponent,
      side: prefs.side,
      difficulty: Number(prefs.difficulty),
    });
    selected = null;
    togglePanel(null);
    board?.resetCamera(state?.human_side === 'negras');
  });

  ui.undo = button(null, 'Deshacer', async () => {
    const tail = state?.history_tail || state?.history || [];
    const last = tail.length ? tail[tail.length - 1] : null;
    // Tras mate humano (sin respuesta del rival) solo 1 ply; si el último fue del rival, 2.
    let plies = 1;
    if (state?.opponent !== 'humano' && last && last.by && last.by !== 'humano') {
      plies = 2;
    }
    await act('undo', { plies });
    selected = null;
  });
  // «Reiniciar partida»: mismos rival, color y nivel. Con una partida empezada
  // pide confirmación en línea (sin window.confirm, que IRIS puede no tener).
  ui.restart = button('ic-restart', 'Reiniciar partida', () => {
    if (!state || busy || disposed) return;
    if (gameInProgress(state)) { showRestartConfirm(); return; }
    void doRestart();
  });
  ui.restartConfirm = el('div', 'ic-confirm', null, { role: 'group', 'aria-label': 'Confirmar reinicio' });
  ui.restartConfirm.hidden = true;
  ui.restartYes = button('ic-danger ic-restart-yes', 'Sí, reiniciar', () => { hideRestartConfirm(); void doRestart(); });
  ui.restartNo = button('ic-restart-no', 'No', () => { hideRestartConfirm(); ui.restart?.focus(); });
  ui.restartConfirm.append(el('span', 'ic-confirm-text', '¿Reiniciar? Se pierde la partida actual.'), ui.restartYes, ui.restartNo);
  ui.restartConfirm.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); hideRestartConfirm(); ui.restart?.focus(); }
  });
  // «Me rindo»: también con confirmación en línea. Entre dos personas pierde quien tiene el turno.
  ui.resign = button('ic-resign', 'Me rindo', () => {
    if (busy || disposed || !gameInProgress(state)) return;
    showResignConfirm();
  });
  ui.resignConfirm = el('div', 'ic-confirm', null, { role: 'group', 'aria-label': 'Confirmar rendición' });
  ui.resignConfirm.hidden = true;
  ui.resignText = el('span', 'ic-confirm-text', '');
  ui.resignYes = button('ic-danger ic-resign-yes', 'Sí, me rindo', () => { hideResignConfirm(); void doResign(); });
  ui.resignNo = button('ic-resign-no', 'No', () => { hideResignConfirm(); ui.resign?.focus(); });
  ui.resignConfirm.append(ui.resignText, ui.resignYes, ui.resignNo);
  ui.resignConfirm.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); hideResignConfirm(); ui.resign?.focus(); }
  });
  ui.hint = button(null, 'Pista', async () => {
    ui.notice.hidden = false; delete ui.notice.dataset.kind;
    ui.notice.textContent = 'Buscando una pista…';
    const r = await call('hint', {});
    if (disposed) return;
    if (r.ok) {
      ui.notice.hidden = false; delete ui.notice.dataset.kind;
      ui.notice.textContent = hintText(r);
      selected = r.uci.slice(0, 2);
      refreshBoard();
    } else {
      showErr(r);
    }
  });
  ui.pgn = button(null, 'Copiar partida', () => { void copyPgn(); });
  ui.resetView = button(null, 'Centrar vista', () => {
    board?.resetCamera(state?.human_side === 'negras');
  });
  ui.topView = button('ic-topview', 'Vista desde arriba', () => {
    const on = board?.setTopView(!board.isTopView()) ?? false;
    ui.topView.setAttribute('aria-pressed', String(on));
  });
  ui.topView.setAttribute('aria-pressed', 'false');
  ui.pieces = select(PIECE_STYLES, 'iris', async (v) => {
    await act('set_style', { pieces: v, board: ui.boardStyle.value });
  });
  ui.boardStyle = select(BOARD_STYLES, 'tema', async (v) => {
    await act('set_style', { pieces: ui.pieces.value, board: v });
  });

  // 0.4.0: una sola fila. «Nueva partida» y «Vista» se abren como menús; la partida en
  // curso deja a mano solo lo que se usa jugando.
  ui.newOpen = button('ic-primary ic-menu-btn', 'Nueva partida', () => togglePanel('new'));
  ui.viewOpen = button('ic-menu-btn', 'Vista', () => togglePanel('view'));
  for (const b of [ui.newOpen, ui.viewOpen]) {
    b.setAttribute('aria-expanded', 'false');
    b.append(el('span', 'ic-caret', '▾', { 'aria-hidden': 'true' }));   // fuera del nombre accesible
  }
  ui.newPanel = el('div', 'ic-panel ic-panel-new', null, { role: 'dialog', 'aria-label': 'Nueva partida' });
  ui.newPanel.append(group('Nueva partida',
    labeled('Rival', ui.opponent),
    labeled('Color', ui.side),
    labeled('Nivel', ui.diff),
    ui.newGame,
  ));
  ui.viewPanel = el('div', 'ic-panel ic-panel-view', null, { role: 'dialog', 'aria-label': 'Vista' });
  ui.viewPanel.append(group('Vista',
    labeled('Piezas', ui.pieces),
    labeled('Tablero', ui.boardStyle),
    ui.topView,
    ui.resetView,
    ui.pgn,
  ));
  ui.newPanel.hidden = true;
  ui.viewPanel.hidden = true;
  for (const panel of [ui.newPanel, ui.viewPanel]) {
    panel.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); togglePanel(null); } });
  }

  const top = el('div', 'ic-top');
  top.append(
    brand,
    ui.badge,
    el('span', 'ic-spacer'),
    group('Partida', ui.toggle, ui.restart, ui.restartConfirm, ui.undo, ui.hint, ui.resign, ui.resignConfirm),
    ui.newOpen,
    ui.viewOpen,
    ui.newPanel,
    ui.viewPanel,
  );

  const stage = el('div', 'ic-stage');
  const canvas = el('canvas', 'ic-canvas', null, {
    tabindex: '0', role: 'application',
    'aria-label': 'Tablero de ajedrez. Usa las flechas para elegir una casilla e Intro para coger o soltar la pieza.',
  });
  canvas.addEventListener('keydown', onBoardKey);
  canvas.addEventListener('focus', () => { if (canvas.matches(':focus-visible')) showCursor(); });
  canvas.addEventListener('blur', () => board?.setCursor(null));
  ui.say = el('div', 'ic-sr', '', { role: 'status', 'aria-live': 'polite' });
  ui.coords = el('div', 'ic-coords', null, { 'aria-hidden': 'true' });
  // Fin de la partida: resultado y revancha sobre el tablero.
  ui.over = el('div', 'ic-over', null, { role: 'dialog', 'aria-label': 'Fin de la partida' });
  ui.overTitle = el('div', 'ic-over-title', '');
  ui.overText = el('div', 'ic-over-text', '');
  ui.overAgain = button('ic-primary', 'Revancha', () => {
    hideOver();
    void doRestart();
  });
  ui.overCopy = button(null, 'Copiar partida', () => { void copyPgn(); });
  ui.overClose = button('ic-over-close', 'Ver el tablero', () => { overDismissed = state?.game_id ?? 0; hideOver(); });
  const overRow = el('div', 'ic-over-row');
  overRow.append(ui.overAgain, ui.overCopy, ui.overClose);
  ui.over.append(ui.overTitle, ui.overText, overRow);
  ui.over.hidden = true;
  ui.banner = el('div', 'ic-banner');
  ui.bannerText = el('span', 'ic-banner-text', '');
  // Botón HTML: su «click» cubre ratón, Enter y Espacio (un gesto = un envío).
  ui.ask = button('ic-ask', 'Avisar a Iris', onAsk);
  ui.ask.hidden = true;
  ui.askStatus = el('span', 'ic-ask-status', '', { role: 'status', 'aria-live': 'polite' });
  ui.banner.append(ui.bannerText, ui.ask, ui.askStatus);
  ui.banner.hidden = true;
  ui.promo = el('div', 'ic-promo', null, { role: 'dialog', 'aria-label': 'Elegir pieza de promoción', hidden: 'true' });
  ui.promo.hidden = true;
  stage.append(canvas, ui.coords, ui.banner, ui.promo, ui.over, ui.say);
  // Tocar el tablero cierra los menús de la barra.
  stage.addEventListener('pointerdown', () => togglePanel(null));

  const side = el('aside', 'ic-side');
  side.append(el('h2', null, 'Partida'));
  ui.status = el('div', 'ic-status', 'Cargando…');
  ui.meta = el('div', 'ic-meta');
  side.append(ui.status, ui.meta);
  // Lo último que dijo Iris con su jugada, o que está pensando; su voz y su cara van en el
  // escritorio o en Companion.
  ui.iris = el('div', 'ic-iris', null, { 'aria-live': 'polite' });
  ui.irisName = el('span', 'ic-iris-name', 'Iris');
  ui.irisText = el('span', 'ic-iris-text', '');
  ui.iris.append(ui.irisName, ui.irisText);
  ui.iris.hidden = true;
  side.append(ui.iris);
  // Piezas capturadas por cada bando y la ventaja de material.
  ui.taken = el('div', 'ic-taken');
  side.append(ui.taken);
  side.append(el('h2', null, 'Jugadas'));
  ui.log = el('div', 'ic-log', '', { 'aria-live': 'polite' });
  side.append(ui.log);
  ui.notice = el('div', 'ic-notice', '');
  ui.notice.hidden = true;
  side.append(ui.notice);
  side.append(el('p', 'ic-foot', 'Piezas originales de Iris, con los colores del escritorio.'));

  const body = el('div', 'ic-body');
  body.append(stage, side);
  wrap.append(top, body);
  ui.root = wrap;
  ui.stage = stage;
  ui.canvas = canvas;
  return wrap;
  }

  function logoSvg() {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    const c = document.createElementNS(ns, 'circle');
    c.setAttribute('cx', '12'); c.setAttribute('cy', '12'); c.setAttribute('r', '9');
    c.setAttribute('fill', 'none'); c.setAttribute('stroke', 'currentColor'); c.setAttribute('stroke-width', '1.6');
    const c2 = document.createElementNS(ns, 'circle');
    c2.setAttribute('cx', '12'); c2.setAttribute('cy', '12'); c2.setAttribute('r', '4');
    c2.setAttribute('fill', 'currentColor');
    const c3 = document.createElementNS(ns, 'circle');
    c3.setAttribute('cx', '12'); c3.setAttribute('cy', '12'); c3.setAttribute('r', '1.5');
    c3.setAttribute('fill', 'var(--iris-os-accent-2, #ff3fd1)');
    svg.append(c, c2, c3);
    svg.style.color = 'var(--iris-os-accent, #2ee6ff)';
    return svg;
  }

  /** Abre un menú de la barra («new» | «view») y cierra el otro; null los cierra. */
  function togglePanel(which) {
    if (!ui.newPanel) return;
    const next = which === 'new' ? (ui.newPanel.hidden ? 'new' : null)
      : which === 'view' ? (ui.viewPanel.hidden ? 'view' : null) : null;
    for (const [id, panel, btn] of [['new', ui.newPanel, ui.newOpen], ['view', ui.viewPanel, ui.viewOpen]]) {
      panel.hidden = next !== id;
      btn.setAttribute('aria-expanded', String(next === id));
      btn.classList.toggle('ic-open', next === id);
    }
    if (next === 'new') ui.opponent.focus();
  }

  async function copyPgn() {
    const r = await call('export_pgn', {});
    if (disposed) return;
    try {
      await navigator.clipboard.writeText(r.pgn);
      setNotice('Partida copiada al portapapeles.', '');
    } catch {
      setNotice(r.pgn, '');
    }
  }

  function hideOver() { if (ui.over) ui.over.hidden = true; }

  function applyTheme() {
    if (disposed || !ui.root) return;
    const t = readTheme(ui.root);
    board?.setTheme(t);
    ui.root.dataset.theme = t.dark ? 'dark' : 'light';
  }

  function syncLegal() {
    legalCache = parseLegalUci(state?.legal_uci || '');
  }

  function refreshBoard() {
    if (!board || !state) return;
    board.setStyles(state.style_pieces, state.style_board);
    // Estilos del estado → selects de vista (no los de nueva partida).
    if (state.style_pieces && ui.pieces.value !== state.style_pieces) ui.pieces.value = state.style_pieces;
    if (state.style_board && ui.boardStyle.value !== state.style_board) ui.boardStyle.value = state.style_board;
    const legalTos = selected
      ? legalCache.filter((m) => m.from === selected).map((m) => m.to)
      : [];
    const tail = state.history_tail || state.history || [];
    const last = tail.length
      ? { from: tail.at(-1).uci.slice(0, 2), to: tail.at(-1).uci.slice(2, 4) }
      : null;
    const check = state.status?.check ? kingSquare(state.fen, state.status.to_move) : null;
    board.setPosition(state.fen, selected, legalTos, last, check);
  }

  function syncButtons() {
    if (!state || !ui.undo) return;
    ui.undo.disabled = !(state.ply > 0) || busy;
    ui.hint.disabled = !!(state.status && state.status.over) || busy;
    ui.resign.disabled = !gameInProgress(state) || busy;
    if (!gameInProgress(state)) hideResignConfirm();
  }

  function paint() {
    if (!state || disposed || !ui.root) return;
    applyTheme();
    syncLegal();
    const over = Boolean(state.status && state.status.over);
    const iaTurn = state.control === 'ia' && state.side_to_play === 'ia' && !over;
    const iaBadge = iaTurn;
    ui.badge.textContent = over ? 'Terminada' : iaBadge ? 'Juega Iris' : 'Juegas tú';
    ui.badge.dataset.who = iaBadge ? 'ia' : 'humano';
    ui.toggle.textContent = state.control === 'ia' ? 'Tomar el control' : 'Dejar jugar a Iris';
    ui.stage.dataset.ia = iaTurn ? '1' : '0';
    if (iaTurn) {
      ui.banner.hidden = false;
      if (canAsk()) {
        // Se prepara ahora, no en el clic: el gesto caduca a los 3 s.
        pendingAsk = buildAsk(state);
        if (askPly !== state.ply) { askPly = state.ply; setAskStatus('', ''); }
        ui.bannerText.textContent = 'Le toca a Iris.';
        ui.ask.hidden = !pendingAsk;
        ui.ask.disabled = askBusy;
      } else {
        // Iris sin la ampliación del 28 de octubre (QA15–QA17): texto de siempre.
        pendingAsk = null;
        ui.bannerText.textContent = 'Escríbele a Iris en el chat: «te toca»';
        ui.ask.hidden = true;
        setAskStatus('', '');
      }
    } else {
      ui.banner.hidden = true;
      pendingAsk = null;
    }
    ui.status.textContent = statusLabel(state.status, state.control, state.side_to_play, canAsk());
    const vsIris = state.opponent === 'iris';
    const opp = OPPONENTS.find((o) => o.id === state.opponent)?.label || state.opponent;
    ui.meta.replaceChildren(
      el('div', null, `${opp} · juegas con ${state.human_side} · nivel ${state.difficulty}`),
    );
    ui.toggle.hidden = !vsIris;
    paintIris(vsIris);
    paintTaken();
    paintMoves();
    paintOver();
    syncButtons();
    // No resetear rival/color/nivel: son preferencias de «Empezar».
    refreshBoard();
  }

  /** Lo último que dijo Iris con una jugada, o que está pensando la suya. */
  function paintIris(vsIris) {
    ui.iris.hidden = !vsIris;
    if (!vsIris) return;
    const over = Boolean(state.status && state.status.over);
    const herTurn = state.control === 'ia' && state.side_to_play === 'ia' && !over;
    const thinking = herTurn && askedPly === state.ply;
    const said = [...(state.history_tail || [])].reverse().find((h) => h.by === 'ia' && h.comment);
    ui.iris.dataset.thinking = thinking ? '1' : '0';
    ui.irisText.textContent = thinking ? 'Está pensando su jugada…'
      : said ? `«${said.comment}»`
        : herTurn ? 'Le toca. Pulsa «Avisar a Iris» y te responde.'
          : over ? 'La partida terminó.' : 'Te toca a ti.';
  }

  /** Piezas que ha capturado cada bando y quién va ganando material. */
  function paintTaken() {
    const taken = capturedFrom(state.fen);
    const humanWhite = state.human_side === 'blancas';
    const rival = state.opponent === 'iris' ? 'Iris' : state.opponent === 'humano' ? (humanWhite ? 'Negras' : 'Blancas') : 'Rival';
    const row = (who, pieces, lead) => {
      const line = el('div', 'ic-taken-row');
      line.append(el('span', 'ic-taken-who', who));
      const glyphs = el('span', 'ic-taken-pieces', pieces.map((k) => PIECE_GLYPH[k]).join(''));
      glyphs.setAttribute('aria-label', pieces.length ? `${pieces.length} piezas capturadas` : 'sin capturas');
      line.append(glyphs);
      if (lead > 0) line.append(el('span', 'ic-taken-lead', `+${lead}`));
      return line;
    };
    const whiteLead = Math.max(0, taken.diff), blackLead = Math.max(0, -taken.diff);
    const you = state.opponent === 'humano' ? (humanWhite ? 'Blancas' : 'Negras') : 'Tú';
    ui.taken.replaceChildren(
      row(you, humanWhite ? taken.white : taken.black, humanWhite ? whiteLead : blackLead),
      row(rival, humanWhite ? taken.black : taken.white, humanWhite ? blackLead : whiteLead),
    );
  }

  /** Jugadas en dos columnas (notación española) y lo que comentó cada una. */
  function paintMoves() {
    ui.log.replaceChildren();
    const rows = moveRows(state.moves_san);
    if (!rows.length) {
      ui.log.append(el('div', 'ic-moves-empty', 'Sin jugadas todavía.'));
      return;
    }
    const tail = state.history_tail || [];
    const base = (Number(state.ply) || 0) - tail.length;
    const lastPly = (Number(state.ply) || 0) - 1;
    const table = el('div', 'ic-moves', null, { role: 'table', 'aria-label': 'Jugadas' });
    const who = (by) => (by === 'ia' ? 'Iris' : by === 'builtin' ? 'Rival' : 'Tú');
    for (const r of rows) {
      const line = el('div', 'ic-move-row', null, { role: 'row' });
      line.append(el('span', 'ic-move-n', `${r.n}.`));
      for (const [san, ply] of [[r.white, r.whitePly], [r.black, r.blackPly]]) {
        const cell = el('span', 'ic-move' + (ply === lastPly && san ? ' ic-move-last' : ''), spanishSan(san), { role: 'cell' });
        line.append(cell);
      }
      table.append(line);
      for (const ply of [r.whitePly, r.blackPly]) {
        const entry = ply >= base ? tail[ply - base] : null;
        if (entry && entry.comment) {
          const note = el('div', 'ic-move-note' + (entry.by === 'ia' ? ' ic-move-note-iris' : ''));
          note.append(el('b', null, who(entry.by) + ': '), document.createTextNode(entry.comment));
          table.append(note);
        }
      }
    }
    ui.log.append(table);
    ui.log.scrollTop = ui.log.scrollHeight;
  }

  /** Al terminar: resultado y revancha, hasta que la persona cierre la tarjeta. */
  function paintOver() {
    const out = resultText(state);
    if (!out) overDismissed = -1;   // al deshacer y volver a terminar, la tarjeta sale otra vez
    if (!out || overDismissed === state.game_id) { hideOver(); return; }
    ui.overTitle.textContent = out.title;
    ui.overText.textContent = out.text;
    ui.over.hidden = false;
  }

  function setAskStatus(text, kind) {
    if (!ui.askStatus) return;
    ui.askStatus.textContent = text;
    ui.askStatus.dataset.kind = kind;
  }

  // Solo se llama desde el «click» del botón: nunca desde timers, avisos ni respuestas.
  async function onAsk() {
    if (disposed || askBusy || !canAsk()) return;
    const payload = pendingAsk;
    if (!payload) return;
    askBusy = true;
    ui.ask.disabled = true;
    setAskStatus('Enviando…', 'pending');
    try {
      const result = await context.askIris(payload);
      if (disposed) return;
      const out = askOutcome(result);
      setAskStatus(out.text, out.kind);
      if (out.kind === 'sent' && state) { askedPly = state.ply; paintIris(state.opponent === 'iris'); }
    } catch (error) {
      if (disposed) return;
      const out = askErrorOutcome(error);
      setAskStatus(out.text, out.kind);
    } finally {
      askBusy = false;
      if (ui.ask) ui.ask.disabled = false;
    }
  }

  function showRestartConfirm() {
    if (!ui.restartConfirm) return;
    hideResignConfirm();
    ui.restart.hidden = true;
    ui.restartConfirm.hidden = false;
    ui.restartNo.focus();
  }
  function hideRestartConfirm() {
    if (!ui.restartConfirm) return;
    ui.restartConfirm.hidden = true;
    ui.restart.hidden = false;
  }
  function showResignConfirm() {
    if (!ui.resignConfirm) return;
    hideRestartConfirm();
    const winner = state.opponent === 'iris' ? 'Iris'
      : state.opponent === 'humano' ? (state.turn === 'w' ? 'negras' : 'blancas') : 'el rival';
    ui.resignText.textContent = state.opponent === 'humano' ? `¿Rendirse? Ganan las ${winner}.` : `¿Te rindes? Gana ${winner}.`;
    ui.resign.hidden = true;
    ui.resignConfirm.hidden = false;
    ui.resignNo.focus();
  }
  function hideResignConfirm() {
    if (!ui.resignConfirm) return;
    ui.resignConfirm.hidden = true;
    ui.resign.hidden = false;
  }
  function setNotice(text, kind) {
    if (!ui.notice) return;
    ui.notice.hidden = !text;
    ui.notice.textContent = text;
    ui.notice.dataset.kind = kind || '';
  }

  // Solo desde el clic de «Reiniciar partida» o de «Sí, reiniciar»: ese gesto
  // es el que permite avisar a Iris (caduca a los 3 s y vale una vez).
  async function doRestart() {
    if (disposed || busy) return;
    const t0 = performance.now();
    const r = await act('restart', {});
    if (disposed || !r || r.ok === false || !r.fen) return;
    selected = null;
    board?.resetCamera(state?.human_side === 'negras');
    await tellIris(r, 'Partida reiniciada.', buildRestartAsk(r), 'que empezamos de nuevo', t0);
  }

  // Igual que el reinicio: solo desde el clic de «Sí, me rindo».
  async function doResign() {
    if (disposed || busy) return;
    const t0 = performance.now();
    const r = await act('resign', {});
    if (disposed || !r || r.ok === false || !r.fen) return;
    selected = null;
    refreshBoard();
    const winner = r.status?.result === '1-0' ? 'blancas' : 'negras';
    await tellIris(r, r.opponent === 'humano' ? `Ganan las ${winner}.` : 'Te rendiste.', buildResignAsk(r), 'que te rendiste', t0);
  }

  /** Cuenta en la ventana lo que pasó y, si se juega contra Iris, se lo avisa. */
  async function tellIris(r, done, payload, what, t0) {
    let text = done;
    let kind = 'ok';
    if (r.opponent === 'iris') {
      if (!canAsk() || !payload) {
        text += ` Escríbele a Iris en el chat ${what}.`;
      } else if (askBusy || performance.now() - t0 > RESTART_ASK_WINDOW_MS) {
        text += ` No pude avisar a Iris a tiempo; escríbele en el chat ${what}.`;
        kind = 'offline';
      } else {
        askBusy = true;
        setNotice(text + ' Avisando a Iris…', 'pending');
        let out;
        try {
          out = askOutcome(await context.askIris(payload));
        } catch (error) {
          out = askErrorOutcome(error);
        } finally {
          askBusy = false;
        }
        if (disposed) return;
        text += ' ' + out.text;
        kind = out.kind;
      }
    }
    setNotice(text, kind);
  }

  function applyNavigate(nav) {
    if (!nav || disposed || !ui.root) return false;
    if (nav.action === 'new_game') {
      if (nav.opponent) { prefs.opponent = nav.opponent; ui.opponent.value = nav.opponent; }
      ui.notice.hidden = false; delete ui.notice.dataset.kind;
      ui.notice.textContent = 'Elige rival, color y nivel, y pulsa «Empezar».';
      if (ui.newPanel.hidden) togglePanel('new');
      ui.opponent.focus();
    }
    void refresh();
    return true;
  }

  function showErr(r) {
    if (disposed) return;
    ui.notice.hidden = false; delete ui.notice.dataset.kind;
    ui.notice.textContent = errorText(r?.error) + (r?.message ? ' ' + r.message : '');
  }

  function showPromo(from, to, options) {
    pendingPromo = { from, to, options };
    ui.promo.replaceChildren();
    ui.promo.append(el('div', 'ic-promo-title', '¿En qué pieza coronas?'));
    const row = el('div', 'ic-promo-row');
    const order = ['q', 'r', 'b', 'n'];
    order.forEach((id) => {
      const opt = options.find((m) => m.promo === id);
      if (!opt) return;
      const label = PROMO_OPTIONS.find((p) => p.id === id)?.label || id;
      row.append(button('ic-promo-btn', label, async () => {
        hidePromo();
        selected = null;
        await act('move', { uci: opt.uci, comment: '', by: 'humano' });
      }));
    });
    ui.promo.append(row);
    ui.promo.append(button('ic-promo-cancel', 'Cancelar', () => {
      hidePromo();
      selected = null;
      refreshBoard();
    }));
    ui.promo.hidden = false;
  }
  function hidePromo() {
    pendingPromo = null;
    ui.promo.hidden = true;
    ui.promo.replaceChildren();
  }

  async function act(action, args) {
    if (busy || disposed) return null;
    busy = true;
    try {
      const r = await call(action, args);
      if (disposed) return null;
      if (r && r.ok === false) showErr(r);
      else ui.notice.hidden = true;
      if (r && r.fen) state = r;
      else if (r && (action === 'set_style' || action === 'set_control' || action === 'export_pgn' || action === 'hint')) {
        const fresh = await call('get_state', { include_legal: true });
        if (disposed) return null;
        state = fresh;
      }
      paint();
      return r;
    } catch (err) {
      if (disposed) return null;
      ui.notice.hidden = false; delete ui.notice.dataset.kind;
      ui.notice.textContent = 'Error: ' + (err && err.message ? err.message : String(err));
      return null;
    } finally {
      busy = false;
      if (!disposed) syncButtons(); // paint() los pintó con la jugada aún en curso: se quedaban apagados
    }
  }

  // ------------------------------------------------------------ teclado
  // El tablero es un dibujo: sin esto, sin ratón no se puede mover.
  let cursorSq = '';
  function showCursor() {
    if (!state) return;
    if (!cursorSq) cursorSq = state.human_side === 'negras' ? 'e7' : 'e2';
    board?.setCursor(cursorSq);
    ui.say.textContent = `${cursorSq}, ${pieceName(state.fen, cursorSq)}`;
  }
  async function onBoardKey(e) {
    if (!state || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === 'Escape') {
      if (!selected) return;
      e.preventDefault(); e.stopPropagation();
      selected = null;
      refreshBoard();
      ui.say.textContent = 'Pieza soltada.';
      return;
    }
    const next = moveCursor(cursorSq || 'e2', e.key, state.human_side === 'negras');
    if (next) {
      e.preventDefault();
      if (cursorSq) cursorSq = next;
      showCursor();
      return;
    }
    if (e.key !== 'Enter' && e.key !== ' ') return;
    e.preventDefault();
    if (!cursorSq) { showCursor(); return; }
    board?.setCursor(cursorSq);
    const had = selected;
    await onSquare(cursorSq);
    if (disposed || !ui.say) return;
    if (pendingPromo) { ui.promo.querySelector('button')?.focus(); return; }
    ui.say.textContent = selected ? `${pieceName(state.fen, selected)} en ${selected}, elegido. Ve a la casilla de destino y pulsa Intro.`
      : had && had !== cursorSq ? ui.status.textContent : `${cursorSq}, ${pieceName(state.fen, cursorSq)}`;
  }

  async function onSquare(sq) {
    if (!state || state.status?.over || pendingPromo) return;
    // No mover piezas de Iris sin «Tomar el control» explícito.
    if (state.control === 'ia' && state.side_to_play === 'ia') {
      ui.notice.hidden = false; delete ui.notice.dataset.kind;
      ui.notice.textContent = 'Es el turno de Iris. Pulsa «Tomar el control» si quieres mover tú.';
      return;
    }
    if (!selected) {
      const mine = legalCache.some((m) => m.from === sq);
      if (mine) { selected = sq; refreshBoard(); }
      return;
    }
    if (selected === sq) { selected = null; refreshBoard(); return; }
    const options = legalCache.filter((m) => m.from === selected && m.to === sq);
    if (!options.length) {
      const mine = legalCache.some((m) => m.from === sq);
      selected = mine ? sq : null;
      refreshBoard();
      return;
    }
    if (options.length > 1 || options.some((m) => m.promo)) {
      showPromo(selected, sq, options);
      return;
    }
    const uci = options[0].uci;
    selected = null;
    await act('move', { uci, comment: '', by: 'humano' });
  }

  let readFailed = false;
  /** `quietly`: mirada de rutina; si nada cambió no se repinta ni se suelta la pieza elegida. */
  async function refresh(quietly = false) {
    if (disposed || !ui.root) return;
    const my = gen;
    try {
      const next = await call('get_state', { include_legal: true });
      if (disposed || my !== gen) return; // respuesta vieja: se descarta
      if (quietly) {
        if (busy || (!readFailed && sameGame(state, next))) return;
        selected = null;
      }
      readFailed = false;
      state = next;
      paint();
      if (!cameraReady && state) {
        board?.resetCamera(state.human_side === 'negras');
        cameraReady = true;
      }
    } catch (err) {
      if (disposed || my !== gen) return;
      readFailed = true;
      ui.notice.hidden = false; delete ui.notice.dataset.kind;
      ui.notice.textContent = 'No se pudo leer el estado.';
    }
  }
  let cameraReady = false;

  // Timers solo mientras la ventana se ve. Se mira más seguido cuando le toca a Iris;
  // en tu turno también, porque ella puede empezar otra partida desde el chat.
  let pollCount = 0;
  function syncLoops() {
    const on = visible && !disposed;
    board?.setPaused(!on);
    if (on) {
      if (!themeTimer) themeTimer = setInterval(applyTheme, 1500);
      if (!pollTimer) {
        pollTimer = setInterval(() => {
          if (disposed || busy || !visible) return;
          const hers = state && state.control === 'ia' && state.side_to_play === 'ia';
          pollCount += 1;
          if (hers) void refresh();
          else if (pollCount % 2 === 0) void refresh(true);
        }, 2500);
      }
    } else {
      if (themeTimer) clearInterval(themeTimer);
      if (pollTimer) clearInterval(pollTimer);
      themeTimer = null;
      pollTimer = null;
      gen += 1;
    }
  }

  function onAbort() { controller.dispose(); }

  const controller = {
    mount(node) {
      if (disposed || root) return;
      root = node;
      root.append(build());
      try {
        board = createBoard3D(ui.canvas, {
          onSquare: (sq) => { void onSquare(sq); },
          overlay: ui.coords,
        });
      } catch (err) {
        board = null;
        ui.notice.hidden = false; delete ui.notice.dataset.kind;
        ui.notice.textContent = 'Este entorno no puede dibujar el tablero 3D (WebGL). ' + (err && err.message ? err.message : '');
      }
      if (typeof context.call !== 'function') {
        ui.notice.hidden = false; delete ui.notice.dataset.kind;
        ui.notice.textContent = 'Esta app necesita una versión más nueva de IRIS.';
      }
      applyTheme();
      if (typeof MutationObserver === 'function') {
        mo = new MutationObserver(applyTheme);
        mo.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] });
        if (document.body) mo.observe(document.body, { attributes: true, attributeFilter: ['class', 'style'] });
      }
      visible = typeof context.isVisible === 'function' ? Boolean(context.isVisible()) : true;
      syncLoops();
      context.signal?.addEventListener?.('abort', onAbort, { once: true });
      if (pendingNav) { const nav = pendingNav; pendingNav = null; applyNavigate(nav); } else void refresh();
    },
    navigate(payload) {
      // openApp(id, datos) entrega una copia cuando la ventana termina de cargar.
      if (disposed) return false;
      const nav = parseNavigate(payload);
      if (!nav) {
        if (ui.notice) { ui.notice.hidden = false; delete ui.notice.dataset.kind; ui.notice.textContent = 'No se pudo abrir ese punto de Iris Chess.'; }
        return false;
      }
      if (!root) { pendingNav = nav; return true; }
      return applyNavigate(nav);
    },
    refresh() {
      if (disposed) return Promise.resolve();
      return refresh();
    },
    setVisibility(v) {
      // Acepta { visible } (forma de la ventana) o true/false.
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      syncLoops();
      if (visible) { applyTheme(); void refresh(); }
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      visible = false;
      gen += 1;
      if (themeTimer) clearInterval(themeTimer);
      if (pollTimer) clearInterval(pollTimer);
      themeTimer = null;
      pollTimer = null;
      if (mo) { mo.disconnect(); mo = null; }
      context.signal?.removeEventListener?.('abort', onAbort);
      if (board) { board.dispose(); board = null; }
      pendingPromo = null;
      pendingAsk = null;
      pendingNav = null;
      if (root) root.replaceChildren();
      root = null;
      for (const k of Object.keys(ui)) delete ui[k];
      state = null;
    },
    // Solo para pruebas locales (no forma parte del contrato de IRIS).
    _debug: {
      getState: () => state,
      getBoard: () => board,
      timers: () => ({ poll: !!pollTimer, theme: !!themeTimer, observer: !!mo, visible, disposed }),
      pendingAsk: () => pendingAsk,
      restartAsk: () => buildRestartAsk(state),
      openPromo() {
        showPromo('e7', 'e8', [
          { uci: 'e7e8q', from: 'e7', to: 'e8', promo: 'q' },
          { uci: 'e7e8r', from: 'e7', to: 'e8', promo: 'r' },
          { uci: 'e7e8b', from: 'e7', to: 'e8', promo: 'b' },
          { uci: 'e7e8n', from: 'e7', to: 'e8', promo: 'n' },
        ]);
      },
    },
  };
  return controller;
}
