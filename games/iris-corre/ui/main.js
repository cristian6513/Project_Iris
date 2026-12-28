/**
 * Iris corre 0.4.4 — ventana principal (IRIS SDK 2).
 * Minijuego sin conexión: Iris corre, salta y se agacha ante los virus; zonas, poderes y jefe. Todo se dibuja en un canvas;
 * el récord y el sonido se guardan con el backend (context.call) en data_dir.
 * Sin askIris, sin red, sin recursos de terceros. Textos con textContent.
 */
import * as G from './game.js';
import { SPRITES, CELL, BG, ICONS, ZONES, ZONE_K, frameAt, cellOf } from './sprites.js';
import { themeFromTokens } from './theme.js';
import { createSound } from './sound.js';
import { drawBossEffects } from './boss_fx.js';

const LOCK_MS = 450;
const JUMP_KEYS = new Set([' ', 'Spacebar', 'ArrowUp', 'w', 'W']);
const DUCK_KEYS = new Set(['ArrowDown', 's', 'S']);
const FADE_MS = 1200;      // fundido entre zonas
const TOAST_MS = 1900;

function el(tag, props = {}, kids = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null) continue;
    if (k === 'text') n.textContent = v;
    else if (k === 'class') n.className = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const c of kids) n.append(c);
  return n;
}

/** Lo justo para ver a Iris en la ciudad; el resto llega mientras se lee la tarjeta de inicio. */
const FIRST = ['city', 'floor', 'idle', 'run', 'jump', 'virus', 'chip'];

const RETRY_MS = [300, 1200];
/** Carga los dibujos: primero los de la portada. `onImage` avisa con cada uno que llega. */
function loadSprites(onImage = () => {}) {
  const out = {};
  const all = [...Object.entries(SPRITES), ['city', BG.city], ['floor', BG.floor],
    ...Object.entries(ICONS).map(([k, v]) => ['pu-' + k, v])];
  for (const z of ZONES) for (const L of z.layers) if (!all.some(([, s]) => s.file === L.file)) all.push([L.file, L]);
  const load = ([name, s]) => new Promise((resolve) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => {
      out[name] = img;
      // Las capas de zona se buscan por nombre de archivo (la ciudad comparte con city/floor).
      if (name === 'city' || name === 'floor') out[BG[name].file] = img;
      onImage(out);
      resolve(true);
    };
    // Con el equipo cargado, IRIS puede rechazar un archivo suelto (503): se pide otra vez.
    const src = new URL(`./sprites/${s.file}`, import.meta.url).href;
    let tries = 0;
    img.onerror = () => { if (++tries > RETRY_MS.length) resolve(false); else setTimeout(() => { img.src = src; }, RETRY_MS[tries - 1]); };
    img.src = src;
  });
  const isFirst = ([name]) => FIRST.includes(name);
  const first = Promise.all(all.filter(isFirst).map(load));
  const done = first.then((a) => Promise.all(all.filter((s) => !isFirst(s)).map(load))
    .then((b) => ({ imgs: out, ok: [...a, ...b].every(Boolean), count: all.length })));
  return { first, done };
}

export function createApp(context = {}) {
  let root = null, canvas = null, ctx = null, ui = {};
  let hudEvents = false, paintedScore = -1;
  let reported = false;
  let disposed = false, visible = true, raf = 0, last = 0, animClock = 0, lastAnim = '';
  let sprites = { imgs: {}, ok: false };
  let soundOn = false, soundRevision = 0, soundQueue = Promise.resolve();
  const sound = createSound(() => setStatus('No se pudo reproducir la música. Los efectos siguen disponibles.'));
  let scale = 1, dpr = 1, ro = null, pendingResize = true;
  // 0.3.0: zona mostrada y fundido, avisos en pantalla, entrada táctil para agacharse.
  let zoneShown = 0, zoneFrom = -1, fadeStart = 0;
  let toasts = [], bossImpact = -Infinity;
  let canvasPointer = null, touchDuckId = null, swipe = null;
  let debugHit = false;
  const FLOOR_STAGE_H = 140;
  const STAGE_RATIO = 2.8;
  const SHIELD_ABOVE = 112; // centro del icono de escudo sobre los pies: encima del pelo // por debajo (y < ancho/3,2) se considera que el anfitrión no dio alto
  const motion = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)');
  let reduceMotion = false;
  const game = G.createGame({});
  const canCall = () => typeof context.call === 'function';

  // ------------------------------------------------------------ datos
  async function call(action, args) {
    if (!canCall()) throw new Error('sin backend');
    return context.call(action, args);
  }
  async function loadState() {
    try {
      const st = await call('get_state', {});
      if (disposed) return;
      game.best = Math.max(game.best, G.sanitizeBest(st?.record));
      if (soundRevision === 0) {
        soundOn = st?.sonido === true;
        syncMusic();
      }
      setStatus('');
    } catch {
      if (!disposed) setStatus('No se pudo leer el récord guardado. Puedes jugar igual; se intentará guardar al terminar.');
    }
    paintHud();
  }
  async function saveRun(puntos) {
    try {
      const st = await call('guardar_partida', { puntos });
      if (disposed) return;
      game.best = Math.max(game.best, G.sanitizeBest(st?.record));
      setStatus('');
    } catch {
      if (!disposed) setStatus('No se pudo guardar el récord en este equipo. Se mantiene mientras la app siga abierta.');
    }
    paintHud();
  }
  function syncMusic(reset = false) {
    sound.setMusic(soundOn && visible && !document.hidden && game.state === 'running', reset);
  }
  function toggleSound() {
    const revision = ++soundRevision;
    const enabled = soundOn = !soundOn;
    if (!enabled) sound.silenceEffects();
    syncMusic();
    paintHud();
    soundQueue = soundQueue.then(() => call('ajustes', { sonido: enabled })).catch(() => {
      if (!disposed && revision === soundRevision) setStatus('No se pudo guardar el ajuste de sonido.');
    });
  }

  // ------------------------------------------------------------ interfaz
  function setStatus(t) { if (ui.status) { ui.status.textContent = t; ui.status.hidden = !t; } }
  function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
  function paintHud() {
    if (!ui.score) return;
    paintedScore = game.score;
    setText(ui.score, String(game.score).padStart(5, '0'));
    setText(ui.best, String(game.best).padStart(5, '0'));
    setText(ui.zone, G.ZONE.names[game.zone]);
    setText(ui.level, `Nivel ${game.level + 1}${game.level === G.LEVELS.length - 1 ? ' (máx.)' : ''}`);
    setText(ui.chips, `Chips ${game.chipCount}`);
    const reserve = G.CHIP.every - game.toShield;
    setText(ui.shieldText, game.shield ? (reserve ? 'Escudo +' + reserve : 'Escudo listo') : `Escudo en ${game.toShield}`);
    ui.shield.title = game.shield ? `Escudo listo · ${G.CHIP.every - game.toShield} chips de reserva` : 'Recoge chips para cargar el escudo';
    ui.shield.dataset.on = game.shield ? '1' : '0';
    const r = game.reto;
    setText(ui.reto, r.done ? 'Reto ✓' : `Reto ${r.n}/${r.goal}`);
    ui.reto.title = `Reto de esta partida: ${r.text} (+${r.bonus} puntos)${r.done ? ' — cumplido' : ''}`;
    ui.reto.dataset.on = r.done ? '1' : '0';
    const soundPressed = soundOn ? 'true' : 'false';
    if (ui.sound.getAttribute('aria-pressed') !== soundPressed) ui.sound.setAttribute('aria-pressed', soundPressed);
    setText(ui.sound, soundOn ? 'Sonido: sí' : 'Sonido: no');
    const running = game.state === 'running';
    setText(ui.pause, game.state === 'paused' ? 'Seguir' : 'Pausa');
    ui.pause.disabled = !(running || game.state === 'paused');
    ui.jump.disabled = ui.duck.disabled = !running;
    paintBossHud(running);
    if (root.dataset.gameState === game.state) return;
    const focusOverlay = ui.overlay.contains(document.activeElement);
    root.dataset.gameState = game.state;
    const msg = {
      ready: ['Iris corre', `Reto de esta partida · ${r.text} (+${r.bonus} pts)`, 'Jugar'],
      paused: ['En pausa', r.done ? 'Reto cumplido' : `${r.text} · ${r.n}/${r.goal}`, 'Continuar'],
      over: [game.newBest ? '¡Nuevo récord!' : '¡Te atrapó un virus!',
        `${game.score} puntos · ${game.chipCount} chips${game.bossN ? ` · Jefes: ${game.bossN}` : ''}${r.done ? ' · Reto cumplido' : ''}`, 'Reintentar'],
    }[game.state];
    ui.overlay.hidden = !msg;
    if (msg) {
      setText(ui.ovTitle, msg[0]);
      setText(ui.ovText, msg[1]);
      setText(ui.primary, msg[2]);
    }
    if (running && focusOverlay) root.focus({ preventScroll: true });
  }
  function paintBossHud(running) {
    const b = game.boss;
    ui.bossHud.hidden = !b || !running;
    if (ui.bossHud.hidden) return;
    setText(ui.bossLabel, `Jefe virus · ${b.hp}/${G.BOSS.health}`);
    ui.bossHealth.forEach((cell, i) => { cell.dataset.on = i < b.hp ? '1' : '0'; });
    const play = G.BOSS_MOVES[b.move];
    const hint = b.phase === 'in' ? 'Atrapa 3 núcleos para derrotarlo'
      : b.phase === 'out' ? '¡Virus derrotado!'
      : b.stage === 'return' ? '◆ Núcleo devuelto'
      : play?.core ? '◆ Núcleo · ' + play.cue
      : '⚠ ' + play.cue;
    setText(ui.bossCue, hint);
    ui.bossCue.dataset.mode = b.phase === 'fight' ? (play?.core ? 'core' : b.move) : '';
  }
  function applyTheme() {
    if (!root) return;
    const cs = getComputedStyle(root);
    const th = themeFromTokens(cs.getPropertyValue('--os-panel').trim(), cs.getPropertyValue('--os-text').trim() || cs.color);
    root.dataset.theme = th.dark ? 'dark' : 'light';
    reduceMotion = Boolean(motion?.matches || root.closest?.('[data-reduced-motion="true"], [data-iris-reduced-motion="true"]'));
    draw();
    ensureLoop();
  }
  /**
   * Tamaño del juego. Se mide el escenario con clientWidth/clientHeight (tamaño de maquetación:
   * no cambia con las transformaciones de la animación de apertura de la ventana) y el canvas
   * está fuera del flujo, así que su tamaño nunca decide el del escenario.
   * Si el anfitrión no da alto definido (el escenario queda casi a 0), se pide un alto
   * proporcional al ancho en lugar de encoger el juego.
   */
  function resize() {
    if (!canvas || !ui.stage) return;
    const w = ui.stage.clientWidth;
    let h = ui.stage.clientHeight;
    // El CSS da al escenario aspect-ratio 2.8 / 1: si el anfitrión no da alto, el alto sale del
    // ancho. Por si un navegador lo ignora, aquí se aplica la misma regla (nunca alto 0 con ancho).
    if (w > 1 && h < FLOOR_STAGE_H) {
      h = Math.round(w / STAGE_RATIO);
      if (ui.stage.style.minHeight !== h + 'px') ui.stage.style.minHeight = h + 'px'; // solo el escenario, una vez por ancho
    }
    const L = G.layout(w, h);
    if (!L) { pendingResize = true; return; } // aún sin tamaño (ventana oculta o montándose)
    pendingResize = false;
    scale = L.scale;
    G.setView(game, L.viewW);
    dpr = Math.min(3, Math.max(1, globalThis.devicePixelRatio || 1));
    canvas.style.width = L.cssW + 'px'; canvas.style.height = L.cssH + 'px';
    const bw = Math.max(1, Math.round(L.cssW * dpr)), bh = Math.max(1, Math.round(L.cssH * dpr));
    if (canvas.width !== bw) canvas.width = bw;
    if (canvas.height !== bh) canvas.height = bh;
    draw();
  }

  // ------------------------------------------------------------ entrada
  function doPress() {
    if (!visible || document.hidden) return;
    const now = performance.now();
    const before = game.state;
    if (pendingResize) resize();
    const r = G.press(game, now, LOCK_MS);
    if (r === 'restart' || r === 'start') { animClock = 0; zoneShown = game.zone; zoneFrom = -1; toasts = []; bossImpact = -Infinity; }
    if (before !== game.state) {
      syncMusic(r !== 'resume');
      paintHud();
    }
    flushEvents();
    ensureLoop();
  }
  /** Tras un clic o toque en un botón propio, el foco vuelve al juego (Espacio = saltar).
   *  Con teclado (detail === 0) el foco se queda en el botón: Enter/Espacio lo siguen activando. */
  function backToGame(e) { if (e && e.detail > 0) root?.focus({ preventScroll: true }); }
  function isTyping(t) {
    const tag = t?.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t?.isContentEditable === true;
  }
  function onFocusOut() {
    // Se decide después: el foco puede ir a un botón propio (sigue) o fuera del juego (pausa).
    setTimeout(() => {
      if (disposed || !root) return;
      const a = document.activeElement;
      if (!a || !root.contains(a)) autoPause();
    }, 0);
  }
  function onKey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
    if (e.target?.closest?.('button')) return; // los botones usan su propia tecla
    if (JUMP_KEYS.has(e.key)) {
      e.preventDefault();
      if (!e.repeat) doPress();
    } else if (DUCK_KEYS.has(e.key)) {
      e.preventDefault();
      if (!e.repeat && G.duck(game, true)) flushEvents();
    } else if (e.key === 'p' || e.key === 'P' || e.key === 'Escape') {
      e.preventDefault(); if (!e.repeat) togglePause();
    } else if (e.key === 'm' || e.key === 'M') {
      if (!e.repeat) toggleSound();
    }
  }
  function onKeyUp(e) { if (JUMP_KEYS.has(e.key)) G.release(game); else if (DUCK_KEYS.has(e.key)) G.duck(game, false); }
  /** Táctil: la franja inferior (30 %) agacha mientras se mantiene; deslizar hacia abajo también. */
  function inDuckZone(e) {
    if (e.pointerType !== 'touch' || !canvas?.getBoundingClientRect) return false;
    const r = canvas.getBoundingClientRect();
    return r.height > 0 && e.clientY >= r.top + r.height * 0.7 && e.clientY <= r.bottom + 4;
  }
  function onPointerDown(e) {
    if (e.button > 0 || canvasPointer !== null || !visible) return;
    e.preventDefault(); root.focus({ preventScroll: true });
    canvasPointer = e.pointerId;
    e.currentTarget?.setPointerCapture?.(e.pointerId);
    if (e.pointerType === 'touch') root.dataset.touch = 'true';
    if (game.state === 'running' && inDuckZone(e)) { touchDuckId = e.pointerId; G.duck(game, true); flushEvents(); return; }
    swipe = e.pointerType === 'touch' ? { id: e.pointerId, y: e.clientY, t: performance.now() } : null;
    doPress();
  }
  function onPointerMove(e) {
    if (!swipe || e.pointerId !== swipe.id || game.state !== 'running') return;
    if (e.clientY - swipe.y > 28 && performance.now() - swipe.t < 450) {
      G.release(game); G.duck(game, true); touchDuckId = e.pointerId; swipe = null; flushEvents();
    }
  }
  function onPointerUp(e) {
    if (canvasPointer == null || e.pointerId !== canvasPointer) return;
    G.release(game);
    if (touchDuckId === canvasPointer) G.duck(game, false);
    clearPointer();
  }
  function clearPointer() { canvasPointer = touchDuckId = swipe = null; }
  function bindTouchControl(button, press, release) {
    let pointer = null;
    button.addEventListener('pointerdown', (e) => {
      if (pointer !== null || e.button !== 0 || game.state !== 'running') return;
      e.preventDefault();
      root.focus({ preventScroll: true });
      pointer = e.pointerId;
      button.setPointerCapture(pointer);
      press();
    });
    const finish = (e) => {
      if (e.pointerId !== pointer) return;
      pointer = null;
      release();
    };
    for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) button.addEventListener(event, finish);
    button.addEventListener('click', (e) => {
      if (e.detail === 0 && game.state === 'running') { press(); release(); }
    });
  }
  function togglePause() {
    if (game.state === 'running') autoPause();
    else if (game.state === 'paused') doPress();
  }
  function autoPause() {
    if (!G.pause(game)) return;
    clearPointer();
    sound.silenceEffects();
    syncMusic();
    paintHud();
    draw();
  }
  function onDocVis() {
    if (document.hidden) {
      autoPause();
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
    } else ensureLoop();
  }

  function toast(text, color = '#ffffff') {
    toasts.push({ text, color, t0: performance.now() });
    if (toasts.length > 3) toasts.shift();
  }
  function flushEvents() {
    for (const ev of game.events.splice(0)) {
      if (ev === 'chip' || ev === 'shield' || ev === 'shieldBreak' || ev === 'reto' || ev.startsWith('pu:') || ev.startsWith('boss') || ev === 'shot') hudEvents = true;
      if (ev === 'zone') { zoneFrom = zoneShown; zoneShown = game.zone; fadeStart = performance.now(); toast(`Zona: ${G.ZONE.names[game.zone]}`, '#2ee6f0'); }
      else if (ev === 'bossMiss') toast('El núcleo escapó. Viene otro intento.', '#71f5f0');
      else if (ev === 'bossHit') {
        bossImpact = game.t;
        toast('¡Impacto en el jefe!', '#71f5f0');
      }
      else if (ev === 'bossWin') toast(`¡Jefe superado! +${G.BOSS.bonus}`, '#ffd166');
      else if (ev === 'reto') toast(`¡Reto cumplido! +${game.reto.bonus}`, '#ffd166');
      else if (ev.startsWith('pu:')) toast(G.POWER.names[ev.slice(3)] || 'Poder', ICONS[ev.slice(3)]?.glow || '#2ee6f0');
      if (!soundOn) continue;
      if (ev === 'chip') sound.chip();
      else if (ev === 'shield') sound.best();
      else if (ev === 'shieldBreak') sound.hit();
      else if (ev === 'jump') sound.jump();
      else if (ev === 'jump2') sound.jump2();
      else if (ev === 'duck') sound.duck();
      else if (ev.startsWith('pu:')) sound.power();
      else if (ev === 'boss') sound.boss();
      else if (ev === 'shot') sound.shot(game.boss?.move === 'laser');
      else if (ev === 'bossCore') sound.core();
      else if (ev === 'bossHit') sound.bossImpact();
      else if (ev === 'bossWin' || ev === 'reto') sound.win();
      else if (ev === 'hit') game.newBest ? sound.best() : sound.hit();
    }
  }

  // ------------------------------------------------------------ bucle
  function ensureLoop() {
    if (!raf && visible && !disposed && !document.hidden) { last = performance.now(); raf = requestAnimationFrame(frame); }
  }
  function report(where, err) {
    if (reported) return;
    reported = true;
    setStatus(`Error interno en ${where}: ${err && err.name ? err.name : 'Error'}${err && err.message ? ' — ' + String(err.message).slice(0, 160) : ''}`);
    try { console.error('[iris-corre]', where, err); } catch { /* nada */ }
  }
  function frame(now) {
    try { frameInner(now); } catch (err) { raf = 0; report('dibujo', err); }
  }
  function frameInner(now) {
    raf = 0;
    if (disposed || !visible || document.hidden) return;
    const dt = Math.min(0.1, Math.max(0, (now - last) / 1000));
    last = now;
    const was = game.state;
    G.update(game, dt, now);
    const anim = G.animFor(game);
    if (anim !== lastAnim) { lastAnim = anim; animClock = 0; } else animClock += dt * 1000;
    flushEvents();
    if (was === 'running' && game.state === 'over') {
      clearPointer();
      syncMusic();
      paintHud();
      saveRun(game.score);
    }
    if (game.state === 'running' && (hudEvents || game.score !== paintedScore)) paintHud();
    hudEvents = false;
    draw();
    // Animación suave también en reposo (respiración de Iris), salvo con «reducir movimiento».
    if (game.state === 'running' || (!reduceMotion && game.state !== 'paused')) raf = requestAnimationFrame(frame);
  }

  // ------------------------------------------------------------ dibujo
  function draw() {
    if (!ctx) return;
    const now = performance.now();
    ctx.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.globalAlpha = 1;
    backgrounds(now);
    if (game.slow < 0.999) { ctx.fillStyle = `rgba(46,230,240,${(0.1 * (1 - game.slow) / (1 - G.POWER.slow)).toFixed(3)})`; ctx.fillRect(0, 0, game.viewW, G.WORLD.h); }
    boss(now);
    drawBossEffects(ctx, game, game.t - bossImpact, reduceMotion, sheet);
    for (const c of game.chips) chip(c);
    for (const it of game.items) powerItem(it, now);
    for (const v of game.viruses) obstacle(v, now);
    iris(now);
    if (debugHit) hitDebug();
    hudPowers(now);
    drawToasts(now);
    drawHudShield();
  }
  // ---------------------------------------------------------------- fondos y zonas
  function zoneReady(i) { return ZONES[i] && ZONES[i].layers.every((L) => sprites.imgs[L.file]); }
  function drawZone(i, alpha) {
    if (!zoneReady(i)) { if (i !== 0 && zoneReady(0)) return drawZone(0, alpha); ctx.globalAlpha = alpha; fallbackBackground(); ctx.globalAlpha = 1; return; }
    ctx.globalAlpha = alpha;
    for (const L of ZONES[i].layers) layer(sprites.imgs[L.file], L, game.dist * L.speed);
    ctx.globalAlpha = 1;
  }
  /** Zona actual; al cambiar, la nueva aparece con un fundido sobre la anterior. */
  function backgrounds(now) {
    ctx.imageSmoothingEnabled = true;
    const t = reduceMotion ? 1 : Math.min(1, (now - fadeStart) / FADE_MS);
    if (zoneFrom >= 0 && t < 1) { drawZone(zoneFrom, 1); drawZone(zoneShown, t); }
    else { zoneFrom = -1; drawZone(zoneShown, 1); }
    ctx.imageSmoothingEnabled = false;
  }
  function layer(img, L, offset) {
    const ww = L.w / ZONE_K, h = L.h / ZONE_K;
    let x = -(((offset % ww) + ww) % ww);
    // +0.5 de solape evita una línea fina entre copias al escalar.
    for (; x < game.viewW; x += ww) ctx.drawImage(img, 0, 0, L.w, L.h, x, L.y, ww + 0.5, h);
  }
  function fallbackBackground() {
    const { h, ground } = G.WORLD; const w = game.viewW;
    const sky = ctx.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, '#0d0a1f'); sky.addColorStop(1, '#2a1245');
    ctx.fillStyle = sky; ctx.fillRect(0, 0, w, h);
    city(game.dist * 0.4, '#341c5c', 50, 95, 23, '#2ee6f0');
    ctx.fillStyle = '#120c26'; ctx.fillRect(0, ground, w, h - ground);
    ctx.fillStyle = '#ff3fd2'; ctx.fillRect(0, ground, w, 2);
  }
  function city(offset, color, minH, maxH, seed, windows) {
    const { ground } = G.WORLD; const w = game.viewW;
    const bw = 46, span = bw * 24;
    const o = offset % span;
    for (let i = 0; i < 26; i++) {
      const x = i * bw - o;
      const k = (i % 24) * 9301 + seed * 49297;
      const hh = minH + ((k % 233280) / 233280) * (maxH - minH);
      for (const xx of [x, x + span]) {
        if (xx > w || xx + bw < 0) continue;
        ctx.fillStyle = color; ctx.fillRect(Math.round(xx), ground - hh, bw - 6, hh);
        if (windows) {
          ctx.fillStyle = (i % 3) ? 'rgba(46,230,240,0.35)' : 'rgba(255,63,210,0.35)';
          for (let y = ground - hh + 8; y < ground - 10; y += 14) ctx.fillRect(Math.round(xx) + 8, y, 4, 4), ctx.fillRect(Math.round(xx) + 24, y, 4, 4);
        }
      }
    }
  }
  // ---------------------------------------------------------------- sprites
  /** Dibuja el cuadro actual de una tira centrado en (x, y) con ancho w (alto según la celda). */
  function sheet(name, x, y, w, t, alpha = 1) {
    const img = sprites.imgs[name]; if (!img) return false;
    const c = cellOf(name), h = w * c.h / c.w;
    const f = reduceMotion ? 0 : frameAt(name, t);
    if (alpha !== 1) ctx.globalAlpha = alpha;
    ctx.drawImage(img, f * c.w, 0, c.w, c.h, Math.round(x - w / 2), Math.round(y - h / 2), Math.round(w), Math.round(h));
    if (alpha !== 1) ctx.globalAlpha = 1;
    return true;
  }
  function dot(x, y, r, fill, core) {
    ctx.fillStyle = fill; ctx.beginPath(); ctx.arc(x, y, r + 4, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = core; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }
  function obstacle(v, now) {
    const c = G.obstacleCircle(v), t = now + (v.phase || 0) * 300;
    switch (v.type) {
      case 'volador': {
        const d = G.FLYER.draw;
        // El cuerpo (núcleo) está a la izquierda del dibujo; el ala, a la derecha.
        if (!sheet('volador', c.x + d * 0.12, c.y - d * 0.04, d, t)) dot(c.x, c.y, c.r, '#ff3fd2', '#4a148c');
        return;
      }
      case 'saltarin': {
        const hop = G.jellyHop(v), w = G.JELLY.draw, h = w * cellOf('saltarin').h / cellOf('saltarin').w;
        const sh = Math.max(0.35, 1 - hop / (G.JELLY.hop * 1.4));
        ctx.fillStyle = 'rgba(0,0,0,0.35)'; ctx.beginPath(); ctx.ellipse(c.x, G.WORLD.ground - 2, 22 * sh, 4 * sh, 0, 0, Math.PI * 2); ctx.fill();
        const bottom = c.y + G.JELLY.lift + 3;
        if (!sheet('saltarin', c.x, bottom - h / 2, w, t)) dot(c.x, c.y, c.r, '#ff3fd2', '#7b1fa2');
        return;
      }
      case 'dron': {
        const d = v.x - G.IRIS.x;
        if (d > G.DRONE.to && d < G.DRONE.from + 160) {
          // Aviso: rayo de escaneo hacia el punto donde terminará la picada (bajo = saltar, medio = agacharse).
          const tx = G.IRIS.x + G.DRONE.to * (v.k || 1), ty = G.WORLD.ground - (v.mode === 'medio' ? G.DRONE.mid : G.DRONE.low);
          const a = reduceMotion ? 0.78 : 0.55 + 0.3 * Math.sin(now / 70);
          ctx.strokeStyle = `rgba(255,70,100,${a.toFixed(3)})`; ctx.lineWidth = 2; ctx.setLineDash([6, 4]);
          ctx.beginPath(); ctx.moveTo(c.x - 12, c.y + 4); ctx.lineTo(tx, ty); ctx.stroke(); ctx.setLineDash([]);
          const rr = reduceMotion ? 7 : 5 + 3 * (0.5 + 0.5 * Math.sin(now / 90));
          ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(tx, ty, rr, 0, Math.PI * 2); ctx.stroke();
          ctx.fillStyle = `rgba(255,70,100,${Math.min(1, a + 0.2).toFixed(3)})`; ctx.beginPath(); ctx.arc(tx, ty, 2.5, 0, Math.PI * 2); ctx.fill();
        }
        if (!sheet('dron', c.x + 4, c.y - 4, G.DRONE.draw, t)) dot(c.x, c.y, c.r, '#ff3c5a', '#311b92');
        return;
      }
      default: {
        const d = G.VIRUS.draw;
        if (!sheet('virus', c.x, c.y, d, t)) dot(c.x, c.y, VIRUS_FALLBACK_R, '#ff3fd2', '#7b1fa2');
      }
    }
  }
  const VIRUS_FALLBACK_R = G.VIRUS_R;
  function boss(now) {
    const p = G.bossPos(game); if (!p) return;
    const b = game.boss;
    const warn = b.phase === 'fight' && b.stage === 'warn';
    const size = G.BOSS.draw * (warn && !reduceMotion ? 1 + 0.035 * Math.sin(now / 75) : 1);
    if (warn) {
      const glow = ctx.createRadialGradient(p.x, p.y, 10, p.x, p.y, size * 0.62);
      glow.addColorStop(0, hexA(G.BOSS_MOVES[b.move].color, 0.34));
      glow.addColorStop(1, hexA(G.BOSS_MOVES[b.move].color, 0));
      ctx.fillStyle = glow;
      ctx.fillRect(p.x - size, p.y - size, size * 2, size * 2);
    }
    if (b.phase === 'out' && !reduceMotion) ctx.globalAlpha = Math.max(0, 1 - b.elapsed / G.BOSS.outro);
    if (!sheet('jefe', p.x, p.y, size, now)) dot(p.x, p.y, 50, '#ff3fd2', '#311b92');
    ctx.globalAlpha = 1;
  }
  const CHIP_DRAW = 30, SHIELD_DRAW = 24, PU_DRAW = 34;
  function sheetFrame(name, img, x, y, size, t) {
    const S = SPRITES[name];
    const f = reduceMotion ? 0 : frameAt(name, t);
    ctx.drawImage(img, f * S.cell, 0, S.cell, S.cell, Math.round(x - size / 2), Math.round(y - size / 2), size, size);
  }
  /** Chip de datos (GIF de Cristian); si no carga, rombo cian simple. */
  function chip(c) {
    const bob = reduceMotion || c.pulled ? 0 : Math.sin(performance.now() / 180 + c.phase) * 3;
    const x = c.x, y = G.chipY(c) + bob, r = G.CHIP.r;
    if (sprites.imgs.chip) { sheetFrame('chip', sprites.imgs.chip, x, y, CHIP_DRAW, performance.now() + c.phase * 200); return; }
    ctx.fillStyle = '#2ee6f0';
    ctx.beginPath(); ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); ctx.fill();
  }
  /** Icono de poder fijo de Cristian animado en código: flota, late, brilla y tiene chispas que giran. */
  function iconAnimated(kind, x, y, size, now, phase = 0) {
    const ic = ICONS[kind], img = sprites.imgs['pu-' + kind];
    const tt = reduceMotion ? 0 : now / 1000 + phase;
    const pulse = 0.5 + 0.5 * Math.sin(tt * 4.2);
    const gr = ctx.createRadialGradient(x, y, 2, x, y, size * 0.85);
    gr.addColorStop(0, hexA(ic.glow, 0.38 + 0.25 * pulse)); gr.addColorStop(0.55, hexA(ic.glow, 0.12 + 0.1 * pulse)); gr.addColorStop(1, hexA(ic.glow, 0));
    ctx.fillStyle = gr; ctx.fillRect(x - size, y - size, size * 2, size * 2);
    const s = size * (1 + 0.07 * Math.sin(tt * 4.2));
    ctx.imageSmoothingEnabled = true;
    if (img) ctx.drawImage(img, 0, 0, ic.size, ic.size, x - s / 2, y - s / 2, s, s);
    else { ctx.fillStyle = ic.glow; ctx.beginPath(); ctx.arc(x, y, size / 3, 0, Math.PI * 2); ctx.fill(); }
    ctx.imageSmoothingEnabled = false;
    if (!reduceMotion) for (let i = 0; i < 3; i++) {
      const a = tt * 2.4 + i * 2.094, rx = size * 0.62, ry = size * 0.42;
      const px = x + Math.cos(a) * rx, py = y + Math.sin(a) * ry, k = 1.6 + 1.2 * Math.max(0, Math.sin(a * 2 + tt));
      ctx.fillStyle = i === 1 ? '#ffffff' : ic.glow;
      ctx.beginPath(); ctx.moveTo(px, py - k); ctx.lineTo(px + k * 0.6, py); ctx.lineTo(px, py + k); ctx.lineTo(px - k * 0.6, py); ctx.closePath(); ctx.fill();
    }
  }
  function hexA(hex, a) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  }
  function powerItem(it, now) {
    const bob = reduceMotion ? 0 : Math.sin(now / 260 + it.phase) * 4;
    iconAnimated(it.kind, it.x, G.chipY(it) + bob, PU_DRAW, now, it.phase);
  }
  /** Poderes activos arriba a la izquierda: icono que late y anillo con el tiempo que queda. */
  function hudPowers(now) {
    let x = 22;
    for (const k of G.POWER_KINDS) {
      const left = game.power[k]; if (!(left > 0)) continue;
      const frac = left / G.POWER.dur[k], y = 24, R = 15;
      ctx.fillStyle = 'rgba(13,10,31,0.72)'; ctx.beginPath(); ctx.arc(x, y, R + 2, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.18)'; ctx.lineWidth = 3; ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.stroke();
      const blink = left < 2 && !reduceMotion && Math.floor(now / 120) % 2;
      ctx.strokeStyle = blink ? '#ffffff' : ICONS[k].glow; ctx.beginPath(); ctx.arc(x, y, R, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * frac); ctx.stroke();
      iconAnimated(k, x, y, 20, now);
      ctx.fillStyle = '#ffffff'; ctx.font = '700 10px ui-monospace, Consolas, monospace'; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
      ctx.fillText(`${Math.ceil(left)} s`, x, y + R + 4);
      x += 42;
    }
  }
  function drawToasts(now) {
    toasts = toasts.filter((t) => now - t.t0 < TOAST_MS);
    let y = game.boss ? 58 : 46;
    for (const t of toasts) {
      const age = (now - t.t0) / TOAST_MS;
      const a = reduceMotion ? 1 : age < 0.1 ? age / 0.1 : age > 0.75 ? (1 - age) / 0.25 : 1;
      ctx.globalAlpha = Math.max(0, a);
      ctx.font = '800 17px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.lineWidth = 4; ctx.strokeStyle = 'rgba(13,10,31,0.9)'; ctx.strokeText(t.text, game.viewW / 2, y - (reduceMotion ? 0 : age * 6));
      ctx.fillStyle = t.color; ctx.fillText(t.text, game.viewW / 2, y - (reduceMotion ? 0 : age * 6));
      ctx.globalAlpha = 1;
      y += 24;
    }
  }
  function hitDebug() {
    const b = G.hitBox(game);
    ctx.strokeStyle = '#00ff66'; ctx.lineWidth = 1; ctx.strokeRect(b.left, b.top, b.right - b.left, b.bottom - b.top);
    for (const v of game.viruses) { const c = G.obstacleCircle(v); ctx.beginPath(); ctx.arc(c.x, c.y, c.r, 0, Math.PI * 2); ctx.stroke(); }
    ctx.strokeStyle = '#ffff00'; ctx.beginPath(); ctx.moveTo(0, G.WORLD.ground); ctx.lineTo(game.viewW, G.WORLD.ground); ctx.stroke();
  }
  /** Escudo ganado: icono animado sobre la cabeza de Iris (no la tapa). Devuelve 0 en el parpadeo. */
  function shieldBubble() {
    const blink = game.invuln > 0 && !reduceMotion ? (Math.floor(performance.now() / 90) % 2) : 1;
    if (game.shield) {
      const feetY = G.WORLD.ground + game.y;
      const x = G.IRIS.x, y = feetY - (game.ducking && game.grounded ? SHIELD_ABOVE * 0.62 : SHIELD_ABOVE);
      if (sprites.imgs.escudo) sheetFrame('escudo', sprites.imgs.escudo, x, y, SHIELD_DRAW, performance.now());
      else { ctx.strokeStyle = '#2ee6f0'; ctx.lineWidth = 2; ctx.strokeRect(x - 9, y - 10, 18, 20); }
    }
    return blink;
  }
  function drawHudShield() {
    const c = ui.shieldIcon; if (!c) return;
    const k = c.getContext('2d'); if (!k) return;
    k.clearRect(0, 0, c.width, c.height);
    const img = sprites.imgs.escudo;
    if (!img) return;
    k.globalAlpha = game.shield ? 1 : 0.35;
    k.imageSmoothingEnabled = true;
    const f = game.shield && !reduceMotion ? frameAt('escudo', performance.now()) : 0;
    k.drawImage(img, f * SPRITES.escudo.cell, 0, SPRITES.escudo.cell, SPRITES.escudo.cell, 0, 0, c.width, c.height);
  }
  /** Alas de Cristian a la espalda de Iris mientras dura el doble salto (aletean más en el aire). */
  function wings(now, feetY) {
    const img = sprites.imgs['pu-alas']; if (!img || !(game.power.alas > 0)) return;
    const speed = game.grounded ? 5 : 14;
    const flap = reduceMotion ? 1 : 0.8 + 0.2 * Math.sin(now / 1000 * speed);
    const w = 76, h = 76 * flap, y = feetY - (game.ducking && game.grounded ? 30 : 58);
    const left = game.power.alas;
    ctx.globalAlpha = left < 2 && !reduceMotion && Math.floor(now / 120) % 2 ? 0.45 : 0.95;
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(img, 0, 0, 64, 64, G.IRIS.x - 10 - w / 2, y - h / 2, w, h);
    ctx.imageSmoothingEnabled = false;
    ctx.globalAlpha = 1;
  }
  function magnetRing(now, feetY) {
    if (!(game.power.iman > 0)) return;
    const r = 40 + (reduceMotion ? 0 : 4 * Math.sin(now / 150));
    ctx.strokeStyle = 'rgba(255,63,210,0.7)'; ctx.lineWidth = 2; ctx.setLineDash([5, 5]);
    ctx.lineDashOffset = reduceMotion ? 0 : -now / 40;
    ctx.beginPath(); ctx.arc(G.IRIS.x, feetY - 38, r, 0, Math.PI * 2); ctx.stroke();
    ctx.setLineDash([]); ctx.lineDashOffset = 0;
  }
  function iris(now) {
    const feetY = G.WORLD.ground + game.y;
    magnetRing(now, feetY);
    if (!shieldBubble()) return; // parpadeo durante la invulnerabilidad
    wings(now, feetY);
    const anim = G.animFor(game);
    const s = G.IRIS.drawScale;
    if (anim === 'duck') {
      // Agachada: cuadro recogido del salto, aplastado y con los pies en el suelo, más estelas de velocidad.
      const img = sprites.imgs.jump;
      const w = CELL.w * s * 1.08, h = CELL.h * s * 0.6;
      if (!reduceMotion) {
        ctx.fillStyle = 'rgba(46,230,240,0.5)';
        for (let i = 0; i < 3; i++) { const yy = feetY - 8 - i * 9, len = 14 + ((now / 30 + i * 7) % 12); ctx.fillRect(G.IRIS.x - 26 - len, yy, len, 2); }
      }
      if (img) ctx.drawImage(img, 1 * CELL.w, 0, CELL.w, CELL.h, Math.round(G.IRIS.x - w / 2), Math.round(feetY - CELL.feet * s * 0.6), Math.round(w), Math.round(h));
      else { ctx.fillStyle = '#c86bff'; ctx.fillRect(G.IRIS.x - G.IRIS.hitW / 2, feetY - G.DUCK.hitH, G.IRIS.hitW, G.DUCK.hitH); }
      return;
    }
    const img = sprites.imgs[anim];
    const x = G.IRIS.x - (CELL.w * s) / 2, y = feetY - CELL.feet * s;
    if (img) {
      const f = reduceMotion && anim !== 'run' ? 0 : frameAt(anim, animClock);
      ctx.drawImage(img, f * CELL.w, 0, CELL.w, CELL.h, Math.round(x), Math.round(y), Math.round(CELL.w * s), Math.round(CELL.h * s));
    } else {
      ctx.fillStyle = '#c86bff';
      ctx.fillRect(G.IRIS.x - G.IRIS.hitW / 2, feetY - G.IRIS.hitH, G.IRIS.hitW, G.IRIS.hitH);
    }
  }

  // ------------------------------------------------------------ ciclo de vida
  function onAbort() { controller.dispose(); }

  function mountInner(node) { controller._mount(node); }
  const controller = {
    mount(node) {
      try { mountInner(node); } catch (err) {
        report('arranque', err);
        try { if (!ui.status) node.textContent = 'Iris corre no pudo iniciar: ' + (err?.message || err); } catch { /* nada */ }
      }
    },
    _mount(node) {
      root = node;
      root.classList.add('irc-root');
      root.tabIndex = 0;
      root.setAttribute('aria-label', 'Iris corre. Espacio o flecha arriba para saltar, flecha abajo para agacharse, P para pausa.');
      ui.score = el('span', { class: 'irc-num', 'aria-live': 'off' });
      ui.best = el('span', { class: 'irc-num' });
      ui.zone = el('span', { class: 'irc-zone', title: 'Zona actual' });
      ui.level = el('span', { class: 'irc-pill', title: 'La velocidad sube por niveles según los puntos' });
      ui.chips = el('span', { class: 'irc-pill irc-chips', title: 'Chips recogidos' });
      ui.reto = el('span', { class: 'irc-pill irc-reto' });
      ui.shieldIcon = el('canvas', { class: 'irc-shield-icon', width: '40', height: '40', 'aria-hidden': 'true' });
      ui.shieldText = el('span');
      ui.shield = el('span', { class: 'irc-pill irc-shield' }, [ui.shieldIcon, ui.shieldText]);
      ui.pause = el('button', { type: 'button', class: 'irc-btn', onclick: (e) => { togglePause(); backToGame(e); } });
      ui.sound = el('button', { type: 'button', class: 'irc-btn', title: 'Música y efectos (M)', onclick: (e) => { toggleSound(); backToGame(e); } });
      ui.primary = el('button', { type: 'button', class: 'irc-btn irc-primary', onclick: () => doPress() });
      ui.status = el('p', { class: 'irc-status', role: 'status', hidden: '' });
      ui.ovTitle = el('h2', { class: 'irc-ov-title' });
      ui.ovText = el('p', { class: 'irc-ov-text' });
      ui.help = el('p', { class: 'irc-help', text: 'Saltar: Espacio o ↑ · Agacharse: ↓ o S · Pausa: P · Sonido: M' });
      ui.overlay = el('div', { class: 'irc-overlay' }, [
        el('div', { class: 'irc-card' }, [
          el('div', { role: 'status' }, [ui.ovTitle, ui.ovText]),
          ui.primary, ui.help,
        ]),
      ]);
      canvas = el('canvas', { class: 'irc-canvas', role: 'img', 'aria-label': 'Iris corriendo y esquivando virus' });
      ui.bossLabel = el('strong');
      ui.bossCue = el('span', { class: 'irc-boss-cue', 'aria-live': 'polite', 'aria-atomic': 'true' });
      ui.bossHealth = Array.from({ length: G.BOSS.health }, () => el('span'));
      ui.bossHud = el('div', { class: 'irc-boss', hidden: '' }, [
        el('div', { class: 'irc-boss-top' }, [
          ui.bossLabel, el('div', { class: 'irc-boss-health', 'aria-hidden': 'true' }, ui.bossHealth),
        ]),
        ui.bossCue,
      ]);
      ui.loading = el('p', { class: 'irc-loading', text: 'Cargando dibujos…' });
      ui.stage = el('div', { class: 'irc-stage' }, [canvas, ui.loading, ui.bossHud, ui.overlay]);
      const bar = el('header', { class: 'irc-bar' }, [
        el('div', { class: 'irc-scores' }, [
          el('div', { class: 'irc-score' }, [el('span', { class: 'irc-label', text: 'Puntos' }), ui.score]),
          el('div', { class: 'irc-score irc-record' }, [el('span', { class: 'irc-label', text: 'Récord' }), ui.best]),
        ]),
        el('div', { class: 'irc-run' }, [ui.zone, ui.level, ui.chips, ui.shield, ui.reto]),
        el('div', { class: 'irc-actions' }, [ui.pause, ui.sound]),
      ]);
      ui.duck = el('button', { type: 'button', class: 'irc-btn', text: '↓ Agacharse' });
      ui.jump = el('button', { type: 'button', class: 'irc-btn', text: '↑ Saltar' });
      bindTouchControl(ui.duck, () => { if (G.duck(game, true)) flushEvents(); }, () => G.duck(game, false));
      bindTouchControl(ui.jump, () => doPress(), () => G.release(game));
      const touch = el('div', { class: 'irc-touch' }, [ui.duck, ui.jump]);
      root.replaceChildren(bar, ui.stage, touch, ui.status);
      ctx = canvas.getContext('2d');
      root.addEventListener('keydown', onKey);
      root.addEventListener('keyup', onKeyUp);
      root.addEventListener('focusout', onFocusOut);
      canvas.addEventListener('pointerdown', onPointerDown);
      canvas.addEventListener('pointermove', onPointerMove);
      ui.overlay.addEventListener('pointerdown', (e) => { if (!e.target.closest('button')) onPointerDown(e); });
      canvas.addEventListener('lostpointercapture', onPointerUp);
      ui.overlay.addEventListener('lostpointercapture', onPointerUp);
      globalThis.addEventListener?.('pointerup', onPointerUp);
      globalThis.addEventListener?.('pointercancel', onPointerUp);
      motion?.addEventListener?.('change', applyTheme);
      globalThis.addEventListener?.('blur', autoPause);
      document.addEventListener('visibilitychange', onDocVis);
      context.signal?.addEventListener?.('abort', onAbort, { once: true });
      if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(() => { try { resize(); } catch (err) { report('tamaño', err); } }); ro.observe(ui.stage); }
      globalThis.addEventListener?.('resize', resize); // también cambia con el zoom (devicePixelRatio)
      applyTheme(); paintHud(); resize();
      const art = loadSprites((imgs) => { if (!disposed) { sprites.imgs = imgs; draw(); } });
      art.first.then(() => { if (!disposed) ui.loading.hidden = true; });
      art.done.then((r) => {
        if (disposed) return;
        sprites = r;
        if (!r.ok) setStatus('No se cargaron todas las imágenes; se muestran figuras simples.');
        draw();
      });
      loadState();
      root.focus({ preventScroll: true });
      ensureLoop();
    },
    refresh() { if (!disposed && root) { applyTheme(); loadState(); } },
    /** Solo para pruebas y capturas (no lo usa IRIS): estado del juego y cajas de choque. */
    _debug: { get game() { return game; }, showHits(v) { debugHit = Boolean(v); }, toast, setZone(z) { zoneFrom = -1; zoneShown = z; }, paint() { paintHud(); } },
    setVisibility(v) {
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      if (!visible) { autoPause(); if (raf) cancelAnimationFrame(raf); raf = 0; }
      else { applyTheme(); resize(); ensureLoop(); }
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      if (raf) cancelAnimationFrame(raf); raf = 0;
      ro?.disconnect(); ro = null;
      globalThis.removeEventListener?.('resize', resize);
      globalThis.removeEventListener?.('pointerup', onPointerUp);
      globalThis.removeEventListener?.('pointercancel', onPointerUp);
      motion?.removeEventListener?.('change', applyTheme);
      globalThis.removeEventListener?.('blur', autoPause);
      document.removeEventListener('visibilitychange', onDocVis);
      context.signal?.removeEventListener?.('abort', onAbort);
      root?.removeEventListener('keydown', onKey);
      root?.removeEventListener('keyup', onKeyUp);
      root?.removeEventListener('focusout', onFocusOut);
      sound.close();
      root?.replaceChildren();
      root?.classList.remove('irc-root');
      if (root) {
        delete root.dataset.gameState;
        delete root.dataset.touch;
        delete root.dataset.theme;
      }
      root = canvas = ctx = null; ui = {};
    },
  };
  return controller;
}
