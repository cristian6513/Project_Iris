// Recursos: medidas reales de los PNG frente a los metadatos y la geometría del juego.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as G from '../../ui/game.js';
import { SPRITES, CELL, BG, ICONS, ZONES, ZONE_K, frameAt, cellOf } from '../../ui/sprites.js';

const dir = new URL('../../ui/sprites/', import.meta.url);
function imageInfo(name) {
  const b = readFileSync(new URL(name, dir));
  if (name.endsWith('.webp')) {
    assert.equal(b.toString('ascii', 8, 16), 'WEBPVP8L', name);
    assert.equal(b[20], 0x2f, name);
    const size = b.readUInt32LE(21);
    return { w: (size & 0x3fff) + 1, h: ((size >>> 14) & 0x3fff) + 1, bytes: b.length };
  }
  assert.equal(b.toString('latin1', 1, 4), 'PNG', name);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20), bytes: b.length };
}

test('cada tira tiene frames × celda de ancho', () => {
  for (const [name, s] of Object.entries(SPRITES)) {
    const { w, h, bytes } = imageInfo(s.file);
    const { w: cw, h: ch } = cellOf(name);
    assert.equal(w, cw * s.frames, name); assert.equal(h, ch, name);
    assert.ok(bytes < 256 * 1024, `${name} < 256 KiB`);
  }
});

test('virus: 6 cuadros de 190 ms en bucle', () => {
  assert.equal(SPRITES.virus.frames, 6); assert.equal(SPRITES.virus.ms, 190);
  assert.equal(frameAt('virus', 190 * 6), 0); assert.equal(frameAt('virus', 190 * 5 + 1), 5);
});

test('fondo: dos capas que llenan el mundo, suelo alineado con los pies', () => {
  for (const L of [BG.city, BG.floor]) {
    const { w, h, bytes } = imageInfo(L.file);
    assert.equal(w, BG.w); assert.equal(h, L.h); assert.ok(bytes < 256 * 1024, L.file);
  }
  assert.equal(BG.city.h / BG.k, BG.floor.y, 'las capas se tocan sin hueco');
  assert.equal(BG.floor.y + BG.floor.h / BG.k, G.WORLD.h, 'el suelo llega abajo');
  assert.equal(BG.ground, G.WORLD.ground, 'los pies pisan el borde del suelo del dibujo');
  assert.ok(BG.floor.y < G.WORLD.ground);
  assert.ok(BG.worldW >= G.WORLD.w, 'dos copias bastan para cubrir la pantalla');
});

test('choque del virus: solo el núcleo; los pinchos no matan', () => {
  assert.ok(G.VIRUS.hit < G.VIRUS.draw / 2 * 0.5, 'radio de choque < mitad del dibujo');
  assert.ok(G.VIRUS.lift + G.VIRUS.draw / 2 <= G.VIRUS.lift * 2 + 4, 'apoyado en el suelo');
  const g = G.createGame({ seed: 1 }); G.start(g);
  // Iris justo por encima del núcleo pero tocando los pinchos de arriba: no es choque.
  g.viruses = [{ x: G.IRIS.x, r: G.VIRUS_R, phase: 0 }];
  g.y = -(G.VIRUS.lift + G.VIRUS.hit + 1); assert.equal(G.hits(g), false);
  g.y = -(G.VIRUS.lift + G.VIRUS.hit - 4); assert.equal(G.hits(g), true);
  // Pincho lateral: borde de Iris a 8 px del núcleo (dentro del dibujo, fuera del núcleo).
  g.y = 0; g.viruses[0].x = G.IRIS.x + G.IRIS.hitW / 2 + G.VIRUS.hit + 8; assert.equal(G.hits(g), false);
});

test('la UI cabe en 2 MiB', () => {
  let total = 0;
  for (const f of ['main.js', 'game.js', 'sprites.js', 'theme.js', 'style.css', 'sound.js', 'boss_fx.js', 'audio/salto-de-neon.json']) total += readFileSync(new URL('../../ui/' + f, import.meta.url)).length;
  const files = new Set([...Object.values(SPRITES), BG.city, BG.floor, ...Object.values(ICONS)].map((s) => s.file));
  for (const z of ZONES) for (const L of z.layers) files.add(L.file);
  for (const f of files) total += imageInfo(f).bytes;
  assert.ok(total <= 2 * 1024 * 1024, `${total}`);
});

test('chip y escudo: GIF de Cristian, 6 cuadros de 180 ms en bucle, celdas de 64', () => {
  for (const n of ['chip', 'escudo']) {
    const a = SPRITES[n];
    assert.equal(a.frames, 6); assert.equal(a.ms, 180); assert.equal(a.cell, 64); assert.ok(a.loop);
    assert.equal(frameAt(n, 180 * 6), 0); assert.equal(frameAt(n, 181), 1);
  }
});

// ---------------------------------------------------------------- 0.3.0
test('zonas: 4 fondos de 2 capas que llenan el alto, se tocan y se repiten', () => {
  assert.equal(ZONES.length, G.ZONE.count);
  for (const z of ZONES) {
    const [alto, suelo] = z.layers;
    for (const L of z.layers) {
      const { w, h, bytes } = imageInfo(L.file);
      assert.equal(w, L.w, L.file); assert.equal(h, L.h, L.file); assert.ok(bytes < 256 * 1024, L.file);
      assert.ok(L.w / ZONE_K >= G.WORLD.w, `${L.file}: dos copias cubren la pantalla`);
    }
    assert.equal(alto.y, 0); assert.equal(alto.h / ZONE_K, suelo.y, `${z.id}: capas sin hueco`);
    assert.equal(suelo.y + suelo.h / ZONE_K, G.WORLD.h, `${z.id}: el suelo llega abajo`);
    assert.ok(suelo.y < G.WORLD.ground, `${z.id}: los pies pisan la capa de suelo`);
    assert.ok(suelo.speed === 1 && alto.speed < 1, 'parallax');
  }
  assert.equal(ZONES[0].layers[0].file, BG.city.file, 'la ciudad de 0.2 sigue siendo la zona 1');
});

test('enemigos nuevos y jefe: tiras de 6 cuadros; iconos de poder de 64 px con transparencia', () => {
  for (const n of ['volador', 'saltarin', 'dron', 'jefe']) { assert.equal(SPRITES[n].frames, 6); assert.ok(SPRITES[n].loop); }
  for (const [k, ic] of Object.entries(ICONS)) {
    const b = readFileSync(new URL(ic.file, dir));
    const { w, h } = imageInfo(ic.file); assert.equal(w, ic.size); assert.equal(h, ic.size);
    assert.equal(b[25], 6, `${k}: PNG RGBA (con alfa)`);
    assert.ok(G.POWER.dur[k] > 0 && G.POWER.names[k], k);
  }
});

test('dibujo de enemigos acorde con su choque (núcleo dentro del dibujo)', () => {
  assert.ok(G.FLYER.hit < G.FLYER.draw / 2 * 0.6);
  assert.ok(G.JELLY.hit < G.JELLY.draw / 2 * 0.6);
  assert.ok(G.DRONE.hit < G.DRONE.draw / 2 * 0.6);
});
