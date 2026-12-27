/**
 * Widget de Huerto de Iris para IRIS Inicio.
 * Contrato: createWidget(context) usa context.root, call, openApp y signal,
 * y devuelve { setVisibility(visible), configure(), dispose() }.
 * Sondea get_state cada 30 s solo mientras se ve, y redibuja solo si algo cambió.
 */
import { APP_ID, CROP_COLORS, cropName, widgetSummary } from './model.js';

const POLL_MS = 30000;

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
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
  let lastSig = '';
  let renders = 0;
  let loads = 0;
  let firstReady = 0;

  const wrap = el('div', 'hiw-root');
  const head = el('div', 'hiw-head');
  const title = el('div', 'hiw-title', 'Huerto de Iris');
  const coins = el('div', 'hiw-coins');
  head.append(title, coins);
  const cells = el('div', 'hiw-cells');
  const status = el('div', 'hiw-status', 'Cargando…');
  status.setAttribute('role', 'status');
  const meta = el('div', 'hiw-meta');
  const btn = el('button', 'hiw-open', 'Abrir huerto');
  btn.type = 'button';
  wrap.append(head, cells, status, meta, btn);
  root.append(wrap);

  function open(data) { if (!disposed) openApp?.(APP_ID, data); }
  function onOpen() { open(firstReady ? { plot: firstReady } : {}); }
  function onCell(e) {
    const b = e.target.closest?.('button[data-plot]');
    if (b) open({ plot: Number(b.dataset.plot) });
  }
  btn.addEventListener('click', onOpen);
  cells.addEventListener('click', onCell);

  function show(s) {
    const offset = Number.isFinite(s.now_ms) ? s.now_ms - Date.now() : 0;
    const w = widgetSummary(s, offset);
    firstReady = w.firstReady;
    if (w.sig === lastSig) return; // nada cambió: no se toca el DOM
    lastSig = w.sig;
    renders++;
    coins.textContent = `${w.coins} monedas`;
    const kids = w.cells.map((c) => {
      const b = el('button', 'hiw-cell');
      b.type = 'button';
      b.dataset.plot = String(c.plot);
      b.dataset.stage = c.stage;
      if (c.crop) b.style.setProperty('--hiw-crop', CROP_COLORS[c.crop]);
      const what = c.crop ? `${cropName(c.crop)}${c.ready ? ', lista' : ''}` : 'vacía';
      b.setAttribute('aria-label', `Parcela ${c.plot}: ${what}`);
      b.title = `Parcela ${c.plot}: ${what}`;
      return b;
    });
    cells.replaceChildren(...kids);
    if (w.ready) status.textContent = `${w.ready} ${w.ready === 1 ? 'lista' : 'listas'} para cosechar`;
    else if (w.growing) status.textContent = `${w.growing} creciendo`;
    else status.textContent = 'Huerto listo para sembrar';
    meta.textContent = w.nextText ? `Próxima: ${w.nextText}` : (w.empty ? `${w.empty} ${w.empty === 1 ? 'parcela vacía' : 'parcelas vacías'}` : '');
    btn.textContent = w.ready ? 'Ir a cosechar' : 'Abrir huerto';
  }

  async function load() {
    if (disposed) return;
    if (typeof call !== 'function') {
      status.textContent = 'Esta app necesita una versión más nueva de IRIS.';
      return;
    }
    const my = gen;
    loads++;
    try {
      const s = await call('get_state', {});
      if (disposed || my !== gen || !s || !Array.isArray(s.plots)) return;
      show(s);
    } catch {
      if (disposed || my !== gen) return;
      if (!lastSig) status.textContent = 'No se pudo leer el huerto';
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
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      if (visible) { void load(); schedule(); } else {
        gen += 1;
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
      cells.removeEventListener('click', onCell);
      signal?.removeEventListener?.('abort', onAbort);
      root.replaceChildren();
    },
    // Solo para pruebas locales.
    _debug: { get renders() { return renders; }, get loads() { return loads; }, timers: () => ({ polling: !!timer, visible, disposed }) },
  };
  signal?.addEventListener?.('abort', onAbort, { once: true });
  void load(); // una lectura inicial; el sondeo empieza con setVisibility(true)
  return controller;
}
