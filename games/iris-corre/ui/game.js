/**
 * Iris corre — lógica pura del juego (sin DOM, se prueba en Node).
 * Mundo lógico de 300 de alto; el ancho visible (viewW) se adapta a la ventana.
 * Iris queda fija en X y el mundo se desplaza.
 *
 * 0.3.0: agacharse, enemigos nuevos (volador, saltarín, dron), zonas, poderes, jefe y reto por partida.
 * Los enemigos rápidos usan una X «virtual» que avanza a la velocidad del mundo: su X real es
 * IRIS.x + (x − IRIS.x)·k, así llegan a Iris justo cuando llegaría un virus normal en esa X y la
 * separación justa entre obstáculos se conserva.
 */
export const WORLD = Object.freeze({ w: 900, h: 300, ground: 241, minW: 640, maxW: 1400 });
export const PHYS = Object.freeze({
  gravity: 2600,      // px/s²
  jumpV: 860,         // px/s hacia arriba
  cutV: 360,          // soltar pronto corta el salto a esta velocidad
  ramp: 70,           // px/s por segundo al pasar de un nivel a otro (cambio suave)
  maxDt: 0.05,        // un fotograma largo (pestaña lenta) cuenta como 50 ms
  step: 1 / 120,      // paso fijo de física
  buffer: 0.12,       // salto pulsado justo antes de aterrizar
  coyote: 0.06,
  reaction: 0.22,     // margen de reacción entre virus
});
/** Niveles de velocidad por puntos (provisionales, elegidos para probar; se pueden ajustar). */
export const LEVELS = Object.freeze([
  { at: 0, speed: 330 },
  { at: 150, speed: 390 },
  { at: 400, speed: 450 },
  { at: 750, speed: 510 },
  { at: 1200, speed: 560 },
  { at: 1800, speed: 600 },   // tope
]);
export const SPEED_MAX = LEVELS[LEVELS.length - 1].speed;
export const IRIS = Object.freeze({ x: 120, hitW: 34, hitH: 76, drawScale: 0.72 });
export const VIRUS_R = 15;
export const VIRUS = Object.freeze({ draw: 56, lift: 26, hit: 12, step: 40 });
export const CHIP = Object.freeze({ minGap: 230, chance: 0.8, r: 9, low: 22, high: 96, every: 5, invuln: 1.2, bonus: 1 });

// ---------------------------------------------------------------- 0.3.0
/** Agacharse: caja más baja en el suelo; en el aire, caída rápida. */
export const DUCK = Object.freeze({ hitH: 42, fastFall: 5200, minVy: 320 });
/** Virus volador: a la altura de la cabeza; se pasa agachada (o saltando a tiempo). */
export const FLYER = Object.freeze({ lift: 64, hit: 12, bob: 3, draw: 54, k: 1.12 });
/** Virus saltarín: bota en el sitio; hay que saltarlo. */
export const JELLY = Object.freeze({ lift: 18, hit: 13, hop: 38, wave: 170, draw: 62, w: 50 });
/** Dron: llega alto y se lanza en picada hasta quedar bajo (saltar) o a media altura (agacharse). */
export const DRONE = Object.freeze({ hit: 13, low: 30, mid: 64, high: 150, from: 340, to: 120, k: 1.35, draw: 68 });
/** Zonas: cambian cada 1500 puntos (ciudad → tejados → metro → servidor → ciudad…). */
export const ZONE = Object.freeze({ every: 1500, count: 4, names: ['Ciudad', 'Tejados', 'Metro', 'Servidor'] });
/** Poderes temporales (segundos). */
export const POWER = Object.freeze({
  r: 13, from: 220, gapMin: 380, gapRand: 380, chance: 0.75, slow: 0.68, slowRate: 1.6,
  magnetRange: 230, magnetPull: 900,
  dur: Object.freeze({ iman: 8, reloj: 6, alas: 10 }),
  names: Object.freeze({ iman: 'Imán de chips', reloj: 'Cámara lenta', alas: 'Doble salto' }),
});
export const POWER_KINDS = Object.freeze(['iman', 'reloj', 'alas']);
/** El jefe pierde un punto de vida por cada núcleo devuelto. */
const BOSS_PATTERNS = [
  ['pulse', 'laser', 'jumpCore'],
  ['laser', 'pulse', 'duckCore'],
  ['pulse', 'laser', 'pulse', 'jumpCore'],
];
export const BOSS = Object.freeze({
  first: 2200, every: 2000, intro: 2.2, outro: 1.4, bonus: 300, draw: 150,
  health: BOSS_PATTERNS.length, warn: 0.64, travel: 0.96, rest: 0.22, counter: 0.42,
});
export const BOSS_MOVES = Object.freeze({
  pulse: Object.freeze({ lift: 24, r: 13, cue: '↑ Salta el pulso', color: '#ffa165' }),
  laser: Object.freeze({ lift: 64, r: 13, cue: '↓ Agáchate bajo el láser', color: '#ff8dd6' }),
  jumpCore: Object.freeze({ lift: 130, r: 13, cue: '↑ Salta para recogerlo', color: '#71f5f0', core: true }),
  duckCore: Object.freeze({ lift: 24, r: 13, cue: '↓ Agáchate para recogerlo', color: '#71f5f0', core: true }),
});
/** Retos por partida (uno al azar). */
export const RETOS = Object.freeze([
  Object.freeze({ id: 'chips', text: 'Junta 15 chips', goal: 15, bonus: 150, unit: 'chips' }),
  Object.freeze({ id: 'voladores', text: 'Esquiva 4 virus voladores', goal: 4, bonus: 150, unit: 'voladores' }),
  Object.freeze({ id: 'poderes', text: 'Recoge 2 poderes', goal: 2, bonus: 150, unit: 'poderes' }),
  Object.freeze({ id: 'saltarines', text: 'Supera 5 virus saltarines', goal: 5, bonus: 150, unit: 'saltarines' }),
]);

export function airTime() { return (2 * PHYS.jumpV) / PHYS.gravity; }
export function apexHeight() { return (PHYS.jumpV * PHYS.jumpV) / (2 * PHYS.gravity); }
export function levelFor(score) {
  let i = 0;
  for (let k = 0; k < LEVELS.length; k++) if (score >= LEVELS[k].at) i = k;
  return i;
}
/** Velocidad objetivo para unos puntos (escalonada). */
export function speedAt(score) { return LEVELS[levelFor(Math.max(0, score))].speed; }
export function zoneFor(score) { return Math.floor(Math.max(0, score) / ZONE.every) % ZONE.count; }

export function minGap(speed, groupW) {
  const land = speed * airTime() * 0.55;
  return Math.ceil(land + speed * PHYS.reaction + IRIS.hitW + groupW * 0.25);
}
export function maxGroupWidth(speed) {
  const h = VIRUS.lift + VIRUS.hit + 6;
  const v = PHYS.jumpV, g = PHYS.gravity;
  const tUp = (v - Math.sqrt(v * v - 2 * g * h)) / g;
  const clear = airTime() - 2 * tUp;
  return Math.max(VIRUS.step, speed * clear * 0.7 - IRIS.hitW);
}

export function rng(seed) {
  let s = Math.imul((seed >>> 0) ^ 0x9e3779b9, 0x85ebca6b) >>> 0;
  s = (Math.imul(s ^ (s >>> 13), 0xc2b2ae35) >>> 0) || 1; // mezcla: semillas seguidas dan partidas distintas
  const next = () => { s ^= s << 13; s >>>= 0; s ^= s >>> 17; s ^= s << 5; s >>>= 0; return s / 4294967296; };
  next();
  return next;
}

function fresh(best, rand, viewW) {
  const r = RETOS[Math.floor(rand() * RETOS.length) % RETOS.length];
  return {
    state: 'ready', t: 0, dist: 0, score: 0, best, level: 0, bonus: 0,
    speed: LEVELS[0].speed, y: 0, vy: 0, grounded: true, sinceGround: 0, buffered: -1, holding: false,
    viruses: [], chips: [], items: [], nextAt: 260, acc: 0, overAt: 0, newBest: false, events: [], rand, viewW,
    chipCount: 0, chipsSpawned: 0, toShield: CHIP.every, shield: false, invuln: 0,
    // 0.3.0
    ducking: false, airJumps: 1, spawned: 0, zone: 0, slow: 1,
    power: { iman: 0, reloj: 0, alas: 0 }, nextPowerAt: POWER.from, powersTaken: 0,
    boss: null, bossN: 0, nextBossAt: BOSS.first,
    passed: { virus: 0, volador: 0, saltarin: 0, dron: 0 },
    reto: { id: r.id, text: r.text, goal: r.goal, bonus: r.bonus, unit: r.unit, n: 0, done: false },
  };
}
export function createGame({ seed = Date.now(), best = 0, viewW = WORLD.w } = {}) {
  return fresh(Math.max(0, Math.floor(Number(best) || 0)), rng(seed), viewW);
}
export function setView(g, viewW) {
  g.viewW = Math.min(WORLD.maxW, Math.max(WORLD.minW, Number(viewW) || WORLD.w));
}

export function start(g) {
  if (g.state === 'running') return false;
  if (g.state === 'over') Object.assign(g, fresh(g.best, g.rand, g.viewW));
  else if (g.state === 'ready') g.events = [];
  g.state = 'running';
  return true;
}
export function pause(g) { if (g.state !== 'running') return false; g.state = 'paused'; g.holding = false; g.ducking = false; return true; }
export function resume(g) { if (g.state !== 'paused') return false; g.state = 'running'; g.acc = 0; return true; }

export function press(g, now = 0, lockMs = 450) {
  if (g.state === 'ready') { start(g); return 'start'; }
  if (g.state === 'paused') { resume(g); return 'resume'; }
  if (g.state === 'over') {
    if (now - g.overAt < lockMs) return 'locked';
    start(g); return 'restart';
  }
  g.holding = true;
  if (!doJump(g)) g.buffered = PHYS.buffer;
  return 'jump';
}
export function release(g) {
  g.holding = false;
  if (g.state === 'running' && !g.grounded && g.vy < -PHYS.cutV) g.vy = -PHYS.cutV;
}
/** Agacharse (↓/S o franja táctil inferior). En el aire acelera la caída. */
export function duck(g, on) {
  if (!on) { g.ducking = false; return false; }
  if (g.state !== 'running') return false;
  if (!g.ducking) g.events.push('duck');
  g.ducking = true;
  g.buffered = -1;
  if (!g.grounded && g.vy < DUCK.minVy) g.vy = DUCK.minVy;
  return true;
}
function doJump(g) {
  if (g.grounded || g.sinceGround < PHYS.coyote) {
    g.vy = -PHYS.jumpV; g.grounded = false; g.sinceGround = PHYS.coyote; g.buffered = -1; g.ducking = false;
    g.events.push('jump'); return true;
  }
  if (g.power.alas > 0 && g.airJumps > 0) {
    g.airJumps -= 1; g.vy = -PHYS.jumpV * 0.92; g.buffered = -1; g.ducking = false;
    g.events.push('jump2'); return true;
  }
  return false;
}

// ---------------------------------------------------------------- obstáculos
/** X real de un obstáculo (los rápidos se acercan con factor k sobre su X virtual). */
export function realX(o) { return IRIS.x + (o.x - IRIS.x) * (o.k || 1); }
export function jellyHop(o) { return JELLY.hop * Math.abs(Math.sin(Math.PI * (o.x + (o.off || 0)) / JELLY.wave)); }
/** Altura (y del centro) del dron según su distancia virtual a Iris. */
export function droneY(o) {
  const d = o.x - IRIS.x;
  const low = o.mode === 'medio' ? DRONE.mid : DRONE.low;
  const t = Math.min(1, Math.max(0, (d - DRONE.to) / (DRONE.from - DRONE.to)));
  const e = t * t * (3 - 2 * t);
  return WORLD.ground - (low + (DRONE.high - low) * e);
}
/** Círculo de choque {x, y, r} (solo el núcleo; pinchos, alas y hélices no cuentan). */
export function obstacleCircle(o) {
  const ground = WORLD.ground;
  switch (o.type) {
    case 'volador': return { x: realX(o), y: ground - FLYER.lift + Math.sin(o.x / 40 + (o.phase || 0)) * FLYER.bob, r: FLYER.hit };
    case 'saltarin': return { x: realX(o), y: ground - JELLY.lift - jellyHop(o), r: JELLY.hit };
    case 'dron': return { x: realX(o), y: droneY(o), r: DRONE.hit };
    default: return { x: realX(o), y: ground - VIRUS.lift, r: VIRUS.hit };
  }
}

function weights(g) {
  const L = g.level, extra = g.bossN > 0 ? 0.08 : 0;
  return {
    virus: 1,
    saltarin: L >= 1 ? 0.22 + 0.04 * (L - 1) + extra : 0,
    volador: L >= 2 ? 0.24 + 0.05 * (L - 2) + extra : 0,
    dron: L >= 3 ? 0.18 + 0.06 * (L - 3) + extra : 0,
  };
}
function pickType(g) {
  const w = weights(g);
  let sum = 0; for (const k in w) sum += w[k];
  let r = g.rand() * sum;
  for (const k in w) { r -= w[k]; if (r < 0) return k; }
  return 'virus';
}
/** Crea un obstáculo de tipo dado en la X virtual x0. Devuelve su ancho para la separación. */
function addObstacle(g, type, x0, kMul = 1) {
  const phase = g.rand() * 6.28;
  if (type === 'volador') { g.viruses.push({ type, x: x0, k: FLYER.k * kMul, phase }); return VIRUS.step; }
  if (type === 'saltarin') { g.viruses.push({ type, x: x0, k: kMul, phase, off: g.rand() * JELLY.wave }); return JELLY.w; }
  if (type === 'dron') {
    const mode = g.level >= 4 && g.rand() < 0.4 ? 'medio' : 'bajo';
    g.viruses.push({ type, x: x0, k: DRONE.k * kMul, phase, mode }); return VIRUS.step;
  }
  g.viruses.push({ x: x0, r: VIRUS_R, phase, k: kMul }); return VIRUS.step;
}

function spawn(g) {
  // La separación usa la velocidad máxima que puede alcanzarse mientras el grupo llega a Iris.
  const sp = Math.max(g.speed, speedAt(g.score + 40));
  const x0 = g.viewW + 40;
  const type = g.spawned < 2 ? 'virus' : pickType(g);
  g.spawned += 1;
  let groupW;
  if (type === 'virus') {
    const maxN = Math.max(1, Math.min(3, Math.floor(maxGroupWidth(sp) / VIRUS.step)));
    const n = 1 + Math.floor(g.rand() * Math.min(maxN, g.level < 1 ? 1 : g.level < 3 ? 2 : 3));
    for (let i = 0; i < n; i++) g.viruses.push({ x: x0 + i * VIRUS.step, r: VIRUS_R, phase: g.rand() * 6.28 });
    groupW = n * VIRUS.step;
  } else {
    groupW = addObstacle(g, type, x0);
  }
  const gap = minGap(sp, groupW) * (1 + g.rand() * 0.9);
  // Hueco: un poder (de vez en cuando) o un chip, lejos de los virus; bajo (corriendo) o alto (saltando).
  if (gap >= CHIP.minGap) {
    const mid = x0 + groupW + gap * 0.5;
    if (g.score >= g.nextPowerAt && g.rand() < POWER.chance) {
      const free = POWER_KINDS.filter((k) => g.power[k] <= 0);
      const kind = (free.length ? free : POWER_KINDS)[Math.floor(g.rand() * (free.length || 3)) % (free.length || 3)];
      g.items.push({ x: mid, h: g.rand() < 0.5 ? CHIP.low + 4 : CHIP.high - 6, kind, phase: g.rand() * 6.28 });
      g.nextPowerAt = g.score + POWER.gapMin + g.rand() * POWER.gapRand;
    } else if (g.chipsSpawned === 0 || g.rand() < CHIP.chance) {
      g.chipsSpawned += 1;
      const high = g.rand() < (g.level < 1 ? 0.3 : 0.5);
      g.chips.push({ x: mid, h: high ? CHIP.high : CHIP.low, phase: g.rand() * 6.28 });
    }
  }
  g.nextAt = groupW + gap;
}

// ---------------------------------------------------------------- jefe
/** Posición del jefe en pantalla (x, y del centro) según su fase. */
export function bossPos(g) {
  const b = g.boss; if (!b) return null;
  const home = g.viewW - 92;
  let x = home;
  if (b.phase === 'in') {
    const t = Math.min(1, b.elapsed / BOSS.intro);
    x = home + (1 - t * t * (3 - 2 * t)) * 260;
  } else if (b.phase === 'out') {
    const t = Math.min(1, b.elapsed / BOSS.outro);
    x = home + t * t * 300;
  }
  return { x, y: 112 + Math.sin(b.t * 2.2) * 10 };
}

export function bossTarget(g) {
  const b = g.boss;
  if (b?.phase !== 'fight' || b.stage !== 'travel') return null;
  const move = BOSS_MOVES[b.move];
  const origin = bossPos(g).x - 44;
  const x = origin + (IRIS.x - origin) * (b.elapsed / BOSS.travel);
  return { x, y: WORLD.ground - move.lift, r: move.r, move: b.move, core: move.core };
}

function startBoss(g) {
  g.boss = { phase: 'in', t: 0, elapsed: 0, hp: BOSS.health, index: 0 };
  g.events.push('boss');
}

function bossNext(g) {
  const b = g.boss;
  const pattern = BOSS_PATTERNS[BOSS.health - b.hp];
  b.move = pattern[b.index];
  b.index = (b.index + 1) % pattern.length;
  b.stage = 'warn';
  b.elapsed = 0;
  g.events.push('bossCue');
}

function stepBoss(g, dt, box) {
  const b = g.boss;
  b.t += dt;
  b.elapsed += dt * (b.phase === 'fight' ? g.slow : 1);
  if (b.phase === 'in') {
    if (b.elapsed >= BOSS.intro) {
      b.phase = 'fight';
      bossNext(g);
    }
  } else if (b.phase === 'out') {
    if (b.elapsed < BOSS.outro) return;
    g.bonus += BOSS.bonus;
    g.bossN += 1;
    g.boss = null;
    g.nextBossAt = Math.floor(g.dist / 12) + g.bonus + BOSS.every;
    g.nextAt = 120;
    g.events.push('bossWin');
  } else if (b.stage === 'warn' && b.elapsed >= BOSS.warn) {
    b.stage = 'travel';
    b.elapsed = 0;
    g.events.push(BOSS_MOVES[b.move].core ? 'bossCore' : 'shot');
  } else if (b.stage === 'travel') {
    const target = bossTarget(g);
    const posture = b.move === 'duckCore' ? g.grounded && g.ducking : !g.grounded;
    if (target.core && posture && circleHit(box, target.x, target.y, target.r)) {
      b.stage = 'return';
      b.elapsed = 0;
      g.events.push('bossReturn');
    } else if (target.x + target.r < box.left) {
      b.stage = 'rest';
      b.elapsed = 0;
      if (target.core) g.events.push('bossMiss');
    }
  } else if (b.stage === 'return' && b.elapsed >= BOSS.counter) {
    b.hp -= 1;
    b.elapsed = 0;
    b.stage = 'rest';
    b.index = 0;
    g.events.push('bossHit');
    if (b.hp === 0) b.phase = 'out';
  } else if (b.stage === 'rest' && b.elapsed >= BOSS.rest) {
    bossNext(g);
  }
}

// ---------------------------------------------------------------- choque y paso
function irisBox(g) {
  const bottom = WORLD.ground + g.y;
  const h = g.ducking && g.grounded ? DUCK.hitH : IRIS.hitH;
  return { left: IRIS.x - IRIS.hitW / 2, right: IRIS.x + IRIS.hitW / 2, top: bottom - h, bottom };
}
export function hitBox(g) { return irisBox(g); }
function circleHit(b, cx, cy, r) {
  const nx = Math.max(b.left, Math.min(cx, b.right)), ny = Math.max(b.top, Math.min(cy, b.bottom));
  return (cx - nx) ** 2 + (cy - ny) ** 2 < r * r;
}
export function hits(g) {
  const b = irisBox(g);
  if (g.viruses.some((v) => { const c = obstacleCircle(v); return circleHit(b, c.x, c.y, c.r); })) return true;
  const target = bossTarget(g);
  return Boolean(target && !target.core && circleHit(b, target.x, target.y, target.r));
}
export function chipY(c) { return WORLD.ground - c.h; }

function retoAdd(g, id, n = 1) {
  const r = g.reto;
  if (!r || r.done || r.id !== id) return;
  r.n = Math.min(r.goal, r.n + n);
  if (r.n >= r.goal) { r.done = true; g.bonus += r.bonus; g.events.push('reto'); }
}

function stepOnce(g, dt, now) {
  g.t += dt;
  g.level = levelFor(g.score);
  const target = LEVELS[g.level].speed;
  g.speed = Math.min(target, g.speed + PHYS.ramp * dt);
  if (g.speed < LEVELS[0].speed) g.speed = LEVELS[0].speed;
  // Poderes: tiempo restante y cámara lenta suave.
  for (const k of POWER_KINDS) if (g.power[k] > 0) { g.power[k] = Math.max(0, g.power[k] - dt); if (g.power[k] === 0) g.events.push('end:' + k); }
  const slowTarget = g.power.reloj > 0 ? POWER.slow : 1;
  g.slow += Math.max(-POWER.slowRate * dt, Math.min(POWER.slowRate * dt, slowTarget - g.slow));
  const dx = g.speed * g.slow * dt;
  g.dist += dx;
  g.score = Math.floor(g.dist / 12) + g.bonus; // distancia + premios (jefe, reto); los chips no suman
  const z = zoneFor(g.score);
  if (z !== g.zone) { g.zone = z; g.events.push('zone'); }
  const fall = g.ducking && !g.grounded ? DUCK.fastFall : 0;
  g.vy += (PHYS.gravity + fall) * dt;
  g.y += g.vy * dt;
  if (g.y >= 0) {
    if (!g.grounded) g.events.push('land');
    g.y = 0; g.vy = 0; g.grounded = true; g.sinceGround = 0; g.airJumps = 1;
    if (g.buffered > 0) doJump(g);
  } else { g.grounded = false; g.sinceGround += dt; }
  if (g.buffered > 0) g.buffered -= dt;
  if (g.invuln > 0) g.invuln = Math.max(0, g.invuln - dt);
  for (const v of g.viruses) v.x -= dx;
  for (const c of g.chips) c.x -= dx;
  for (const it of g.items) it.x -= dx;
  g.viruses = g.viruses.filter((v) => {
    const x = realX(v);
    if (!v.passed && x < IRIS.x - IRIS.hitW / 2 - 16) {
      v.passed = true; const ty = v.type || 'virus'; g.passed[ty] = (g.passed[ty] || 0) + 1;
      if (ty === 'volador') retoAdd(g, 'voladores');
      if (ty === 'saltarin') retoAdd(g, 'saltarines');
    }
    return x > -90;
  });
  const b = irisBox(g);
  // Imán: los chips cercanos vuelan hacia Iris.
  if (g.power.iman > 0) {
    const cx = IRIS.x, cy = (b.top + b.bottom) / 2;
    for (const c of g.chips) {
      if (c.x - cx < POWER.magnetRange && c.x > cx - 40) {
        const yy = chipY(c), ddx = cx - c.x, ddy = cy - yy, d = Math.hypot(ddx, ddy) || 1;
        const s = Math.min(d, POWER.magnetPull * dt);
        c.x += (ddx / d) * s; c.h -= (ddy / d) * s; c.pulled = true;
      }
    }
  }
  g.chips = g.chips.filter((c) => {
    if (c.x < -30) return false;
    if (circleHit(b, c.x, chipY(c), CHIP.r + 2)) {
      g.chipCount += 1; g.events.push('chip');
      retoAdd(g, 'chips');
      // With a shield charged, the next one can be saved up to a single chip short.
      if (!g.shield || g.toShield > 1) g.toShield -= 1;
      if (g.toShield === 0) { g.shield = true; g.toShield = CHIP.every; g.events.push('shield'); }
      return false;
    }
    return true;
  });
  g.items = g.items.filter((it) => {
    if (it.x < -30) return false;
    if (circleHit(b, it.x, chipY(it), POWER.r + 2)) {
      g.power[it.kind] = POWER.dur[it.kind];
      if (it.kind === 'alas') g.airJumps = 1;
      g.powersTaken += 1; g.events.push('pu:' + it.kind);
      retoAdd(g, 'poderes');
      return false;
    }
    return true;
  });
  if (g.boss) stepBoss(g, dt, b);
  else {
    g.nextAt -= dx;
    if (g.score >= g.nextBossAt) startBoss(g);
    else if (g.nextAt <= 0) spawn(g);
  }
  if (g.invuln <= 0 && hits(g)) {
    if (g.shield) {
      g.shield = false; g.invuln = CHIP.invuln; g.events.push('shieldBreak');
    } else {
      g.state = 'over'; g.overAt = now; g.holding = false; g.ducking = false;
      g.newBest = g.score > g.best;
      if (g.newBest) g.best = g.score;
      g.events.push('hit');
    }
  }
}

export function update(g, dtSec, now = 0) {
  if (g.state !== 'running') return;
  const dt = Math.min(Math.max(0, Number(dtSec) || 0), PHYS.maxDt);
  g.acc += dt;
  while (g.acc >= PHYS.step && g.state === 'running') { stepOnce(g, PHYS.step, now); g.acc -= PHYS.step; }
}

export function animFor(g) {
  if (g.state === 'over') return 'hurt';
  if (g.state === 'ready') return 'idle';
  if (!g.grounded) return 'jump';
  if (g.ducking) return 'duck';
  return 'run';
}

/**
 * Encaje en la caja disponible (px CSS). Llena el alto y adapta el ancho visible del mundo
 * entre minW y maxW; solo deja franjas si la caja es más ancha que maxW o más estrecha que minW.
 */
export function layout(boxW, boxH) {
  const W = Number(boxW), H = Number(boxH);
  if (!(W > 1 && H > 1)) return null;
  let scale = H / WORLD.h;
  let viewW = W / scale;
  if (viewW > WORLD.maxW) viewW = WORLD.maxW;
  if (viewW < WORLD.minW) { viewW = WORLD.minW; scale = W / WORLD.minW; }
  return { scale, viewW, cssW: Math.floor(viewW * scale), cssH: Math.floor(WORLD.h * scale) };
}
export function fitScale(boxW, boxH) {
  const l = layout(boxW, boxH);
  return l ? l.scale : 1;
}

export function sanitizeBest(v) {
  const n = Math.floor(Number(v));
  return Number.isFinite(n) && n >= 0 ? Math.min(n, 99_999_999) : 0;
}
