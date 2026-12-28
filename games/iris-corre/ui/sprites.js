/** Hojas de sprites derivadas de los GIF de Cristian (celdas de 128 × 140, pies en y = 134). */
export const SPRITES = {
  idle: { file: 'iris-idle.png', frames: 6, ms: 240, loop: true },
  run: { file: 'iris-run.png', frames: 9, ms: 90, loop: true },
  jump: { file: 'iris-jump.png', frames: 4, ms: 150, loop: false },
  hurt: { file: 'iris-hurt.png', frames: 6, ms: 140, loop: false },
  virus: { file: 'virus.png', frames: 6, ms: 190, loop: true, cell: 96 },          // 0.3.0: mira a la izquierda
  chip: { file: 'chip.png', frames: 6, ms: 180, loop: true, cell: 64 },
  escudo: { file: 'escudo.png', frames: 6, ms: 180, loop: true, cell: 64 },
  // 0.3.0: enemigos nuevos (GIF de Cristian, ya miran a la izquierda, hacia Iris).
  volador: { file: 'volador.png', frames: 6, ms: 120, loop: true, cell: 96 },
  saltarin: { file: 'saltarin.png', frames: 6, ms: 140, loop: true, cw: 112, ch: 80 },
  dron: { file: 'dron.png', frames: 6, ms: 110, loop: true, cw: 112, ch: 80 },
  jefe: { file: 'jefe.png', frames: 6, ms: 140, loop: true, cell: 192 },
  jefeNucleo: { file: 'jefe-nucleo.png', frames: 8, ms: 80, loop: true, cw: 44, ch: 52 },
  jefePulso: { file: 'jefe-pulso.png', frames: 8, ms: 80, loop: true, cell: 48 },
  jefeLaser: { file: 'jefe-laser.png', frames: 8, ms: 80, loop: true, cw: 100, ch: 20 },
};
/** Iconos de poderes (PNG fijos de Cristian; se animan en código: flotan y brillan). */
export const ICONS = {
  iman: { file: 'pu-iman.png', size: 64, glow: '#ff3fd2' },
  reloj: { file: 'pu-reloj.png', size: 64, glow: '#2ee6f0' },
  alas: { file: 'pu-alas.png', size: 64, glow: '#2ee6f0' },
};
/**
 * Fondo de Cristian (2172 × 724): recortado a 2172 × 640, escalado a 2036 × 600 (2× del mundo)
 * y partido en dos capas que se repiten en horizontal.
 */
export const CELL = { w: 128, h: 140, feet: 134 };
export const BG = {
  w: 2036, worldW: 1018, k: 2,                        // píxeles de imagen por unidad de mundo
  city: { file: 'fondo-ciudad.png', h: 424, y: 0, speed: 0.25 },    // cielo y ciudad: lenta
  floor: { file: 'fondo-suelo.png', h: 176, y: 212, speed: 1 },     // baranda y suelo: al paso de Iris
  ground: 241,                                         // borde superior del suelo: pies de Iris
};
/**
 * 0.3.0: zonas (fondos de Cristian). Cada capa: ancho y alto en píxeles de imagen (k = 2 por
 * unidad de mundo), y = borde superior en el mundo, speed = parallax. Se repiten en horizontal;
 * los pies de Iris (y = 241) pisan el suelo de cada dibujo. Detalle en tests/assets/sprites-origen.json.
 */
export const ZONES = [
  { id: 'ciudad', layers: [
    { file: BG.city.file, w: BG.w, h: BG.city.h, y: BG.city.y, speed: BG.city.speed },
    { file: BG.floor.file, w: BG.w, h: BG.floor.h, y: BG.floor.y, speed: BG.floor.speed },
  ] },
  { id: 'tejados', layers: [
    { file: 'fondo-tejados-alto.png', w: 1878, h: 460, y: 0, speed: 0.3 },
    { file: 'fondo-tejados-suelo.png', w: 1839, h: 140, y: 230, speed: 1 },
  ] },
  { id: 'metro', layers: [
    { file: 'fondo-metro-alto.png', w: 2126, h: 406, y: 0, speed: 0.3 },
    { file: 'fondo-metro-suelo.png', w: 2151, h: 194, y: 203, speed: 1 },
  ] },
  { id: 'servidor', layers: [
    { file: 'fondo-servidor-alto.webp', w: 2089, h: 450, y: 0, speed: 0.3 },
    { file: 'fondo-servidor-suelo.png', w: 2127, h: 150, y: 225, speed: 1 },
  ] },
];
export const ZONE_K = 2;
export function frameAt(anim, ms) {
  const a = SPRITES[anim];
  const i = Math.floor(Math.max(0, ms) / a.ms);
  return a.loop ? i % a.frames : Math.min(i, a.frames - 1);
}
/** Tamaño de celda de una tira. */
export function cellOf(name) {
  const s = SPRITES[name];
  return { w: s.cw || s.cell || CELL.w, h: s.ch || s.cell || CELL.h };
}
