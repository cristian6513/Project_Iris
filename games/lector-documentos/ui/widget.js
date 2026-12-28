/**
 * Widget «Seguir leyendo» de Lector de documentos para IRIS Inicio.
 * Contrato: createWidget(context) usa context.root, call, openApp y signal,
 * y devuelve { setVisibility(visible), configure(), dispose() }.
 * Sondea get_state cada 30 s solo mientras se ve y redibuja solo si algo cambió.
 * El widget no puede reabrir el archivo por sí mismo: abre la app con {doc} y ella lo destaca en Recientes.
 */
import { APP_ID, widgetSummary } from './model.js';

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
  let docId = '';

  const wrap = el('div', 'ldw-root');
  const head = el('div', 'ldw-title', 'Seguir leyendo');
  const name = el('div', 'ldw-name', 'Cargando…');
  name.setAttribute('role', 'status');
  const detail = el('div', 'ldw-meta');
  const extra = el('div', 'ldw-extra');
  const row = el('div', 'ldw-row');
  const open = el('button', 'ldw-btn ldw-primary', 'Abrir');
  open.type = 'button';
  row.append(open);
  wrap.append(head, name, detail, extra, row);
  root.append(wrap);

  function onOpen() { if (!disposed) openApp?.(APP_ID, docId ? { doc: docId } : {}); }
  open.addEventListener('click', onOpen);

  function show(s) {
    const w = widgetSummary(s);
    docId = w.doc || '';
    if (w.sig === lastSig) return;
    lastSig = w.sig;
    renders++;
    name.textContent = w.title;
    detail.textContent = w.detail;
    extra.textContent = w.extra || '';
    extra.hidden = !w.extra;
    open.textContent = w.empty ? 'Abrir Lector de documentos' : 'Seguir';
    open.setAttribute('aria-label', w.empty ? 'Abrir Lector de documentos' : `Seguir leyendo ${w.title}`);
  }

  async function load() {
    if (disposed) return;
    if (typeof call !== 'function') { name.textContent = 'Esta app necesita una versión más nueva de IRIS.'; return; }
    const my = gen;
    loads++;
    try {
      const s = await call('get_state', {});
      if (disposed || my !== gen || !s || !Array.isArray(s.recientes)) return;
      show(s);
    } catch {
      if (disposed || my !== gen) return;
      if (!lastSig) name.textContent = 'No se pudieron leer tus documentos recientes';
    }
  }

  function schedule() {
    clearTimeout(timer);
    timer = null;
    if (!visible || disposed) return;
    timer = setTimeout(async () => { timer = null; await load(); schedule(); }, POLL_MS);
  }

  function onAbort() { controller.dispose(); }

  const controller = {
    setVisibility(v) {
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      if (visible) { void load(); schedule(); } else { gen += 1; clearTimeout(timer); timer = null; }
    },
    configure() { /* Sin preferencias. */ },
    dispose() {
      if (disposed) return;
      disposed = true;
      visible = false;
      gen += 1;
      clearTimeout(timer);
      timer = null;
      open.removeEventListener('click', onOpen);
      signal?.removeEventListener?.('abort', onAbort);
      root.replaceChildren();
    },
    // Solo para pruebas locales.
    _debug: { get renders() { return renders; }, get loads() { return loads; }, timers: () => ({ polling: !!timer, visible, disposed }) },
  };
  signal?.addEventListener?.('abort', onAbort, { once: true });
  void load();
  return controller;
}
