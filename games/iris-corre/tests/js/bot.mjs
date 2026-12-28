// Jugador automático con búsqueda: en cada decisión simula, sin generar obstáculos nuevos,
// varias secuencias de entrada (nada, agacharse, salto corto/largo, doble salto) y elige la
// primera que sobrevive 1,25 s (casi dos saltos). Si nunca muere, ningún patrón generado es imposible.
import * as G from '../../ui/game.js';

function clone(g) {
  const c = { ...g, rand: () => 0.5, events: [] };
  c.viruses = g.viruses.map((v) => ({ ...v }));
  c.chips = g.chips.map((v) => ({ ...v }));
  c.items = g.items.map((v) => ({ ...v }));
  c.power = { ...g.power }; c.passed = { ...g.passed }; c.reto = { ...g.reto };
  c.boss = g.boss ? { ...g.boss } : null;
  c.nextAt = 1e9; c.nextBossAt = 1e12;
  return c;
}
const WAITS = [0.5, 0.35, 0.2, 0.1, 0];
const PLANS = [
  { name: 'nada', acts: [] },                       // mantener lo que se está haciendo
  { name: 'soltar', acts: [[0, 'unduck'], [0, 'release']] },
  ...WAITS.flatMap((w) => [
    { name: `salto@${w}`, acts: [[0, 'unduck'], [w, 'jump']] },
    { name: `salto-corto@${w}`, acts: [[0, 'unduck'], [w, 'jump'], [w + 0.07, 'release']] },
    { name: `agacharse@${w}`, acts: [[0, 'release'], [w, 'duck'], [w + 0.45, 'unduck']] },
  ]),
  { name: 'agacharse-largo', acts: [[0, 'duck'], [0.8, 'unduck']] },
  { name: 'doble', acts: [[0, 'jump'], [0.3, 'jump']] },
  { name: 'doble-tarde', acts: [[0, 'jump'], [0.45, 'jump']] },
];
function apply(g, a) {
  if (a === 'jump') { G.duck(g, false); G.press(g, 0); }
  else if (a === 'release') G.release(g);
  else if (a === 'duck') { G.release(g); G.duck(g, true); }
  else if (a === 'unduck') G.duck(g, false);
}
/** Aplica las acciones del plan cuyo tiempo ya llegó (por fotograma, igual en simulación y en juego). */
function due(state, elapsed) {
  while (state.i < state.plan.acts.length && state.plan.acts[state.i][0] <= elapsed + 1e-9) { apply(state.g, state.plan.acts[state.i][1]); state.i++; }
}
function survives(g, plan, horizon, dt) {
  const s = clone(g);
  const st = { g: s, plan, i: 0 };
  const n = Math.round(horizon / dt);
  for (let i = 0; i < n; i++) {
    due(st, i * dt);
    G.update(s, dt, 0);
    if (s.state !== 'running' || s.events.includes('shieldBreak')) return i;
  }
  return n;
}
function danger(g) {
  return g.viruses.some((v) => { const x = G.realX(v); return x > G.IRIS.x - 60 && x < G.IRIS.x + 760; });
}
// El bot del jefe usa las mismas señales de altura y el mismo margen de reacción que el jugador.
function playBoss(g) {
  const b = g.boss;
  const until = b.stage === 'travel' ? (G.BOSS.travel - b.elapsed) / g.slow : Infinity;
  const duck = (b.move === 'laser' || b.move === 'duckCore') && until <= 0.24;
  G.duck(g, duck);
  if (!duck && g.grounded && until <= 0.27 && until > 0) G.press(g);
}

/** Devuelve { g, deaths }; every = fotogramas entre decisiones. */
export function runBot({ seed, seconds, fps = 120, viewW = G.WORLD.w, every = 3, setup } = {}) {
  const g = G.createGame({ seed }); G.setView(g, viewW); G.start(g); setup?.(g);
  let st = null, wait = 0, deaths = '', f0 = 0;
  const dt = 1 / fps, H = 1.25, full = Math.round(H / dt);
  for (let i = 0; i < seconds * fps && g.state === 'running'; i++) {
    if (wait <= 0) {
      wait = every;
      if (g.boss?.phase === 'fight') st = null;
      else if (danger(g)) {
        let best = null, bestT = -1;
        for (const p of PLANS) {
          if (p.name.startsWith('doble') && !(g.power.alas > 0)) continue;
          const t = survives(g, p, H, dt);
          if (t > bestT) { best = p; bestT = t; }
          if (t >= full) break;
        }
        st = { g, plan: best, i: 0 }; f0 = i;
      } else { st = null; G.duck(g, false); G.release(g); }
    }
    wait -= 1;
    if (g.boss?.phase === 'fight') playBoss(g);
    else if (st) due(st, (i - f0) * dt);
    G.update(g, dt, i * dt * 1000);
    if (g.state !== 'running') deaths = `t=${g.t.toFixed(2)} score=${g.score} boss=${g.boss?.phase} plan=${st?.plan.name}`;
  }
  return { g, deaths };
}
