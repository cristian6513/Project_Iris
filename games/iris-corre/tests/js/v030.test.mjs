// 0.3.0: agacharse, enemigos nuevos, zonas, poderes, jefe y reto.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as G from '../../ui/game.js';

function running(seed = 1) { const g = G.createGame({ seed }); G.start(g); g.nextAt = 1e9; g.nextBossAt = 1e9; return g; }
const step = (g, n = 1) => { for (let i = 0; i < n; i++) G.update(g, 1 / 120, 0); };

test('agacharse: caja baja en el suelo; el volador pasa por encima, de pie choca', () => {
  const g = running();
  assert.equal(G.hitBox(g).top, G.WORLD.ground - G.IRIS.hitH);
  G.duck(g, true); assert.equal(G.hitBox(g).top, G.WORLD.ground - G.DUCK.hitH); assert.equal(G.animFor(g), 'duck');
  for (const ph of [0, 1.57, 3.14, 4.71]) {
    const v = { type: 'volador', x: G.IRIS.x, k: G.FLYER.k, phase: ph };
    g.viruses = [v];
    for (let dx = -40; dx <= 40; dx += 2) { v.x = G.IRIS.x + dx; g.ducking = true; assert.equal(G.hits(g), false, `agachada ph=${ph} dx=${dx}`); }
    v.x = G.IRIS.x; g.ducking = false; assert.equal(G.hits(g), true, 'de pie choca');
  }
  G.duck(g, false); assert.equal(G.animFor(g), 'run');
});

test('agacharse en el aire acelera la caída; saltar se levanta', () => {
  const a = running(), b = running();
  G.press(a, 0); G.press(b, 0); step(a, 30); step(b, 30);
  G.duck(b, true);
  let ta = 0, tb = 0;
  while (!a.grounded) { step(a); ta++; }
  while (!b.grounded) { step(b); tb++; }
  assert.ok(tb < ta * 0.7, `cae antes ${tb} < ${ta}`);
  G.press(b, 0); assert.equal(b.ducking, false); assert.ok(b.vy < 0);
});

test('saltarín: bota entre el suelo y su altura máxima, siempre saltable', () => {
  let lo = 1e9, hi = -1e9;
  for (let x = 0; x < 400; x += 3) { const c = G.obstacleCircle({ type: 'saltarin', x, off: 0 }); lo = Math.min(lo, c.y); hi = Math.max(hi, c.y); }
  assert.ok(Math.abs(hi - (G.WORLD.ground - G.JELLY.lift)) < 1, 'toca el suelo');
  assert.ok(Math.abs(lo - (G.WORLD.ground - G.JELLY.lift - G.JELLY.hop)) < 1, 'llega a su altura');
  assert.ok(G.JELLY.lift + G.JELLY.hop + G.JELLY.hit < G.apexHeight() - 50, 'margen para saltarlo en lo más alto');
});

test('dron: llega alto y baja en picada; bajo = saltar, medio = agacharse', () => {
  const far = G.droneY({ type: 'dron', x: G.IRIS.x + 600 });
  assert.equal(far, G.WORLD.ground - G.DRONE.high);
  const low = G.droneY({ type: 'dron', x: G.IRIS.x + 50, mode: 'bajo' });
  assert.equal(low, G.WORLD.ground - G.DRONE.low);
  const mid = G.droneY({ type: 'dron', x: G.IRIS.x + 50, mode: 'medio' });
  assert.equal(mid, G.WORLD.ground - G.DRONE.mid);
  // Más rápido que el mundo, pero llega a Iris cuando llegaría un virus en su X virtual.
  const o = { type: 'dron', x: G.IRIS.x + 300, k: G.DRONE.k };
  assert.ok(G.realX(o) > o.x); o.x = G.IRIS.x; assert.equal(G.realX(o), G.IRIS.x);
  const g = running(); g.ducking = true;
  g.viruses = [{ type: 'dron', x: G.IRIS.x, k: G.DRONE.k, mode: 'medio' }]; assert.equal(G.hits(g), false, 'medio: se pasa agachada');
  g.viruses = [{ type: 'dron', x: G.IRIS.x, k: G.DRONE.k, mode: 'bajo' }]; assert.equal(G.hits(g), true, 'bajo: hay que saltar');
});

test('enemigos por nivel: al principio solo virus; luego saltarín, volador y dron', () => {
  const seen = (lvl) => {
    const types = new Set();
    for (let s = 1; s <= 20; s++) {
      const g = G.createGame({ seed: s }); G.start(g); g.nextBossAt = 1e9;
      g.dist = G.LEVELS[lvl].at * 12; g.speed = G.LEVELS[lvl].speed; g.spawned = 5;
      for (let i = 0; i < 1200; i++) { G.update(g, 1 / 120, 0); g.state = 'running'; g.y = -400; g.vy = 0; g.dist = G.LEVELS[lvl].at * 12; for (const v of g.viruses) types.add(v.type || 'virus'); }
    }
    return types;
  };
  assert.deepEqual([...seen(0)], ['virus']);
  assert.ok(seen(1).has('saltarin') && !seen(1).has('volador'));
  const l5 = seen(5); for (const t of ['virus', 'saltarin', 'volador', 'dron']) assert.ok(l5.has(t), t);
});

test('zonas: cambian cada 1500 puntos y vuelven a empezar', () => {
  assert.deepEqual([0, 1499, 1500, 3000, 4500, 6000].map(G.zoneFor), [0, 0, 1, 2, 3, 0]);
  const g = running(); g.dist = 1500 * 12; step(g); assert.equal(g.zone, 1); assert.ok(g.events.includes('zone'));
  assert.equal(G.ZONE.names.length, G.ZONE.count);
});

test('poderes: imán atrae chips, reloj frena el mundo, alas dan un doble salto', () => {
  const g = running();
  g.items = [{ x: G.IRIS.x, h: G.CHIP.low, kind: 'iman', phase: 0 }]; step(g);
  assert.ok(g.power.iman > 7.9); assert.ok(g.events.includes('pu:iman'));
  g.chips = [{ x: G.IRIS.x + 180, h: G.CHIP.high + 30, phase: 0 }];
  step(g, 30); assert.equal(g.chips.length, 0, 'el imán trajo el chip alto'); assert.equal(g.chipCount, 1);
  // Reloj
  const a = running(), b = running();
  b.items = [{ x: G.IRIS.x, h: G.CHIP.low, kind: 'reloj', phase: 0 }];
  step(a, 240); step(b, 240);
  assert.ok(b.dist < a.dist * 0.85, `más lento ${b.dist} < ${a.dist}`);
  b.power.reloj = 0.001; step(b, 240); assert.ok(b.slow > 0.99, 'vuelve a la velocidad normal');
  // Alas
  const c = running(); G.press(c, 0); step(c, 20); const vy = c.vy; G.press(c, 0);
  assert.equal(c.vy, vy, 'sin alas no hay doble salto');
  c.power.alas = 5; G.press(c, 0); assert.ok(c.vy < -700, 'doble salto'); const vy2 = c.vy; step(c, 1); G.press(c, 0);
  assert.ok(c.vy > vy2, 'solo uno por salto');
  while (!c.grounded) step(c); assert.equal(c.airJumps, 1, 'se recarga al aterrizar');
  // Se acaban.
  c.power.alas = 0.005; step(c, 2); assert.equal(c.power.alas, 0); assert.ok(c.events.includes('end:alas'));
});

test('poderes: aparecen de vez en cuando en los huecos, lejos de los virus', () => {
  let n = 0; const kinds = new Set();
  for (let s = 1; s <= 10; s++) {
    const g = G.createGame({ seed: s }); G.start(g); g.nextBossAt = 1e9;
    const seen = new Set();
    for (let i = 0; i < 120 * 60; i++) {
      G.update(g, 1 / 120, 0); g.state = 'running'; g.y = -400; g.vy = 0;
      for (const it of g.items) if (!seen.has(it)) {
        seen.add(it); n++; kinds.add(it.kind);
        for (const v of g.viruses) assert.ok(Math.abs(v.x - it.x) > 100);
      }
    }
  }
  assert.ok(n >= 10, `${n} poderes`); assert.equal(kinds.size, 3);
});

function atBoss(w = G.WORLD.w) {
  const g = G.createGame({ seed: 3, viewW: w }); G.start(g);
  g.dist = G.BOSS.first * 12; g.speed = G.SPEED_MAX; g.nextAt = 1e9;
  step(g);
  return g;
}

test('jefe: sobrevivir y dejar pasar núcleos repite el patrón sin ganar', () => {
  const g = atBoss();
  assert.ok(g.events.includes('boss'));
  assert.equal(g.boss.phase, 'in');
  assert.ok(G.bossPos(g).x > g.viewW, 'entra desde la derecha');
  g.invuln = 120;
  step(g, 120 * 28);
  assert.equal(g.boss.phase, 'fight');
  assert.equal(g.boss.hp, G.BOSS.health);
  assert.equal(g.bossN, 0);
  assert.equal(g.bonus, 0);
  assert.ok(g.events.filter(event => event === 'bossMiss').length > 1);
  assert.ok(g.events.includes('bossCue'));
});

test('jefe: los pulsos y láseres causan daño al pasar de pie', () => {
  for (const move of ['pulse', 'laser']) {
    const g = atBoss();
    Object.assign(g.boss, { phase: 'fight', stage: 'travel', move, elapsed: G.BOSS.travel - 0.12 });
    step(g, 26);
    assert.equal(g.state, 'over', move);
  }
});

test('jefe: los tres contraataques dan la victoria y el premio una sola vez', () => {
  for (const w of [640, 900, 1400]) {
    const g = atBoss(w);
    const before = g.score;
    const cores = [];
    let orderedMoves = [];
    for (let i = 0; i < 120 * 28 && g.boss && g.state === 'running'; i++) {
      const b = g.boss;
      if (b.stage === 'travel') {
        const until = (G.BOSS.travel - b.elapsed) / g.slow;
        if (b.move === 'laser' || b.move === 'duckCore') G.duck(g, until < 0.24);
        else if (until < 0.27 && until > 0 && g.grounded) G.press(g);
      } else G.duck(g, false);
      step(g);
      if (g.events.includes('bossCue')) orderedMoves.push(g.boss.move);
      if (g.events.includes('bossReturn')) cores.push(b.move);
      g.events = [];
    }
    assert.equal(g.state, 'running', String(w));
    assert.equal(g.boss, null);
    assert.deepEqual(cores, ['jumpCore', 'duckCore', 'jumpCore']);
    assert.deepEqual(orderedMoves, ['pulse', 'laser', 'jumpCore', 'laser', 'pulse', 'duckCore', 'pulse', 'laser', 'pulse', 'jumpCore']);
    assert.equal(g.bossN, 1);
    assert.equal(g.bonus, G.BOSS.bonus);
    step(g, 30);
    assert.ok(g.score >= before + G.BOSS.bonus);
    assert.equal(g.bonus, G.BOSS.bonus);
  }
});

test('reto: uno por partida, se cumple una vez y suma su premio', () => {
  const ids = new Set();
  for (let s = 1; s <= 30; s++) ids.add(G.createGame({ seed: s }).reto.id);
  assert.equal(ids.size, G.RETOS.length);
  let g; for (let s = 1; s < 100; s++) { g = running(s); if (g.reto.id === 'chips') break; }
  for (let i = 0; i < 15; i++) { g.chips = [{ x: G.IRIS.x, h: G.CHIP.low, phase: 0 }]; step(g); }
  assert.ok(g.reto.done); assert.equal(g.bonus, 150); assert.ok(g.events.includes('reto'));
  g.chips = [{ x: G.IRIS.x, h: G.CHIP.low, phase: 0 }]; step(g); assert.equal(g.bonus, 150, 'solo una vez');
});

test('reiniciar limpia poderes, jefe, zona, reto y premios', () => {
  const g = running();
  Object.assign(g, { bonus: 450, bossN: 2, zone: 3, slow: 0.7, boss: { phase: 'fight', t: 3 }, ducking: true });
  g.power.alas = 3; g.reto.n = 3; g.items = [{ x: 400, h: 20, kind: 'iman' }];
  g.state = 'over'; g.overAt = 0; G.press(g, 1000);
  assert.deepEqual([g.bonus, g.bossN, g.zone, g.slow, g.boss, g.ducking, g.power.alas, g.reto.n, g.items.length, g.score], [0, 0, 0, 1, null, false, 0, 0, 0, 0]);
});
