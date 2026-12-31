// Prueba de humo + capturas temáticas. Chrome headless + backend Python real.
// Uso: SHOTS_DIR=../shots-iris-chess node tests/smoke/smoke.mjs
import { createServer } from 'node:http';
import { readFile, mkdir, mkdtemp, writeFile } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { tmpdir } from 'node:os';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';
import { sdkJsonBytes } from '../../ui/sdk.js';

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright-core')); } catch {
  console.log('SKIP: falta playwright-core');
  process.exit(0);
}
const CHROME = process.env.CHROME_PATH || [
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
].find((p) => existsSync(p));
if (!CHROME) { console.log('SKIP: no encontré Chrome'); process.exit(0); }
const PY = process.env.PYTHON || 'python3';

const appDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const shots = process.env.SHOTS_DIR ? path.resolve(process.env.SHOTS_DIR) : null;
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json' };
const CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:";

const dataDir = await mkdtemp(path.join(tmpdir(), 'iris-chess-smoke-'));
const proc = spawn(PY, ['-B', path.join(appDir, 'tests', 'bridge.py'), dataDir], { stdio: ['pipe', 'pipe', 'inherit'] });
const waiting = [];
createInterface({ input: proc.stdout }).on('line', (line) => waiting.shift()?.(line));
let chain = Promise.resolve();
const send = (body) => (chain = chain.then(() => new Promise((resolve) => {
  waiting.push(resolve);
  proc.stdin.write(`${body}\n`);
})));

const readBody = (req) => new Promise((resolve) => { let b = ''; req.on('data', (c) => { b += c; }); req.on('end', () => resolve(b)); });
const server = createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  if (req.method === 'POST' && url.pathname === '/call') {
    const body = JSON.parse(await readBody(req));
    res.writeHead(200, { 'content-type': 'application/json' }).end(await send(JSON.stringify(body)));
    return;
  }
  let rel = decodeURIComponent(url.pathname);
  if (rel === '/' || rel === '/harness.html') rel = '/tests/smoke/harness.html';
  const file = path.join(appDir, rel);
  if (!file.startsWith(appDir)) { res.writeHead(403).end(); return; }
  try {
    const b = await readFile(file);
    res.writeHead(200, {
      'content-type': TYPES[path.extname(file)] || 'application/octet-stream',
      'content-security-policy': CSP,
    }).end(b);
  } catch { res.writeHead(404).end(rel); }
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}`;

// Llamada directa al backend a través del emulador de Core.
// caller: 'iris' (como Iris), 'ui' (como la ventana) o sin origen (preparación de la prueba,
// igual que un Iris QA15–QA17 que no envía caller).
async function iris(action, args, caller) {
  const out = JSON.parse(await send(JSON.stringify({ action, args, ...(caller ? { caller } : {}) })));
  if (!out.ok) throw new Error(out.error);
  return out.result;
}
async function rejected(action, args, caller) {
  const out = JSON.parse(await send(JSON.stringify({ action, args, caller })));
  return out.ok ? null : out.error;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 10000, what = 'condición') {
  const end = Date.now() + ms;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) throw new Error(`tiempo agotado esperando ${what}`);
    await sleep(100);
  }
}

if (shots) await mkdir(shots, { recursive: true });

const browser = await chromium.launch({
  executablePath: CHROME,
  headless: true,
  args: ['--no-sandbox', '--use-gl=angle', '--enable-webgl', '--ignore-gpu-blocklist'],
});
const errors = [];
let passed = 0;
const step = async (name, fn) => { await fn(); passed++; console.log(`ok - ${name}`); };

const page = await browser.newPage({ viewport: { width: 1390, height: 770 } });
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });

try {
  await step('cargar harness', async () => {
    await page.goto(base + '/tests/smoke/harness.html', { waitUntil: 'networkidle' });
    await until(() => page.evaluate(() => window.__ready === true), 10000, 'ready');
  });

  await step('nueva partida builtin', async () => {
    const r = await page.evaluate(() => window.__iris('new_game', {
      opponent: 'builtin', side: 'blancas', difficulty: 2,
    }));
    assert.equal(r.opponent, 'builtin');
    assert.ok(r.legal_count >= 20);
    assert.ok((r.legal_uci || '').split(' ').length >= 20);
    assert.deepEqual(r.legal, []);
    await page.evaluate(() => window.__app.refresh());
    await sleep(400);
  });

  await step('jugada humana e2e4 + respuesta', async () => {
    const r = await page.evaluate(() => window.__iris('move', {
      uci: 'e2e4', comment: 'Abro con el peón de rey', by: 'humano',
    }));
    assert.equal(r.ok, true);
    assert.ok(r.engine_move, 'builtin debería responder');
    assert.equal(r.last_comment, 'Abro con el peón de rey');
    await page.evaluate(() => window.__app.refresh());
    await sleep(500);
  });

  await step('tras una orden de la ventana, «Pista» y «Deshacer» vuelven a encenderse', async () => {
    // El panel se pintaba con la orden aún en curso y los dejaba apagados.
    const hint = page.getByRole('button', { name: 'Pista', exact: true });
    const undo = page.getByRole('button', { name: 'Deshacer', exact: true });
    await undo.click();
    await until(async () => (await iris('get_state', { include_legal: false })).ply === 0, 4000, 'deshacer');
    await until(() => hint.isEnabled(), 4000, '«Pista» encendida');
    await hint.click();
    await page.evaluate(() => window.__iris('move', { uci: 'e2e4', comment: '', by: 'humano' }));
    await page.evaluate(() => window.__app.refresh());
    await until(() => undo.isEnabled(), 4000, '«Deshacer» encendido');
  });

  await step('Iris rival arranca con control=ia', async () => {
    const s = await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 1 });
    assert.equal(s.control, 'ia');
    const black = await iris('new_game', { opponent: 'iris', side: 'negras', difficulty: 1 });
    assert.equal(black.control, 'ia');
    assert.equal(black.side_to_play, 'ia');
    assert.equal(black.legal_uci, '');
  });

  await step('prioridad humana sobre IA', async () => {
    await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 2 });
    await iris('set_control', { mode: 'humano' }, 'ui');
    await iris('move', { uci: 'e2e4', comment: '', by: 'humano' }, 'ui');
    const denied = await iris('move', { uci: 'e7e5', comment: 'hola', by: 'ia' }, 'iris');
    assert.equal(denied.error, 'humano_jugando');
    await iris('set_control', { mode: 'ia' }, 'ui');
    const ok = await iris('move', { uci: 'e7e5', comment: 'Tomo el centro', by: 'ia' }, 'iris');
    assert.equal(ok.ok, true);
    await page.evaluate(() => window.__app.refresh());
    await sleep(400);
  });

  const shot = async (name, setup) => {
    if (!shots) return;
    if (setup) await setup();
    await sleep(350);
    // Forzar un frame del canvas
    await page.evaluate(() => window.__app.refresh());
    await sleep(250);
    const file = path.join(shots, name + '.png');
    await page.screenshot({ path: file, type: 'png' });
    console.log('shot', file);
  };

  await step('capturas tema oscuro / claro / acentos / estilos', async () => {
    await iris('new_game', { opponent: 'humano', side: 'blancas', difficulty: 1 });
    await iris('move', { uci: 'e2e4', comment: '', by: 'humano' });
    await iris('move', { uci: 'e7e5', comment: '', by: 'humano' });
    await iris('move', { uci: 'g1f3', comment: '', by: 'humano' });
    await iris('move', { uci: 'b8c6', comment: '', by: 'humano' });
    await page.evaluate(() => window.__app.refresh());

    await shot('01-dark-tema-iris', async () => {
      await page.evaluate(() => {
        document.body.className = '';
        document.documentElement.style.setProperty('--iris-os-accent', '#2ee6ff');
        document.documentElement.style.setProperty('--iris-os-accent-2', '#ff3fd1');
      });
      await iris('set_style', { pieces: 'iris', board: 'tema' });
      await page.evaluate(() => window.__app.refresh());
    });

    await shot('02-light-tema-iris', async () => {
      await page.evaluate(() => { document.body.className = 'light'; });
      await page.evaluate(() => window.__app.refresh());
    });

    await shot('03-dark-accent-magenta-cristal', async () => {
      await page.evaluate(() => {
        document.documentElement.style.removeProperty('--iris-os-accent');
        document.documentElement.style.removeProperty('--iris-os-accent-2');
        document.body.className = 'accent-magenta';
        document.documentElement.style.setProperty('--iris-os-accent', '#ff3fd1');
        document.documentElement.style.setProperty('--iris-os-accent-2', '#ffcc4d');
      });
      await iris('set_style', { pieces: 'cristal', board: 'tema' });
      await page.evaluate(() => window.__app.refresh());
    });

    await shot('04-dark-neon-noche', async () => {
      await page.evaluate(() => {
        document.body.className = '';
        document.documentElement.style.setProperty('--iris-os-accent', '#2ee6ff');
      });
      await iris('set_style', { pieces: 'neon', board: 'noche' });
      await page.evaluate(() => window.__app.refresh());
    });

    await shot('05-light-facetas-madera', async () => {
      await page.evaluate(() => { document.body.className = 'light accent-lime'; });
      await iris('set_style', { pieces: 'facetas', board: 'madera' });
      await page.evaluate(() => window.__app.refresh());
    });

    await shot('06-ia-control', async () => {
      await page.evaluate(() => {
        document.body.className = '';
        document.documentElement.style.setProperty('--iris-os-accent', '#2ee6ff');
        document.documentElement.style.setProperty('--iris-os-accent-2', '#ff3fd1');
      });
      await iris('set_style', { pieces: 'iris', board: 'tema' });
      // Partida vs Iris en turno de la IA → banner «te toca»
      await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 1 });
      await iris('move', { uci: 'e2e4', comment: '', by: 'humano' });
      await page.evaluate(() => window.__app.refresh());
      const ban = await page.evaluate(() => {
        const b = document.querySelector('.ic-banner');
        return b && !b.hidden ? b.textContent : '';
      });
      assert.match(ban, /Le toca a Iris/);
      const status = await page.evaluate(() => document.querySelector('.ic-status')?.textContent || '');
      assert.match(status, /Turno de Iris/i);
      const badge = await page.evaluate(() => document.querySelector('.ic-badge')?.textContent || '');
      assert.match(badge, /Juega Iris/i);
    });

    // Turno humano vs Iris (control=ia): estado NO dice «Turno de Iris»
    await shot('13-human-turn-vs-iris', async () => {
      await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 1 });
      await page.evaluate(() => window.__app.refresh());
      const status = await page.evaluate(() => document.querySelector('.ic-status')?.textContent || '');
      assert.doesNotMatch(status, /Turno de Iris/i);
      const badge = await page.evaluate(() => document.querySelector('.ic-badge')?.textContent || '');
      assert.match(badge, /Juegas tú/i);
      const ban = await page.evaluate(() => {
        const b = document.querySelector('.ic-banner');
        return b && !b.hidden;
      });
      assert.equal(ban, false);
    });

    // Jugando negras vs Iris: Iris tiene blancas; sin legales; banner te toca
    await shot('14-black-vs-iris', async () => {
      await iris('new_game', { opponent: 'iris', side: 'negras', difficulty: 1 });
      await page.evaluate(() => window.__app.refresh());
      const st = await iris('get_state', { include_legal: true });
      assert.equal(st.control, 'ia');
      assert.equal(st.side_to_play, 'ia');
      assert.equal(st.legal_uci, '');
      const ban = await page.evaluate(() => {
        const b = document.querySelector('.ic-banner');
        return b && !b.hidden ? b.textContent : '';
      });
      assert.match(ban, /Le toca a Iris/);
      const badge = await page.evaluate(() => document.querySelector('.ic-badge')?.textContent || '');
      assert.match(badge, /Juega Iris/i);
    });

    // Close-ups: las 6 piezas alineadas por estilo (sin refresh/IA que pisen el lineup).
    await iris('set_control', { mode: 'humano' });
    const lineupFen = '8/8/8/8/1PNBRQK1/8/8/8 w - - 0 1';
    const closeup = async (name, piecesStyle, boardStyle, accent) => {
      await iris('set_style', { pieces: piecesStyle, board: boardStyle });
      await page.evaluate(() => window.__app.refresh()); // control=humano → sin aviso «te toca»
      await page.evaluate(({ piecesStyle, boardStyle, accent, fen }) => {
        document.body.className = '';
        document.documentElement.style.setProperty('--iris-os-accent', accent[0]);
        document.documentElement.style.setProperty('--iris-os-accent-2', accent[1]);
        const app = window.__app;
        // applyTheme vía paint sin pisar FEN: forzar tokens y estilos en el board directo.
        const cs = getComputedStyle(document.documentElement);
        const a = cs.getPropertyValue('--iris-os-accent').trim() || accent[0];
        const a2 = cs.getPropertyValue('--iris-os-accent-2').trim() || accent[1];
        const dark = !document.body.classList.contains('light')
          && !document.documentElement.classList.contains('light');
        const b = app._debug.getBoard();
        b.setTheme({ accent: a, accent2: a2, dark });
        b.setStyles(piecesStyle, boardStyle);
        b.setPosition(fen, null, [], null);
        b.setOrbit({ yaw: 0.22, pitch: 0.48, zoom: 0.42 });
      }, { piecesStyle, boardStyle, accent, fen: lineupFen });
      await sleep(450);
      // Reafirmar por si el intervalo de tema tocó algo (no debe tocar FEN).
      await page.evaluate((fen) => {
        const b = window.__app._debug.getBoard();
        b.setPosition(fen, null, [], null);
        b.setOrbit({ yaw: 0.22, pitch: 0.48, zoom: 0.42 });
      }, lineupFen);
      await sleep(200);
      const file = path.join(shots, name + '.png');
      const canvas = await page.$('canvas');
      await canvas.screenshot({ path: file, type: 'png' });
      console.log('shot', file);
    };
    if (shots) {
      await closeup('07-closeup-iris', 'iris', 'tema', ['#2ee6ff', '#ff3fd1']);
      await closeup('08-closeup-cristal', 'cristal', 'tema', ['#2ee6ff', '#ff3fd1']);
      await closeup('09-closeup-neon', 'neon', 'noche', ['#2ee6ff', '#ff3fd1']);
      await closeup('10-closeup-facetas', 'facetas', 'madera', ['#9dff4a', '#2ee6ff']);
    }

    // Barra superior agrupada (Nueva partida / Partida / Vista)
    await shot('11-topbar-groups', async () => {
      await page.evaluate(() => {
        document.body.className = '';
        document.documentElement.style.setProperty('--iris-os-accent', '#2ee6ff');
        document.documentElement.style.setProperty('--iris-os-accent-2', '#ff3fd1');
      });
      await iris('new_game', { opponent: 'humano', side: 'blancas', difficulty: 1 });
      await iris('set_style', { pieces: 'iris', board: 'tema' });
      await page.evaluate(() => window.__app.refresh());
      const labels = await page.evaluate(() =>
        [...document.querySelectorAll('.ic-group-label')].map((n) => n.textContent));
      assert.ok(labels.includes('Nueva partida'));
      assert.ok(labels.includes('Partida'));
      assert.ok(labels.includes('Vista'));
    });

    // Diálogo de promoción
    await shot('12-promo-dialog', async () => {
      await page.evaluate(() => {
        document.body.className = '';
        window.__app._debug.openPromo();
      });
      await sleep(200);
      const visible = await page.evaluate(() => {
        const p = document.querySelector('.ic-promo');
        return p && !p.hidden;
      });
      assert.equal(visible, true);
    });
  });

  await step('export PGN y tamaño get_state', async () => {
    await iris('new_game', { opponent: 'humano', side: 'blancas', difficulty: 1 });
    await iris('move', { uci: 'e2e4', comment: '', by: 'humano' });
    const pgn = await iris('export_pgn', {});
    assert.ok(pgn.pgn.includes('[Event'));
    assert.ok(pgn.pgn.includes('e4'));
    const st = await iris('get_state', { include_legal: true });
    const size = sdkJsonBytes(st); // json.dumps(ensure_ascii=True), como Core
    assert.ok(size < 32768, `get_state ${size} bytes`);
    assert.equal(st.legal.length, 0);
    assert.ok(st.legal_uci.split(' ').length >= 20);
  });

  await step('audience y caller: Core rechaza ops de la ventana pedidas por Iris', async () => {
    await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 1 }, 'ui');
    assert.equal(await rejected('set_style', { pieces: 'neon', board: 'noche' }, 'iris'), 'audience');
    assert.equal(await rejected('set_control', { mode: 'ia' }, 'iris'), 'audience');
    assert.equal(await rejected('undo', { plies: 1 }, 'iris'), 'audience');
    const fake = await iris('move', { uci: 'e2e4', comment: '', by: 'humano' }, 'iris');
    assert.equal(fake.error, 'origen_no_coincide');
    assert.equal(fake.ply, 0);
  });

  const snap = async (name, sel) => {
    if (!shots) return;
    await sleep(250);
    const file = path.join(shots, name + '.png');
    await (sel ? (await page.$(sel)) : page).screenshot({ path: file, type: 'png' });
    console.log('shot', file);
  };
  const askState = () => page.evaluate(() => ({
    banner: (() => { const b = document.querySelector('.ic-banner'); return b && !b.hidden ? b.textContent : ''; })(),
    button: (() => { const b = document.querySelector('.ic-ask'); return !!b && !b.hidden; })(),
    status: document.querySelector('.ic-ask-status')?.textContent || '',
    asks: window.__log.asks.length,
  }));

  // La lista nativa de un <select> abierto no sale en las capturas headless (es una
  // ventana aparte del navegador). Se comprueban los estilos calculados de select y
  // option (fondo opaco, contraste, color-scheme) y se captura la misma lista como
  // listbox (size = n.º de opciones), que usa los mismos estilos de option.
  // Colores calculados: rgb()/rgba() o color(srgb r g b [/ a]) (lo que da color-mix).
  const parse = (c) => {
    let m = c.match(/^rgba?\(([^)]+)\)$/);
    if (m) { const v = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return { rgb: v.slice(0, 3).map((x) => x / 255), a: v[3] ?? 1 }; }
    m = c.match(/^color\(srgb ([^)]+)\)$/);
    if (m) { const v = m[1].split(/[ /]+/).filter(Boolean).map(Number); return { rgb: v.slice(0, 3), a: v[3] ?? 1 }; }
    throw new Error('color no reconocido: ' + c);
  };
  const lum = (c) => {
    const [r, g, b] = parse(c).rgb.map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const opaque = (c) => parse(c).a === 1;
  await step('desplegables legibles en tema oscuro y claro (lista nativa)', async () => {
    for (const [cls, theme, scheme, name] of [['', 'dark', 'dark', '24-desplegable-oscuro'], ['light', 'light', 'light', '25-desplegable-claro']]) {
      await page.evaluate((c) => { document.body.className = c; }, cls);
      await until(async () => (await page.evaluate(() => document.querySelector('.ic-root').dataset.theme)) === theme, 5000, 'tema ' + theme);
      const info = await page.evaluate(() => [...document.querySelectorAll('.ic-root select')].map((sel) => {
        const cs = getComputedStyle(sel);
        return {
          scheme: cs.colorScheme, bg: cs.backgroundColor, color: cs.color,
          options: [...sel.options].map((o) => { const s = getComputedStyle(o); return { bg: s.backgroundColor, color: s.color, label: o.textContent }; }),
        };
      }));
      assert.ok(info.length >= 4, 'hay desplegables');
      for (const sel of info) {
        assert.equal(sel.scheme, scheme, JSON.stringify(sel));
        assert.ok(opaque(sel.bg), 'select con fondo opaco: ' + sel.bg);
        assert.ok(contrast(sel.bg, sel.color) >= 4.5, `select ${sel.color} sobre ${sel.bg}`);
        for (const o of sel.options) {
          assert.ok(opaque(o.bg), `option «${o.label}» con fondo opaco: ${o.bg}`);
          assert.ok(contrast(o.bg, o.color) >= 4.5, `option «${o.label}»: ${o.color} sobre ${o.bg} (${contrast(o.bg, o.color).toFixed(2)})`);
        }
      }
      // Lista abierta simulada: el desplegable de rival como listbox con todas sus opciones.
      await page.evaluate(() => {
        const sel = document.querySelector('.ic-root select');
        sel.dataset.prevSize = String(sel.size);
        sel.size = sel.options.length;
        sel.focus();
      });
      await snap(name, '.ic-top');
      await page.evaluate(() => {
        const sel = document.querySelector('.ic-root select');
        sel.size = Number(sel.dataset.prevSize) || 0; delete sel.dataset.prevSize; sel.blur();
      });
      console.log(`   ${theme}: ${info.length} desplegables; option ${info[0].options[0].color} sobre ${info[0].options[0].bg}, color-scheme ${info[0].scheme}`);
    }
    await page.evaluate(() => { document.body.className = ''; });
  });

  await step('desplegables cerrados legibles en IRIS real: vidrio y sin variables del host', async () => {
    // 0.3.1 tomaba el vidrio translúcido (blanco al 6 %) por tema claro: texto claro sobre rosa claro.
    for (const [cls, theme, name] of [
      ['glass', 'dark', '33-cerrado-vidrio-oscuro'],
      ['glass-light', 'light', '34-cerrado-vidrio-claro'],
      ['novars', 'dark', '35-cerrado-sin-variables'],
      ['novars-light', 'dark', '36-cerrado-sin-variables-fondo-blanco'],
    ]) {
      await page.evaluate((c) => { document.body.className = c; }, cls);
      await until(async () => (await page.evaluate(() => document.querySelector('.ic-root').dataset.theme)) === theme, 5000, `${cls} → ${theme}`);
      const info = await page.evaluate(() => [...document.querySelectorAll('.ic-root select')].map((sel) => {
        const cs = getComputedStyle(sel);
        return { bg: cs.backgroundColor, color: cs.color, fill: cs.webkitTextFillColor, appearance: cs.appearance, opacity: cs.opacity, text: sel.selectedOptions[0]?.textContent };
      }));
      assert.ok(info.length >= 4, 'hay desplegables');
      for (const sel of info) {
        assert.ok(opaque(sel.bg), `${cls}: fondo opaco ${sel.bg}`);
        assert.equal(sel.appearance, 'none');
        assert.equal(sel.opacity, '1');
        assert.equal(sel.fill, sel.color, `${cls}: -webkit-text-fill-color igual al color`);
        const c = contrast(sel.bg, sel.color);
        assert.ok(c >= 4.5, `${cls}: «${sel.text}» ${sel.color} sobre ${sel.bg} (${c.toFixed(2)})`);
      }
      await snap(name, '.ic-top');
      console.log(`   ${cls}: tema ${theme}; «${info[0].text}» ${info[0].color} sobre ${info[0].bg} (${contrast(info[0].bg, info[0].color).toFixed(2)})`);
    }
    await page.evaluate(() => { document.body.className = ''; });
    await until(async () => (await page.evaluate(() => document.querySelector('.ic-root').dataset.theme)) === 'dark', 5000, 'vuelta a oscuro');
  });

  await step('Iris empieza otra partida desde el chat: la ventana abierta se entera sola', async () => {
    await iris('new_game', { opponent: 'builtin', side: 'blancas', difficulty: 1 });
    await page.evaluate(() => window.__app.refresh());
    await iris('new_game', { opponent: 'iris', side: 'negras', difficulty: 1 });
    await until(() => page.evaluate(() => /Juega Iris/.test(document.querySelector('.ic-badge')?.textContent || '')), 8000, 'la ventana sigue con la partida vieja');
  });

  await step('«Avisar a Iris»: clic, Enter y Espacio envían una vez; estados', async () => {
    await page.evaluate(() => {
      document.body.className = '';
      document.querySelector('.ic-promo-cancel')?.click(); // cierra el diálogo de la captura 12
      window.__ask.mode = 'sent';
      window.__log.asks.length = 0;
    });
    await iris('set_style', { pieces: 'iris', board: 'tema' }, 'ui');
    await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 1 }, 'ui');
    await iris('move', { uci: 'e2e4', comment: '', by: 'humano' }, 'ui');
    await page.evaluate(() => window.__app.refresh());
    let a = await askState();
    assert.equal(a.button, true, JSON.stringify(a));
    assert.match(a.banner, /Le toca a Iris/);
    assert.equal(a.asks, 0, 'pintar no envía nada');
    const prepared = await page.evaluate(() => window.__app._debug.pendingAsk());
    assert.ok(prepared.text.length >= 1 && prepared.text.length <= 300 && !prepared.text.startsWith('/'));
    assert.match(prepared.text, /juegas con negras/);
    assert.match(prepared.text, /e2e4/);
    assert.ok(sdkJsonBytes(prepared.data) <= 4096);
    assert.equal(prepared.data.ply, 1);
    assert.equal(prepared.data.last_move_uci, 'e2e4');
    await snap('18-avisar-boton', '#win');

    // Clic real (Playwright = gesto de confianza).
    await page.click('.ic-ask');
    await until(async () => /enviado/.test((await askState()).status), 3000, 'enviado');
    a = await askState();
    assert.equal(a.asks, 1);
    const first = await page.evaluate(() => window.__log.asks[0]);
    assert.equal(first.activation, true);
    assert.deepEqual(first.result, { sent: true });
    assert.equal(first.text, prepared.text);
    await snap('19-avisar-enviado', '#win');

    // Enter → cancelado por la persona (un solo envío aunque Enter genere también «click»).
    await page.evaluate(() => { window.__ask.mode = 'cancelled'; });
    await page.focus('.ic-ask');
    await page.keyboard.press('Enter');
    await until(async () => /cancelado/.test((await askState()).status), 3000, 'cancelado');
    assert.equal((await askState()).asks, 2);
    await snap('20-avisar-cancelado', '#win');

    // Espacio → enviado (una vez).
    await page.evaluate(() => { window.__ask.mode = 'sent'; });
    await page.focus('.ic-ask');
    await page.keyboard.press(' ');
    await until(async () => /enviado/.test((await askState()).status), 3000, 'enviado con Espacio');
    assert.equal((await askState()).asks, 3);

    // Error de Iris → estado de error.
    await page.evaluate(() => { window.__ask.mode = 'throw'; });
    await page.click('.ic-ask');
    await until(async () => /no está disponible/.test((await askState()).status), 3000, 'error');
    assert.equal((await askState()).asks, 4);
    assert.equal((await askState()).status, 'No se pudo enviar: Iris no está disponible.');
    await snap('21-avisar-error', '#win');

    // Iris sin conexión y rechazo con el motivo de IRIS (nunca «(refused)»).
    const kindOf = () => page.evaluate(() => document.querySelector('.ic-ask-status')?.dataset.kind);
    await page.evaluate(() => { window.__ask.mode = 'offline'; });
    await page.click('.ic-ask');
    await until(async () => (await kindOf()) === 'offline', 3000, 'sin conexión');
    assert.equal((await askState()).status, 'Iris no está conectada ahora; revisa el chat.');
    assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.ic-ask-status')).color), 'rgb(255, 255, 255)');
    await snap('26-avisar-desconectada', '.ic-banner');
    await page.evaluate(() => { window.__ask.mode = 'refused'; });
    await page.click('.ic-ask');
    await until(async () => /no lo aceptó/.test((await askState()).status), 3000, 'rechazado');
    a = await askState();
    assert.equal(a.status, 'Iris no lo aceptó: Ya me avisaste hace un momento; espera un poco.');
    assert.doesNotMatch(a.status, /refused/);
    assert.equal(await kindOf(), 'error');
    // El banner es oscuro también en tema claro: el rojo claro sigue siendo legible.
    await page.evaluate(() => { document.body.className = 'light'; });
    await until(async () => (await page.evaluate(() => document.querySelector('.ic-root').dataset.theme)) === 'light', 5000, 'tema claro');
    const errColor = await page.evaluate(() => getComputedStyle(document.querySelector('.ic-ask-status')).color);
    assert.equal(errColor, 'rgb(255, 138, 138)');
    assert.ok(contrast(errColor, 'rgb(11, 15, 26)') >= 4.5);
    await snap('27-avisar-rechazado-claro', '.ic-banner');
    await page.evaluate(() => { document.body.className = ''; });
    assert.equal((await askState()).asks, 6);
    await page.evaluate(() => { window.__ask.mode = 'sent'; });

    // Ningún envío espontáneo: el sondeo (2,5 s) repinta pero nunca llama askIris.
    await sleep(3200);
    assert.equal((await askState()).asks, 6, 'los timers no llaman a askIris');
    // Y Core rechaza un askIris que no sale de un gesto (simulado aquí: desde un timer).
    const timer = await page.evaluate(() => window.__askFromTimer());
    assert.deepEqual(timer, { sent: false, reason: 'gesture' });
    await page.evaluate(() => { window.__log.asks.length = 0; });

    // Iris juega → el banner se va; nueva jugada humana → estado limpio para el nuevo turno.
    await iris('move', { uci: 'e7e5', comment: 'Simetría', by: 'ia' }, 'iris');
    await page.evaluate(() => window.__app.refresh());
    assert.equal((await askState()).banner, '');
    await iris('move', { uci: 'g1f3', comment: '', by: 'humano' }, 'ui');
    await page.evaluate(() => window.__app.refresh());
    a = await askState();
    assert.equal(a.button, true);
    assert.equal(a.status, '', 'estado de envío reiniciado en la jugada nueva');
  });

  await step('«Reiniciar partida»: confirma en línea y avisa a Iris desde el clic', async () => {
    const view = () => page.evaluate(() => ({
      confirm: !document.querySelector('.ic-confirm').hidden,
      restartShown: !document.querySelector('.ic-restart').hidden,
      notice: document.querySelector('.ic-notice')?.hidden ? '' : (document.querySelector('.ic-notice')?.textContent || ''),
      asks: window.__log.asks.length,
    }));
    await page.evaluate(() => { window.__ask.mode = 'sent'; window.__log.asks.length = 0; });
    const g0 = await iris('get_state', { include_legal: false }, 'iris');
    assert.equal(g0.opponent, 'iris');
    assert.ok(g0.ply > 0, 'partida empezada');
    // Partida en curso → pide confirmación (sin window.confirm) y no envía nada.
    page.once('dialog', (d) => { errors.push('diálogo nativo: ' + d.message()); void d.dismiss(); });
    await page.click('.ic-restart');
    let v = await view();
    assert.equal(v.confirm, true);
    assert.equal(v.restartShown, false);
    assert.equal(v.asks, 0);
    await snap('37-reiniciar-confirmar', '.ic-top');
    // «No» → nada cambia.
    await page.click('.ic-restart-no');
    v = await view();
    assert.equal(v.confirm, false);
    assert.equal((await iris('get_state', { include_legal: false }, 'iris')).ply, g0.ply);
    // Escape también cancela.
    await page.click('.ic-restart');
    await page.keyboard.press('Escape');
    assert.equal((await view()).confirm, false);
    // «Sí, reiniciar» → reinicia y avisa a Iris una vez desde ese clic.
    await page.click('.ic-restart');
    await page.click('.ic-restart-yes');
    await until(async () => /Mensaje enviado a Iris/.test((await view()).notice), 3000, 'aviso enviado');
    v = await view();
    assert.equal(v.notice, 'Partida reiniciada. Mensaje enviado a Iris.');
    assert.equal(v.asks, 1);
    const sent = await page.evaluate(() => window.__log.asks[0]);
    assert.equal(sent.activation, true);
    assert.deepEqual(sent.result, { sent: true });
    assert.equal(sent.text, 'Reinicié la partida de ajedrez; empezamos de nuevo. Juegas con negras. Abro yo.');
    assert.ok(sdkJsonBytes(sent.data) <= 4096);
    assert.equal(sent.data.event, 'restart');
    assert.equal(sent.data.game_id, g0.game_id + 1);
    assert.equal(sent.data.restarts, g0.restarts + 1);
    assert.equal(sent.data.ply, 0);
    // Iris lo ve con get_state.
    const g1 = await iris('get_state', { include_legal: false }, 'iris');
    assert.equal(g1.ply, 0);
    assert.equal(g1.game_id, g0.game_id + 1);
    assert.equal(g1.restarts, g0.restarts + 1);
    assert.equal(g1.restarted_by, 'ui');
    assert.deepEqual([g1.opponent, g1.human_side], [g0.opponent, g0.human_side]);
    assert.equal(g1.difficulty, g0.difficulty);
    await snap('38-reiniciar-avisado', '#win');
    // Sin partida empezada no pide confirmación; Iris sin conexión y rechazo se explican.
    await page.evaluate(() => { window.__ask.mode = 'offline'; });
    await page.click('.ic-restart');
    await until(async () => /no está conectada/.test((await view()).notice), 3000, 'sin conexión');
    v = await view();
    assert.equal(v.confirm, false);
    assert.equal(v.notice, 'Partida reiniciada. Iris no está conectada ahora; revisa el chat.');
    await page.evaluate(() => { window.__ask.mode = 'refused'; });
    await page.click('.ic-restart');
    await until(async () => /no lo aceptó/.test((await view()).notice), 3000, 'rechazado');
    v = await view();
    assert.equal(v.notice, 'Partida reiniciada. Iris no lo aceptó: Ya me avisaste hace un momento; espera un poco.');
    assert.doesNotMatch(v.notice, /refused/);
    assert.equal(await page.evaluate(() => document.querySelector('.ic-notice').dataset.kind), 'error');
    await snap('39-reiniciar-rechazado', '.ic-side');
    assert.equal(v.asks, 3);
    assert.equal((await iris('get_state', { include_legal: false }, 'iris')).restarts, g0.restarts + 3);
    // Contra el rival integrado: reinicia sin avisar a Iris.
    await page.evaluate(() => { window.__ask.mode = 'sent'; });
    await iris('new_game', { opponent: 'builtin', side: 'blancas', difficulty: 1 }, 'ui');
    await iris('move', { uci: 'd2d4', comment: '', by: 'humano' }, 'ui');
    await page.evaluate(() => window.__app.refresh());
    await page.click('.ic-restart');
    await page.click('.ic-restart-yes');
    await until(async () => (await view()).notice === 'Partida reiniciada.', 3000, 'reinicio builtin');
    assert.equal((await view()).asks, 3, 'contra el rival integrado no se avisa a Iris');
    const g2 = await iris('get_state', { include_legal: false }, 'iris');
    assert.deepEqual([g2.opponent, g2.ply, g2.restarts], ['builtin', 0, 1]);
    // Deja la partida como la esperaba el paso siguiente (Iris con su turno pendiente).
    await page.evaluate(() => { window.__log.asks.length = 0; });
    await iris('new_game', { opponent: 'iris', side: 'blancas', difficulty: 1 }, 'ui');
    await iris('move', { uci: 'e2e4', comment: '', by: 'humano' }, 'ui');
    await iris('move', { uci: 'e7e5', comment: '', by: 'ia' }, 'iris');
    await iris('move', { uci: 'g1f3', comment: '', by: 'humano' }, 'ui');
    await page.evaluate(() => window.__app.refresh());
  });

  await step('«Me rindo»: confirma en línea, termina la partida, avisa a Iris y se puede deshacer', async () => {
    const view = () => page.evaluate(() => ({
      confirm: !document.querySelector('.ic-resign-yes').closest('.ic-confirm').hidden,
      text: document.querySelector('.ic-resign-yes').closest('.ic-confirm').textContent,
      disabled: document.querySelector('.ic-resign').disabled,
      over: document.querySelector('.ic-over').hidden ? '' : document.querySelector('.ic-over').textContent,
      notice: document.querySelector('.ic-notice')?.hidden ? '' : (document.querySelector('.ic-notice')?.textContent || ''),
      asks: window.__log.asks.length,
    }));
    const g0 = await iris('get_state', { include_legal: false }, 'iris');
    assert.equal(g0.ply, 3);
    await page.evaluate(() => { window.__ask.mode = 'sent'; window.__log.asks.length = 0; });
    await page.click('.ic-resign');
    let v = await view();
    assert.equal(v.confirm, true);
    assert.match(v.text, /¿Te rindes\? Gana Iris\./);
    await snap('45-rendirse-confirmar', '#win');
    await page.click('.ic-resign-no');
    assert.equal((await view()).confirm, false);
    assert.equal((await iris('get_state', { include_legal: false }, 'iris')).status.over, false);
    // Las dos confirmaciones no se enciman.
    await page.click('.ic-resign');
    await page.click('.ic-restart');
    assert.equal((await view()).confirm, false);
    await page.click('.ic-restart-no');
    await page.click('.ic-resign');
    await page.click('.ic-resign-yes');
    await until(async () => /Mensaje enviado a Iris/.test((await view()).notice), 3000, 'aviso de rendición');
    v = await view();
    assert.equal(v.notice, 'Te rendiste. Mensaje enviado a Iris.');
    assert.match(v.over, /Te rendisteGanó Iris\./);
    assert.deepEqual([v.disabled, v.asks], [true, 1]);
    const sent = await page.evaluate(() => window.__log.asks[0]);
    assert.deepEqual([sent.activation, sent.data.event, sent.data.result], [true, 'resign', '0-1']);
    const g1 = await iris('get_state', { include_legal: true }, 'iris');
    assert.deepEqual([g1.status.reason, g1.resigned, g1.ply, g1.legal_uci], ['rendicion', 'blancas', 3, '']);
    await snap('46-rendirse-final', '#win');
    // «Ver el tablero», deshacer y volver a rendirse: la tarjeta sale otra vez.
    await page.click('.ic-over-close');
    await page.click('button:has-text("Deshacer")');
    await until(async () => (await view()).disabled === false, 3000, 'partida recuperada');
    assert.equal((await iris('get_state', { include_legal: false }, 'iris')).ply, 3);
    await page.click('.ic-resign');
    await page.click('.ic-resign-yes');
    await until(async () => /Te rendiste/.test((await view()).over), 3000, 'tarjeta otra vez');
    await page.click('.ic-over-close');
    await page.click('button:has-text("Deshacer")');
    await until(async () => (await view()).disabled === false, 3000, 'partida recuperada otra vez');
    await page.evaluate(() => { window.__log.asks.length = 0; });
  });

  await step('sin askIris (QA15–QA17): vuelve el texto «te toca»', async () => {
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp({ askIris: false }); });
    await until(() => page.evaluate(() => /te toca/.test(document.querySelector('.ic-banner')?.textContent || '')), 5000, 'banner antiguo');
    const a = await askState();
    assert.equal(a.button, false);
    assert.match(a.banner, /Escríbele a Iris en el chat: «te toca»/);
    const status = await page.evaluate(() => document.querySelector('.ic-status')?.textContent || '');
    assert.match(status, /te toca/);
    await snap('22-sin-askiris-texto', '#win');
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp(); });
    await until(() => page.evaluate(() => !!document.querySelector('.ic-ask') && !document.querySelector('.ic-ask').hidden), 5000, 'botón de nuevo');
  });

  await step('navigate() y openApp con datos', async () => {
    const r = await page.evaluate(() => [
      window.__app.navigate({ view: 'game' }),
      window.__app.navigate({ view: 'otra' }),
      window.__app.navigate('game'),
      window.__app.navigate([{ view: 'game' }]),
      window.__app.navigate({ view: 'game', extra: 1 }),
      window.__app.navigate({ action: 'new_game', opponent: 'nadie' }),
      window.__app.navigate({ opponent: 'humano' }),
      window.__app.navigate({}),
      window.__app.navigate(null),
    ]);
    assert.deepEqual(r, [true, false, false, false, false, false, false, false, false]);
    const ok = await page.evaluate(() => window.__app.navigate({ action: 'new_game', opponent: 'humano' }));
    assert.equal(ok, true);
    const ui = await page.evaluate(() => ({
      focused: document.activeElement?.tagName,
      value: document.activeElement?.value,
      notice: document.querySelector('.ic-notice')?.textContent,
    }));
    assert.deepEqual([ui.focused, ui.value], ['SELECT', 'humano']);
    assert.match(ui.notice, /Empezar/);
    // No empieza partida sola (sería destructivo).
    const st = await iris('get_state', { include_legal: false });
    assert.equal(st.opponent, 'iris');
    assert.equal(st.ply, 3);
    await snap('23-navigate-nueva-partida', '#win');

    // openApp hacia una ventana que todavía carga: navigate llega antes de mount().
    const early = await page.evaluate(() => {
      window.__harness.disposeApp();
      window.__harness.mountApp({ navigate: { action: 'new_game', opponent: 'builtin' } });
      return [window.__harness.navBeforeMount, document.activeElement?.value];
    });
    assert.deepEqual(early, [true, 'builtin']);
    const bad = await page.evaluate(() => {
      window.__harness.disposeApp();
      window.__harness.mountApp({ navigate: { view: 'otra' } });
      return window.__harness.navBeforeMount;
    });
    assert.equal(bad, false);

    // El widget abre la ventana con datos.
    await page.evaluate(() => { window.__log.opened.length = 0; });
    await page.click('.icw-open');
    const opened = await page.evaluate(() => window.__log.opened);
    assert.deepEqual(opened, [{ id: 'iris-chess', data: { view: 'game' } }]);
  });

  await step('ciclo de vida como IRIS: createApp/createWidget, ocultar, dispose sin fugas', async () => {
    const ex = await page.evaluate(() => window.__exports);
    assert.equal(ex.createApp, 'function');
    assert.equal(ex.createWidget, 'function');
    assert.ok(!ex.app.includes('default'), 'main.js no debe depender de export default');
    assert.ok(!ex.widget.includes('default'), 'widget.js no debe depender de export default');
    const live = () => page.evaluate(() => window.__live());

    await iris('new_game', { opponent: 'builtin', side: 'blancas', difficulty: 1 });
    await iris('move', { uci: 'e2e4', comment: '', by: 'humano' });
    await page.evaluate(() => {
      document.body.className = '';
      document.querySelector('.ic-promo-cancel')?.click();
      window.__app._debug.getBoard()?.resetCamera(false);
      return window.__app.refresh();
    });
    let l = await live();
    assert.equal(l.intervals, 2, 'visible: tema + sondeo ' + JSON.stringify(l));
    assert.equal(l.timeouts, 1, 'visible: sondeo del widget ' + JSON.stringify(l));
    assert.equal(l.webglAlive, 1);
    assert.ok(l.observers >= 1);

    // Ocultar (minimizar ventana / panel de widgets cerrado): nada de timers ni frames.
    await page.evaluate(() => { window.__harness.setAppVisible(false); window.__widget.setVisibility(false); });
    await sleep(150);
    l = await live();
    assert.equal(l.intervals, 0, 'oculta: ' + JSON.stringify(l));
    assert.equal(l.timeouts, 0, 'oculta: ' + JSON.stringify(l));
    assert.equal(l.rafs, 0, 'oculta: ' + JSON.stringify(l));
    const hiddenTimers = await page.evaluate(() => [window.__app._debug.timers(), window.__widget._debug.timers()]);
    assert.equal(hiddenTimers[0].poll, false);
    assert.equal(hiddenTimers[1].polling, false);

    // Volver a mostrar: se reanuda y el estado se conserva.
    await page.evaluate(() => { window.__harness.setAppVisible(true); window.__widget.setVisibility(true); });
    await until(() => page.evaluate(() => /Jugada 2/.test(document.querySelector('.icw-meta')?.textContent || '')), 5000, 'widget');
    l = await live();
    assert.equal(l.intervals, 2, 'reanudada: ' + JSON.stringify(l));
    assert.equal(l.timeouts, 1, 'reanudada: ' + JSON.stringify(l));
    if (shots) {
      await sleep(300);
      const f1 = path.join(shots, '15-host-app-y-widget.png');
      await page.screenshot({ path: f1, type: 'png' });
      console.log('shot', f1);
      const f2 = path.join(shots, '16-widget.png');
      await (await page.$('#widget')).screenshot({ path: f2, type: 'png' });
      console.log('shot', f2);
    }

    // dispose (dos veces: idempotente) + abort de la señal.
    const left = await page.evaluate(() => [window.__harness.disposeApp(), window.__harness.disposeWidget()]);
    assert.deepEqual(left, [0, 0], 'las raíces quedan vacías');
    await sleep(300);
    l = await live();
    assert.deepEqual(
      { intervals: l.intervals, timeouts: l.timeouts, rafs: l.rafs, observers: l.observers, webglAlive: l.webglAlive, listeners: l.listeners },
      { intervals: 0, timeouts: 0, rafs: 0, observers: 0, webglAlive: 0, listeners: 0 },
      'tras dispose: ' + JSON.stringify(l),
    );

    // Montar de nuevo (otra instancia, como al reabrir tras descargar) y volver a liberar.
    await page.evaluate(() => { window.__harness.mountApp(); window.__harness.mountWidget(); });
    await until(() => page.evaluate(() => {
      const t = document.querySelector('.ic-status')?.textContent || '';
      return t && t !== 'Cargando…';
    }), 5000, 'segundo montaje');
    await sleep(300);
    l = await live();
    assert.equal(l.webglAlive, 1, 'segundo montaje: ' + JSON.stringify(l));
    if (shots) {
      const f3 = path.join(shots, '17-remontada.png');
      await page.screenshot({ path: f3, type: 'png' });
      console.log('shot', f3);
    }
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.disposeWidget(); });
    await sleep(300);
    l = await live();
    assert.deepEqual(
      [l.intervals, l.timeouts, l.rafs, l.observers, l.webglAlive, l.listeners],
      [0, 0, 0, 0, 0, 0],
      'tras el segundo dispose: ' + JSON.stringify(l),
    );
  });

  await step('sin errores de consola', async () => {
    const real = errors.filter((e) => !/favicon|Deprecation/i.test(e));
    assert.equal(real.length, 0, real.join('\n'));
  });

  console.log(`PASS ${passed} pasos`);
} catch (err) {
  console.error('FAIL', err);
  if (shots) {
    try { await page.screenshot({ path: path.join(shots, 'FAIL.png') }); } catch {}
  }
  process.exitCode = 1;
} finally {
  await browser.close();
  proc.kill();
  server.close();
}
