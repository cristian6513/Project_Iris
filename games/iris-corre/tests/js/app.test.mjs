// Prueba del controlador (ventana) con un DOM falso mínimo, sin navegador.
import test from 'node:test';
import assert from 'node:assert/strict';

class N {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {}; this.style = {}; this.dataset = {}; this.textContent = ''; this.parent = null; this.disabled = false;
    const cl = new Set(); this.classList = { add: (c) => cl.add(c), remove: (c) => cl.delete(c), contains: (c) => cl.has(c) }; }
  set className(v) { this._c = v; } get className() { return this._c || ''; }
  get hidden() { return 'hidden' in this.attrs || this._hidden === true; } set hidden(v) { this._hidden = !!v; if (!v) delete this.attrs.hidden; }
  append(...k) { for (const c of k) { c.parent = this; this.children.push(c); } }
  replaceChildren(...k) { this.children = []; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] ||= []).push(f); } removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter((x) => x !== f); }
  emit(t, e = {}) { for (const f of this.listeners[t] || []) f({ preventDefault() {}, target: this, ...e }); }
  closest(sel) { for (let n = this; n; n = n.parent) if (sel === 'button' && n.tagName === 'BUTTON') return n; return null; }
  focus() { document.activeElement = this; }
  getBoundingClientRect() { return { width: 260, height: 90 }; } // como con la animación de apertura: ya no se usa
  get clientWidth() { return this.className === 'irc-stage' ? HOST.w : 0; }
  get clientHeight() { return this.className === 'irc-stage' ? Math.max(HOST.h, parseFloat(this.style.minHeight) || 0) : 0; }
  contains(n) { for (; n; n = n.parent) if (n === this) return true; return false; }
  click(detail = 1) { for (const f of this.listeners.click || []) f({ detail, target: this, preventDefault() {} }); }
  getContext() { return new Proxy({}, { get: (_, k) => (k === 'createLinearGradient' ? () => ({ addColorStop() {} }) : () => {}), set: () => true }); }
  all() { return [this, ...this.children.flatMap((c) => c.all())]; }
  find(cls) { return this.all().find((n) => n.className.split(' ').includes(cls)); }
}
const docL = {};
const HOST = { w: 840, h: 300 };
globalThis.document = { createElement: (t) => new N(t), hidden: false,
  addEventListener: (t, f) => { (docL[t] ||= []).push(f); }, removeEventListener: (t, f) => { docL[t] = (docL[t] || []).filter((x) => x !== f); } };
globalThis.getComputedStyle = () => ({ getPropertyValue: () => '', color: 'rgb(240,240,240)' });
let rafQ = [];
globalThis.requestAnimationFrame = (f) => { rafQ.push(f); return rafQ.length; };
globalThis.cancelAnimationFrame = () => {};
globalThis.devicePixelRatio = 1.5;
let now = 0; globalThis.performance = { now: () => now };
globalThis.Image = class { set src(v) { this._s = v; setTimeout(() => (v.includes('/sprites/') ? this.onload() : this.onerror()), 0); } };
const winL = {}; globalThis.addEventListener = (t, f) => { (winL[t] ||= []).push(f); }; globalThis.removeEventListener = (t, f) => { winL[t] = (winL[t] || []).filter((x) => x !== f); };

const { createApp } = await import('../../ui/main.js');
const tick = (ms = 16) => { now += ms; const q = rafQ; rafQ = []; for (const f of q) f(now); };
const flush = () => new Promise((r) => setTimeout(r, 5));

function mk(callImpl, setup) {
  const calls = [];
  const app = createApp({ call: async (a, b) => { calls.push([a, b]); return callImpl(a, b); } });
  const root = new N('div'); setup?.(root); app.mount(root);
  return { app, root, calls, key: (k, t = 'keydown') => root.emit(t, { key: k }) };
}

test('montar, empezar con Espacio, pausa por P y por perder el foco, desmontar', async () => {
  const { app, root, key } = mk(async (a) => (a === 'get_state' ? { record: 42, partidas: 1, sonido: false } : { record: 42 }));
  await flush();
  assert.equal(root.find('irc-record').find('irc-num').textContent, '00042');
  assert.ok(!root.find('irc-overlay').hidden, 'pantalla inicial visible');
  key(' '); for (let i = 0; i < 30; i++) tick();
  assert.ok(root.find('irc-overlay').hidden, 'jugando sin overlay');
  key('p'); assert.equal(root.find('irc-ov-title').textContent, 'En pausa');
  key(' '); assert.ok(root.find('irc-overlay').hidden, 'Espacio reanuda');
  for (const f of winL.blur) f(); assert.equal(root.find('irc-ov-title').textContent, 'En pausa');
  key(' '); document.hidden = true; for (const f of docL.visibilitychange) f(); document.hidden = false;
  assert.equal(root.find('irc-ov-title').textContent, 'En pausa');
  app.setVisibility({ visible: false }); app.setVisibility({ visible: true });
  app.dispose();
  assert.equal(root.children.length, 0);
  assert.equal((winL.blur || []).length, 0); assert.equal((docL.visibilitychange || []).length, 0);
});

test('perder guarda la partida; si el guardado falla se avisa y se sigue jugando', async () => {
  const { app, root, calls, key } = mk(async (a) => { if (a === 'guardar_partida') throw new Error('x'); return { record: 0, sonido: false }; });
  await flush();
  key(' ');
  for (let i = 0; i < 2000 && root.find('irc-ov-title').textContent !== '¡Te atrapó un virus!' && root.find('irc-ov-title').textContent !== '¡Nuevo récord!'; i++) tick();
  assert.match(root.find('irc-ov-title').textContent, /virus|récord/);
  await flush();
  assert.ok(calls.some(([a, b]) => a === 'guardar_partida' && Number.isInteger(b.puntos)));
  assert.match(root.find('irc-status').textContent, /No se pudo guardar/);
  key(' '); assert.notEqual(root.find('irc-overlay').hidden, true, 'bloqueo de reinicio inmediato');
  now += 600; key(' '); assert.ok(root.find('irc-overlay').hidden, 'reinicia pasado el bloqueo');
  app.dispose();
});

test('sin backend legible: aviso claro y juego disponible; sonido se alterna', async () => {
  const { app, root, calls, key } = mk(async () => { throw new Error('caído'); });
  await flush();
  assert.match(root.find('irc-status').textContent, /No se pudo leer/);
  key('m'); await flush();
  assert.ok(calls.some(([a, b]) => a === 'ajustes' && b.sonido === true));
  app.dispose();
});

test('carga todos los recursos (Iris, enemigos, jefe, chip, escudo, poderes y fondos de 4 zonas) sin aviso de error', async () => {
  const { app, root } = mk(async () => ({ record: 0, sonido: false }));
  await flush(); await flush();
  assert.equal(root.find('irc-status').textContent, '');
  app.dispose();
});

// ------------------------------------------------------------ 0.2.0: tamaño y foco
const canvasOf = (root) => root.find('irc-canvas');

test('foco: clic en Sonido y luego Espacio → salta/empieza, no reactiva el botón', async () => {
  const { app, root, key } = mk(async () => ({ record: 0, sonido: false }));
  await flush();
  const sound = root.all().find((n) => n.tagName === 'BUTTON' && /Sonido/.test(n.textContent));
  sound.focus(); sound.click(1); await flush();
  assert.equal(document.activeElement, root, 'el foco vuelve al juego');
  assert.equal(sound.textContent, 'Sonido: sí');
  key(' ');
  assert.ok(root.find('irc-overlay').hidden, 'Espacio empezó la partida');
  assert.equal(sound.textContent, 'Sonido: sí', 'sin segunda activación');
  app.dispose();
});

test('foco: activar con teclado (detail 0) deja el foco en el botón y no roba sus teclas', async () => {
  const { app, root } = mk(async () => ({ record: 0, sonido: false }));
  await flush();
  const sound = root.all().find((n) => n.tagName === 'BUTTON' && /Sonido/.test(n.textContent));
  sound.focus(); sound.click(0);
  assert.equal(document.activeElement, sound);
  sound.emit('keydown', { key: ' ', target: sound }); // burbujea en un DOM real; aquí se prueba el filtro
  root.emit('keydown', { key: ' ', target: sound });
  assert.equal(root.find('irc-ov-title').textContent, 'Iris corre', 'Espacio sobre el botón no empieza');
  root.emit('keydown', { key: ' ', target: { tagName: 'INPUT' } });
  root.emit('keydown', { key: 'p', target: { tagName: 'TEXTAREA' } });
  assert.equal(root.find('irc-ov-title').textContent, 'Iris corre', 'no roba teclas al escribir');
  app.dispose();
});

test('foco: moverse entre controles propios no pausa; salir del juego sí', async () => {
  const { app, root, key } = mk(async () => ({ record: 0 }));
  await flush();
  key(' '); tick();
  const pause = root.all().find((n) => n.tagName === 'BUTTON' && n.textContent === 'Pausa');
  pause.focus(); root.emit('focusout'); await flush();
  assert.ok(root.find('irc-overlay').hidden, 'sigue jugando con el foco en un botón propio');
  document.activeElement = new N('button'); // control del anfitrión, fuera del subárbol
  root.emit('focusout'); await flush();
  assert.equal(root.find('irc-ov-title').textContent, 'En pausa');
  root.focus(); key(' '); assert.ok(root.find('irc-overlay').hidden);
  document.activeElement = null; root.emit('focusout'); await flush();
  assert.equal(root.find('irc-ov-title').textContent, 'En pausa', 'foco al vacío (clic en zona no enfocable)');
  app.dispose();
  assert.equal((root.listeners.focusout || []).length, 0, 'sin oyentes tras desmontar');
  assert.equal((winL.resize || []).length, 0);
});

test('HUD: nivel, chips y escudo visibles', async () => {
  const { app, root } = mk(async () => ({ record: 0 }));
  await flush();
  const pills = root.all().filter((n) => (n.className || '').includes('irc-pill')).map((n) => n.textContent || n.children.map((c) => c.textContent).join(''));
  assert.equal(pills.length, 4);
  assert.deepEqual(pills.slice(0, 3), ['Nivel 1', 'Chips 0', 'Escudo en 5']);
  assert.match(pills[3], /^Reto 0\/\d+$/);
  app.dispose();
});


// ------------------------------------------------------------ 0.3.0: agacharse y reto
test('↓ y S agachan mientras se mantienen; la ayuda y el inicio lo explican', async () => {
  const { app, root, key } = mk(async () => ({ record: 0 }));
  await flush();
  assert.match(root.find('irc-help').textContent, /Agacharse: ↓ o S/);
  assert.match(root.find('irc-ov-text').textContent, /Reto de esta partida/);
  key(' '); for (let i = 0; i < 60; i++) tick();
  const g = app._debug.game;
  while (!g.grounded) tick();
  key('ArrowDown'); assert.equal(g.ducking, true);
  key('ArrowDown', 'keyup'); assert.equal(g.ducking, false);
  key('s'); assert.equal(g.ducking, true); key('s', 'keyup'); assert.equal(g.ducking, false);
  app.dispose();
});

test('táctil: la franja inferior agacha y soltar levanta; arriba salta', async () => {
  const { app, root, key } = mk(async () => ({ record: 0 }));
  await flush();
  key(' '); for (let i = 0; i < 60; i++) tick();
  const g = app._debug.game; while (!g.grounded) tick();
  const cv = root.find('irc-canvas');
  cv.getBoundingClientRect = () => ({ top: 0, bottom: 300, height: 300, left: 0, width: 840 });
  cv.emit('pointerdown', { pointerType: 'touch', pointerId: 7, clientY: 280, button: 0 });
  assert.equal(g.ducking, true); assert.equal(g.grounded, true);
  for (const f of winL.pointerup) f({ pointerId: 7 });
  assert.equal(g.ducking, false);
  cv.emit('pointerdown', { pointerType: 'touch', pointerId: 8, clientY: 60, button: 0 });
  assert.equal(g.grounded, false, 'arriba salta');
  app.dispose();
});

test('la portada no espera a los 26 dibujos: Iris y la ciudad llegan primero', async () => {
  const OldImage = globalThis.Image;
  const asked = [];
  globalThis.Image = class { set src(v) { asked.push(this); this.name = v.split('/').pop(); } };
  try {
    const { app, root } = mk(async () => ({ record: 0, partidas: 0, sonido: false }));
    const names = () => asked.map((i) => i.name);
    assert.deepEqual(names().sort(), ['chip.png', 'fondo-ciudad.png', 'fondo-suelo.png', 'iris-idle.png', 'iris-jump.png', 'iris-run.png', 'virus.png']);
    assert.equal(Boolean(root.find('irc-loading').hidden), false, 'se avisa mientras carga');
    for (const i of asked.splice(0)) i.onload();
    await flush();
    assert.equal(root.find('irc-loading').hidden, true, 'el aviso se va con lo esencial');
    assert.ok(asked.length > 10, 'el resto se pide después');
    for (const i of asked.splice(0)) i.onload();
    await flush();
    app.dispose();
  } finally { globalThis.Image = OldImage; }
});

test('un dibujo que falla una vez se pide otra vez y no quedan figuras simples', async () => {
  const OldImage = globalThis.Image; const asked = {};
  globalThis.Image = class { set src(v) { const n = v.split('/').pop(); asked[n] = (asked[n] || 0) + 1; setTimeout(() => (n === 'virus.png' && asked[n] === 1 ? this.onerror() : this.onload()), 0); } };
  try {
    const { app, root } = mk(async () => ({ record: 0, partidas: 0, sonido: false }));
    await new Promise((r) => setTimeout(r, 600));
    assert.equal(asked['virus.png'], 2);
    assert.notEqual(root.find('irc-status').textContent, 'No se cargaron todas las imágenes; se muestran figuras simples.');
    app.dispose();
  } finally { globalThis.Image = OldImage; }
});
