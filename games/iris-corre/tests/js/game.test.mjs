import test from 'node:test';
import assert from 'node:assert/strict';
import * as G from '../../ui/game.js';
import { frameAt, SPRITES } from '../../ui/sprites.js';
import { runBot } from './bot.mjs';

const NOW = 1000;

test('el salto supera la altura de un virus con margen', () => {
  assert.ok(G.apexHeight() > G.VIRUS_R * 2 * 3, `apex ${G.apexHeight()}`);
  const g = G.createGame({ seed: 1 }); G.start(g); G.press(g, NOW);
  let top = 0, t = 0;
  while (t < 2) { G.update(g, 1 / 60, NOW); t += 1 / 60; top = Math.min(top, g.y); g.viruses = []; }
  assert.ok(Math.abs(top + G.apexHeight()) < 4, `pico ${top}`);
  assert.equal(g.y, 0); assert.ok(g.grounded);
});

test('no hay doble salto en el aire y soltar acorta el salto', () => {
  const g = G.createGame({ seed: 2 }); G.start(g); g.nextAt = 1e9;
  G.press(g, NOW); G.update(g, 0.1, NOW);
  const vy = g.vy; G.press(g, NOW); assert.equal(g.vy, vy, 'sin impulso extra');
  G.release(g); assert.ok(g.vy >= -G.PHYS.cutV);
});

test('dt acotado: un fotograma de 5 s avanza como mucho 50 ms', () => {
  const g = G.createGame({ seed: 3 }); G.start(g); g.nextAt = 1e9;
  G.update(g, 5, NOW); assert.ok(g.t <= G.PHYS.maxDt + 1e-9, `t=${g.t}`);
  G.update(g, NaN, NOW); G.update(g, -3, NOW); assert.ok(g.t <= G.PHYS.maxDt + 1e-9);
});

test('velocidad por niveles de puntos, con tope y cambio suave', () => {
  assert.equal(G.speedAt(0), 330); assert.equal(G.speedAt(149), 330); assert.equal(G.speedAt(150), 390);
  assert.equal(G.speedAt(1e6), G.SPEED_MAX); assert.ok(G.SPEED_MAX <= 600);
  for (let i = 1; i < G.LEVELS.length; i++) assert.ok(G.LEVELS[i].speed > G.LEVELS[i - 1].speed && G.LEVELS[i].at > G.LEVELS[i - 1].at);
  const g = G.createGame({ seed: 9 }); G.start(g); g.nextAt = 1e9;
  g.dist = 150 * 12; G.update(g, 1 / 60, 0);
  assert.equal(g.level, 1); assert.ok(g.speed > 330 && g.speed < 340, `rampa ${g.speed}`);
  for (let i = 0; i < 120; i++) { G.update(g, 1 / 60, 0); g.viruses = []; }
  assert.ok(g.speed <= 390);
});

test('choque termina la partida y guarda el récord en memoria', () => {
  const g = G.createGame({ seed: 4, best: 3 }); G.start(g);
  g.dist = 600; g.viruses = [{ x: G.IRIS.x, r: G.VIRUS_R, phase: 0 }]; g.nextAt = 1e9;
  G.update(g, 1 / 60, NOW);
  assert.equal(g.state, 'over'); assert.ok(g.newBest); assert.equal(g.best, g.score);
  assert.equal(G.animFor(g), 'hurt');
});

test('bloqueo de reinicio tras perder y reinicio limpio', () => {
  const g = G.createGame({ seed: 5 }); G.start(g);
  g.viruses = [{ x: G.IRIS.x, r: G.VIRUS_R, phase: 0 }]; G.update(g, 1 / 60, NOW);
  assert.equal(G.press(g, NOW + 100), 'locked');
  assert.equal(g.state, 'over');
  assert.equal(G.press(g, NOW + 600), 'restart');
  assert.equal(g.state, 'running'); assert.equal(g.score, 0); assert.equal(g.viruses.length, 0);
});

test('pausa congela el mundo; tecla de salto reanuda', () => {
  const g = G.createGame({ seed: 6 }); G.start(g); G.update(g, 0.04, NOW);
  const t = g.t; assert.ok(G.pause(g)); G.update(g, 0.04, NOW); assert.equal(g.t, t);
  assert.equal(G.press(g, NOW), 'resume'); assert.equal(g.state, 'running');
  assert.equal(G.pause(G.createGame()), false, 'no se pausa lo que no corre');
});

test('separación justa: los grupos caben en un salto y dejan aterrizar', () => {
  for (const sp of G.LEVELS.map((l) => l.speed)) {
    assert.ok(G.maxGroupWidth(sp) >= G.VIRUS_R * 2);
    assert.ok(G.minGap(sp, 68) > sp * G.airTime() * 0.5);
  }
});

// 0.3.0: jugador automático con búsqueda (tests/js/bot.mjs). Si nunca muere ni gasta el escudo,
// ningún patrón generado (virus, saltarines, voladores, drones y disparos del jefe) es imposible.
test('ningún patrón imposible: bot sobrevive 150 s (con 2 jefes) en 8 semillas a 60 y 144 fps', () => {
  for (let s = 1; s <= 8; s++) for (const fps of [60, 144]) {
    const { g, deaths } = runBot({ seed: s * 7919, seconds: 150, fps });
    assert.equal(g.state, 'running', `semilla ${s} fps ${fps}: ${deaths}`);
    assert.equal(g.speed, G.SPEED_MAX);
    assert.ok(g.bossN >= 1, 'pasó al menos un jefe');
    for (const k of ['volador', 'saltarin', 'dron']) assert.ok(g.passed[k] > 0, `vio ${k}`);
  }
});

test('escala de ajuste y récord saneado', () => {
  assert.equal(G.fitScale(1280, 600), 2); assert.equal(G.fitScale(320, 1000), 0.5);
  assert.equal(G.fitScale(0, 0), 1);
  assert.equal(G.sanitizeBest('12.9'), 12); assert.equal(G.sanitizeBest(-1), 0); assert.equal(G.sanitizeBest('x'), 0);
});

test('al empezar queda en el suelo y un segundo toque sí salta', () => {
  const g = G.createGame({ seed: 1 });
  assert.equal(G.press(g), 'start');
  assert.equal(g.grounded, true);
  assert.deepEqual(g.events, []);
  assert.equal(G.press(g), 'jump');
  assert.deepEqual(g.events, ['jump']);
});

test('el escudo activo reserva hasta cuatro chips para el siguiente', () => {
  const g = G.createGame({ seed: 1 });
  G.start(g);
  const pickUp = () => {
    g.chips = [{ x: G.IRIS.x, h: G.CHIP.low, phase: 0 }];
    G.update(g, G.PHYS.step, NOW);
  };
  for (let i = 0; i < 11; i++) pickUp();
  assert.equal(g.shield, true);
  assert.equal(g.toShield, 1);
  assert.equal(g.events.filter(ev => ev === 'shield').length, 1);
  g.viruses = [{ x: G.IRIS.x, phase: 0 }];
  G.update(g, G.PHYS.step, NOW);
  assert.equal(g.shield, false);
  pickUp();
  assert.equal(g.shield, true);
  assert.equal(g.toShield, G.CHIP.every);
});

test('sprites: bucles y animaciones de una vez', () => {
  assert.equal(frameAt('run', SPRITES.run.ms * SPRITES.run.frames), 0);
  assert.equal(frameAt('hurt', 1e6), SPRITES.hurt.frames - 1);
  assert.equal(frameAt('jump', -5), 0);
});

// ---------------------------------------------------------------- 0.2.0
test('layout: llena el alto, adapta el ancho y nunca encoge por debajo de lo útil', () => {
  const a = G.layout(840, 300); // ventana real de IRIS de la captura (escenario ~840 × 300)
  assert.equal(a.scale, 1); assert.equal(a.viewW, 840); assert.equal(a.cssW, 840); assert.equal(a.cssH, 300);
  const b = G.layout(2400, 400); assert.equal(b.viewW, G.WORLD.maxW); assert.ok(b.cssW < 2400, 'franjas solo si es muy ancho');
  const c = G.layout(360, 500); assert.equal(c.viewW, G.WORLD.minW); assert.equal(c.cssW, 360);
  assert.equal(G.layout(0, 0), null, 'sin tamaño: esperar, no dibujar diminuto');
  assert.equal(G.layout(800, 0), null);
});

test('setView limita el ancho visible y los virus nacen fuera de la vista', () => {
  const g = G.createGame({ seed: 3 }); G.setView(g, 5000); assert.equal(g.viewW, G.WORLD.maxW);
  G.setView(g, 1000); G.start(g); g.nextAt = 0; G.update(g, 1 / 120, 0);
  assert.ok(g.viruses[0].x > 1000);
});

test('chips: bajos se toman corriendo, altos con salto, nunca encima de un virus', () => {
  assert.ok(G.CHIP.low + G.CHIP.r < G.IRIS.hitH, 'bajo: a la altura del cuerpo');
  assert.ok(G.CHIP.high - G.CHIP.r - 2 > G.IRIS.hitH, 'alto: no se toma de pie');
  assert.ok(G.CHIP.high + G.CHIP.r < G.apexHeight() + G.IRIS.hitH - 20, 'alto: alcanzable saltando');
  let seen = 0;
  for (let s = 1; s <= 30; s++) {
    const g = G.createGame({ seed: s }); G.start(g);
    for (let i = 0; i < 4000; i++) {
      G.update(g, 1 / 120, 0); g.state = 'running'; g.y = -300; g.vy = 0; // fuera del alcance: solo medimos el generador
      for (const c of g.chips) {
        seen++;
        for (const v of g.viruses) assert.ok(Math.abs(v.x - c.x) > 100, 'chip lejos de los virus');
      }
    }
  }
  assert.ok(seen > 0);
});

test('5 chips = escudo; el escudo absorbe un choque y da invulnerabilidad breve', () => {
  const g = G.createGame({ seed: 4 }); G.start(g); g.nextAt = 1e9;
  for (let i = 0; i < 5; i++) { g.chips = [{ x: G.IRIS.x, h: G.CHIP.low, phase: 0 }]; G.update(g, 1 / 120, 0); }
  assert.equal(g.chipCount, 5); assert.ok(g.shield); assert.equal(g.score < 5, true, 'los chips no suman puntos');
  g.viruses = [{ x: G.IRIS.x, r: 15, phase: 0 }, { x: G.IRIS.x + 40, r: 15, phase: 0 }];
  G.update(g, 1 / 120, 0);
  assert.equal(g.state, 'running'); assert.equal(g.shield, false); assert.ok(g.invuln > 1);
  for (let i = 0; i < 60; i++) G.update(g, 1 / 120, 0); // atraviesa el mismo grupo sin perder
  assert.equal(g.state, 'running');
  g.invuln = 0; g.viruses = [{ x: G.IRIS.x, r: 15, phase: 0 }]; G.update(g, 1 / 120, 0);
  assert.equal(g.state, 'over');
});

test('reiniciar limpia chips, escudo, nivel e invulnerabilidad', () => {
  const g = G.createGame({ seed: 5 }); G.start(g);
  Object.assign(g, { shield: true, chipCount: 7, toShield: 2, invuln: 1, level: 3, chips: [{ x: 500, h: 22 }] });
  g.state = 'over'; g.overAt = 0;
  assert.equal(G.press(g, 1000), 'restart');
  assert.deepEqual([g.shield, g.chipCount, g.toShield, g.invuln, g.level, g.chips.length, g.speed], [false, 0, G.CHIP.every, 0, 0, 0, 330]);
});

test('bot: también sobrevive en una vista ancha (1400) y estrecha (640)', () => {
  for (const w of [640, 1400]) for (let s = 1; s <= 4; s++) {
    const { g, deaths } = runBot({ seed: s * 31, seconds: 120, fps: 120, viewW: w });
    assert.equal(g.state, 'running', `w=${w} s=${s}: ${deaths}`);
  }
});

test('chips: aparecen pronto (primer chip antes de 120 puntos) y dentro de la vista, en anchos 640–1400', () => {
  for (const w of [640, 820, 1400]) for (let s = 1; s <= 20; s++) {
    const g = G.createGame({ seed: s }); G.setView(g, w); G.start(g);
    let first = null, count = 0; const seen = new Set();
    for (let i = 0; i < 120 * 40 && g.score < 400; i++) {
      G.update(g, 1 / 120, 0); g.state = 'running'; g.y = -400; g.vy = 0;
      for (const c of g.chips) if (!seen.has(c)) {
        seen.add(c); count++; if (first == null) first = g.score;
        assert.ok(c.x > w, 'nace fuera de la vista, a la derecha');
        const y = G.chipY(c); assert.ok(y > 20 && y < G.WORLD.ground, `y=${y} dentro del cielo/suelo visible`);
      }
    }
    assert.ok(first != null && first < 120, `w=${w} s=${s} primer chip en ${first}`);
    assert.ok(count >= 4, `w=${w} s=${s}: ${count} chips en 400 puntos`);
  }
});
