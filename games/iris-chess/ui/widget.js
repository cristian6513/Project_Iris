/**
 * Widget compacto de Iris Chess.
 * Contrato de IRIS OS: createWidget(context) toma el contenedor de context.root
 * y devuelve { setVisibility(visible), configure(), dispose() }.
 * Sondea get_state cada 8 s solo mientras el widget se ve; dispose() lo para todo.
 */
import { APP_ID, spanishSan } from './model.js';

const POLL_MS = 8000;

function el(tag, cls, text) {
  const n = document.createElement(tag);
  n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

export function createWidget(context = {}) {
  const { root, call, openApp, signal } = context;
  if (!root) throw new Error('createWidget necesita context.root');
  let visible = false;
  let disposed = false;
  let timer = null;
  let gen = 0;

  const wrap = el('div', 'icw-root');
  const title = el('div', 'icw-title', 'Iris Chess');
  const status = el('div', 'icw-status', '…');
  status.setAttribute('role', 'status');
  const meta = el('div', 'icw-meta');
  const btn = el('button', 'icw-open', 'Abrir');
  btn.type = 'button';
  function onOpen() { if (!disposed) openApp?.(APP_ID, { view: 'game' }); }
  btn.addEventListener('click', onOpen);
  wrap.append(title, status, meta, btn);
  root.append(wrap);

  function show(s) {
    const over = s.status?.over;
    if (over) {
      status.textContent = { mate: 'Jaque mate', rendicion: 'Rendición' }[s.status.reason] || 'Tablas';
    } else if (s.side_to_play === 'ia') {
      status.textContent = 'Le toca a Iris';
    } else if (s.side_to_play === 'builtin') {
      status.textContent = 'Mueve el rival';
    } else {
      status.textContent = s.turn === 'w' ? 'Turno de las blancas' : 'Turno de las negras';
    }
    const san = (s.moves_san || '').trim().split(/\s+/).filter(Boolean);
    const last = san.length ? spanishSan(san[san.length - 1]) : '—';
    meta.textContent = `Jugada ${s.ply || 0} · ${last}`;
  }

  async function load() {
    if (disposed) return;
    if (typeof call !== 'function') {
      status.textContent = 'Esta app necesita una versión más nueva de IRIS.';
      meta.textContent = '';
      return;
    }
    const my = gen;
    try {
      const s = await call('get_state', { include_legal: false });
      if (disposed || my !== gen || !s) return;
      show(s);
    } catch {
      if (disposed || my !== gen) return;
      status.textContent = 'Sin partida';
      meta.textContent = '';
    }
  }

  function schedule() {
    clearTimeout(timer);
    timer = null;
    if (!visible || disposed) return;
    timer = setTimeout(async () => {
      timer = null;
      await load();
      schedule();
    }, POLL_MS);
  }

  function onAbort() { controller.dispose(); }

  const controller = {
    setVisibility(v) {
      // Acepta true/false o { visible }.
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      if (visible) {
        void load();
        schedule();
      } else {
        gen += 1; // lo que esté en vuelo se ignora
        clearTimeout(timer);
        timer = null;
      }
    },
    configure() { /* Sin preferencias. */ },
    dispose() {
      if (disposed) return;
      disposed = true;
      visible = false;
      gen += 1;
      clearTimeout(timer);
      timer = null;
      btn.removeEventListener('click', onOpen);
      signal?.removeEventListener?.('abort', onAbort);
      root.replaceChildren();
    },
    // Solo para pruebas locales.
    _debug: { timers: () => ({ polling: !!timer, visible, disposed }) },
  };
  signal?.addEventListener?.('abort', onAbort, { once: true });
  void load(); // una lectura inicial; el sondeo empieza con setVisibility(true)
  return controller;
}
