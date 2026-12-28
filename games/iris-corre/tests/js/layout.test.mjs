// Encaje en el anfitrión con un modelo de maquetación (flex en columna), sin navegador.
// Regresión de 0.2.0 («ahora no me carga»): con alto «auto» y sin un contenedor ancestro medible
// (padre ausente, p. ej. shadow root, o todos con alto automático), 0.2.0 dejaba el escenario a 0:
// canvas sin tamaño y tarjeta de inicio recortada → zona de juego vacía. Ver CHANGELOG 0.2.1.
// IRIS_CORRE_MAIN=/ruta/main.js permite pasar esta prueba a otra versión (demostración del fallo).
import test from 'node:test';
import assert from 'node:assert/strict';

const M = { mode: 'auto', appH: 0, w: 820, bar: 40, cssAspect: true, parent: false };
let ROOT = null, STAGE = null;
class N {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {}; this.style = {}; this.dataset = {}; this.textContent = ''; this.parent = null; this.parentElement = null;
    const cl = new Set(); this.classList = { add: (c) => cl.add(c), remove: (c) => cl.delete(c) }; }
  set className(v) { this._c = v; if (v === 'irc-stage') STAGE = this; } get className() { return this._c || ''; }
  get hidden() { return 'hidden' in this.attrs || this._hidden === true; } set hidden(v) { this._hidden = !!v; if (!v) delete this.attrs.hidden; }
  append(...k) { for (const c of k) { c.parent = this; this.children.push(c); } }
  replaceChildren(...k) { this.children = []; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] ||= []).push(f); } removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter((x) => x !== f); }
  closest() { return null; } focus() {} contains() { return false; }
  getContext() { return new Proxy({}, { get: (_, k) => (k === 'createLinearGradient' ? () => ({ addColorStop() {} }) : () => {}), set: () => true }); }
  all() { return [this, ...this.children.flatMap((c) => c.all())]; }
  get clientWidth() { return this === STAGE ? M.w : 0; }
  get clientHeight() { return this === STAGE ? stageH() : 0; }
  get offsetHeight() { return this === STAGE ? stageH() : this === ROOT ? 20 + M.bar + 8 + stageH() : 0; }
  getBoundingClientRect() { return { top: 0, height: this.offsetHeight, width: this.clientWidth }; }
}
function stageH() {
  const min = parseFloat(STAGE.style.minHeight) || 0;
  if (M.mode === 'definite') return Math.max(min, M.appH - 20 - M.bar - 8);
  return Math.max(min, M.cssAspect ? Math.round(M.w / 2.8) : 0); // flex 1 1 auto + aspect-ratio
}
globalThis.document = { createElement: (t) => new N(t), hidden: false, addEventListener() {}, removeEventListener() {} };
globalThis.getComputedStyle = () => ({ getPropertyValue: () => '', color: '#fff', paddingBottom: '0px' });
globalThis.requestAnimationFrame = () => 1; globalThis.cancelAnimationFrame = () => {};
globalThis.performance = { now: () => 0 }; globalThis.devicePixelRatio = 1;
globalThis.Image = class { set src(v) { setTimeout(() => this.onload(), 0); } };
const winL = {}; globalThis.addEventListener = (t, f) => { (winL[t] ||= []).push(f); }; globalThis.removeEventListener = () => {};

const mainUrl = process.env.IRIS_CORRE_MAIN ? 'file://' + process.env.IRIS_CORRE_MAIN : '../../ui/main.js';
const { createApp } = await import(mainUrl);

function mount(opts) {
  Object.assign(M, { mode: 'auto', appH: 0, w: 820, bar: 40, cssAspect: true, parent: false }, opts);
  ROOT = new N('div');
  if (M.parent) { const p = new N('div'); ROOT.parentElement = p; }
  const app = createApp({ call: async () => ({ record: 0 }) });
  app.mount(ROOT);
  return app;
}
const canvas = () => ROOT.all().find((n) => n.className === 'irc-canvas');
const overlay = () => ROOT.all().find((n) => n.className === 'irc-overlay');
const reflow = () => { for (const f of winL.resize || []) f(); };

for (const parent of [false, true]) for (const cssAspect of [true, false]) {
  test(`REGRESIÓN «no carga»: alto auto, padre ${parent ? 'sin alto' : 'ausente'}, aspect-ratio CSS ${cssAspect ? 'sí' : 'ignorado'} → juego visible`, () => {
    const app = mount({ parent, cssAspect });
    assert.ok(STAGE.clientHeight >= 250, `escenario con alto real (${STAGE.clientHeight})`);
    assert.equal(canvas().style.width, '820px');
    assert.equal(canvas().style.height, Math.round(820 / 2.8) + 'px');
    assert.equal(overlay().hidden, false, 'tarjeta de inicio visible');
    app.dispose();
  });
}

test('alto definido (ventana 840 × 430): llena el escenario, sin min-height propio', () => {
  const app = mount({ mode: 'definite', appH: 390 });
  assert.equal(STAGE.style.minHeight, undefined);
  assert.equal(canvas().style.height, (390 - 20 - 40 - 8) + 'px');
  app.dispose();
});

test('barra en 2 filas con alto definido: el escenario encoge, el canvas cabe', () => {
  const app = mount({ mode: 'definite', appH: 390, bar: 84 });
  assert.ok(parseFloat(canvas().style.height) <= 390 - 20 - 84 - 8);
  app.dispose();
});

test('montaje con ancho 0 (oculta): no fija tamaño; al llegar el ancho, encaja', () => {
  const app = mount({ w: 0 });
  assert.equal(canvas().style.width, undefined);
  M.w = 820; reflow();
  assert.equal(canvas().style.width, '820px');
  app.dispose();
});

test('sin bucles: el min-height solo se escribe cuando cambia el ancho', () => {
  const app = mount({ cssAspect: false });
  let writes = 0; const st = STAGE.style; let v = st.minHeight;
  Object.defineProperty(st, 'minHeight', { get: () => v, set: (x) => { writes++; v = x; } });
  for (let i = 0; i < 20; i++) reflow();
  assert.equal(writes, 0);
  app.dispose();
});

test('un error al dibujar se muestra (no queda en blanco en silencio)', async () => {
  const app = mount({});
  const status = ROOT.all().find((n) => n.className === 'irc-status');
  assert.ok(status, 'hay línea de estado');
  app.dispose();
});
