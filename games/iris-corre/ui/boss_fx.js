import { BOSS, BOSS_MOVES, IRIS, WORLD, bossPos, bossTarget } from './game.js';

const MINT = '#71f5f0';
const WHITE = '#edfff9';
const DARK = '#13132b';
const IMPACT_DURATION = 0.48;

function diamond(ctx, x, y, w, h) {
  ctx.beginPath();
  ctx.moveTo(x, y - h); ctx.lineTo(x + w, y); ctx.lineTo(x, y + h); ctx.lineTo(x - w, y);
  ctx.closePath();
}

function glow(ctx, x, y, size, color) {
  const gradient = ctx.createRadialGradient(x, y, 0, x, y, size);
  gradient.addColorStop(0, color + '80');
  gradient.addColorStop(1, color + '00');
  ctx.fillStyle = gradient;
  ctx.fillRect(x - size, y - size, size * 2, size * 2);
}

function drawCore(ctx, sprite, x, y, time, name) {
  glow(ctx, x, y, 30, MINT);
  if (!sprite('jefeNucleo', x, y, 44, time * 1000)) {
    diamond(ctx, x, y, 13, 17);
    ctx.strokeStyle = MINT; ctx.fillStyle = '#11454f'; ctx.lineWidth = 2;
    ctx.fill(); ctx.stroke();
    diamond(ctx, x, y, 6, 9);
    ctx.fillStyle = WHITE; ctx.fill();
  }
  if (name) {
    ctx.fillStyle = DARK;
    ctx.fillRect(x - 30, y - 43, 60, 16);
    ctx.strokeStyle = MINT; ctx.lineWidth = 1;
    ctx.strokeRect(x - 30.5, y - 43.5, 61, 17);
    ctx.font = '800 10px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillStyle = WHITE; ctx.fillText('NÚCLEO', x, y - 34.5);
  }
}

function warnLane(ctx, x, y, color, reduced) {
  const left = IRIS.x + 22;
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = color + 'b0';
  ctx.setLineDash([7, 8]);
  ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(x, y); ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.moveTo(left + 5, y - 6); ctx.lineTo(left - 1, y); ctx.lineTo(left + 5, y + 6);
  ctx.stroke();
  if (!reduced) glow(ctx, x, y, 24, color);
}

function drawShot(ctx, sprite, { x, y, r, move }, time, reduced) {
  const color = BOSS_MOVES[move].color;
  if (!reduced) glow(ctx, x, y, 24, color);
  // La punta luminosa del láser coincide con el centro del choque; el extremo derecho es la estela.
  const laser = move === 'laser';
  if (sprite(laser ? 'jefeLaser' : 'jefePulso', x + (laser ? 31 : 0), y, laser ? 82 : 43, time * 1000)) return;
  ctx.lineWidth = 2;
  ctx.strokeStyle = color;
  ctx.fillStyle = color + '55';
  if (move === 'laser') {
    ctx.fillRect(x + 4, y - 6, 51, 12);
    ctx.lineWidth = 3;
    ctx.beginPath(); ctx.moveTo(x - 13, y); ctx.lineTo(x + 48, y); ctx.stroke();
    ctx.fillStyle = '#fff4fa'; ctx.fillRect(x - 14, y - 2, 32, 4);
    ctx.fillStyle = color + 'a0'; ctx.fillRect(x + 55, y - 2, 12, 4);
  } else {
    ctx.beginPath();
    for (let i = 0; i < 12; i++) {
      const a = Math.PI * i / 6 + time * 9;
      const n = i % 2 ? r * 0.72 : r * 1.23;
      ctx.lineTo(x + Math.cos(a) * n, y + Math.sin(a) * n);
    }
    ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.fillStyle = '#fff3c7'; ctx.fillRect(x - 4, y - 4, 8, 8);
    ctx.fillStyle = color + 'b0';
    ctx.fillRect(x + 22, y - 4, 5, 3);
    ctx.fillRect(x + 31, y + 2, 3, 3);
    ctx.fillRect(x + 40, y - 1, 3, 2);
  }
}

function drawReturn(ctx, sprite, p, y, motion, time) {
  const t = Math.min(1, motion);
  const xAt = n => IRIS.x + (p.x - IRIS.x) * n;
  const yAt = n => y + (p.y - y) * n - Math.sin(Math.PI * n) * 38;
  ctx.beginPath();
  ctx.moveTo(xAt(t), yAt(t));
  for (let i = 1; i <= 6; i++) {
    const n = Math.max(0, t - i * 0.035);
    ctx.lineTo(xAt(n), yAt(n));
  }
  ctx.strokeStyle = '#71f5f047'; ctx.lineWidth = 10; ctx.stroke();
  ctx.strokeStyle = '#71f5f0b0'; ctx.lineWidth = 3; ctx.stroke();
  drawCore(ctx, sprite, xAt(t), yAt(t), time, false);
}

function drawImpact(ctx, x, y, age, reduced) {
  const t = reduced ? 0.24 : age / IMPACT_DURATION;
  const r = 16 + t * 61;
  ctx.globalAlpha = 0.88 * (1 - t);
  ctx.lineWidth = 2;
  ctx.strokeStyle = MINT;
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = WHITE;
  for (let i = 0; i < 10; i++) {
    const a = Math.PI * i / 5;
    const d = r + (i % 2 ? 11 : -6);
    ctx.fillRect(x + Math.cos(a) * d - 2, y + Math.sin(a) * d - 2, 4, 4);
  }
}

export function drawBossEffects(ctx, game, impactAge, reduced, sprite) {
  const b = game.boss;
  if (!b) return;
  const p = bossPos(game);
  ctx.save();
  const move = BOSS_MOVES[b.move];
  if (b.phase === 'fight' && move) {
    const y = WORLD.ground - move.lift;
    const time = reduced ? 0 : b.elapsed;
    if (b.stage === 'warn') {
      if (move.core) drawCore(ctx, sprite, p.x - 44, y - 24, time, true);
      else warnLane(ctx, p.x - 44, y, move.color, reduced);
    } else if (b.stage === 'return') {
      drawReturn(ctx, sprite, p, y, b.elapsed / BOSS.counter, time);
    } else {
      const target = bossTarget(game);
      if (target?.core) {
        const arc = Math.cos(Math.PI * 0.5 * Math.min(1, b.elapsed / (BOSS.travel * 0.55))) * 24;
        drawCore(ctx, sprite, target.x, y - arc, time, target.x > IRIS.x + 46);
      } else if (target) drawShot(ctx, sprite, target, time, reduced);
    }
  }
  if (impactAge >= 0 && impactAge < IMPACT_DURATION) drawImpact(ctx, p.x, p.y, impactAge, reduced);
  ctx.restore();
}
