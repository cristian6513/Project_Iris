// Prueba de humo + capturas temáticas. Chrome headless + backend Python real.
// Uso: SHOTS_DIR=../shots-huerto node tests/smoke/smoke.mjs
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
import { auditProfile } from './contrast.mjs';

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

const dataDir = await mkdtemp(path.join(tmpdir(), 'huerto-smoke-'));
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
const $ = (sel) => page.locator(sel);
const st = () => page.evaluate(() => window.__app._debug.state);
const plotAttr = (n, a) => page.evaluate(([n, a]) => document.querySelector(`.hi-plot[data-plot="${n}"]`)?.dataset[a], [n, a]);
async function cmd(body) {
  const out = JSON.parse(await send(JSON.stringify(body)));
  if (!out.ok) throw new Error(out.error);
  return out.result;
}
async function shot(name, sel = 'body') {
  if (!shots) return;
  await sleep(350);
  const file = path.join(shots, name);
  if (sel === 'body') await page.screenshot({ path: file });
  else await page.locator(sel).screenshot({ path: file });
  console.log('   captura', file);
}
const refreshAll = () => page.evaluate(async () => { await window.__app.refresh(); });

try {
  await step('cargar banco de pruebas', async () => {
    await page.goto(base + '/tests/smoke/harness.html', { waitUntil: 'networkidle' });
    await until(() => page.evaluate(() => window.__ready === true), 10000, 'ready');
    await until(() => page.evaluate(() => document.querySelector('.hi-root')?.dataset.loaded === 'true'), 10000, 'estado');
    const ex = await page.evaluate(() => window.__exports);
    assert.deepEqual(ex.app, ['createApp']);
    assert.deepEqual(ex.widget, ['createWidget']);
    assert.equal(await $('.hi-plot').count(), 6);
    assert.equal(await $('.hi-coins-n').textContent(), '30');
    assert.equal(await $('.hi-ask').isVisible(), true);
    assert.match(await $('.hi-foot').textContent(), /te aviso cuando madure algo de 30 min o más/);
    assert.equal(await page.evaluate(() => window.__app._debug.timers), 1);
  });

  await step('sembrar con el ratón: Chispa no gasta avisos de IRIS', async () => {
    await $('.hi-plot[data-plot="1"] .hi-plot-act').click();
    await $('[data-fk="plant-chispa"]').click();
    await until(async () => (await plotAttr(1, 'stage')) === 'semilla', 5000, 'semilla');
    assert.match(await $('.hi-banner').textContent(), /Sembraste/);
    const n = await cmd({ cmd: 'notices' });
    assert.deepEqual(n.pending, []);
    assert.deepEqual(n.log, []);   // ni pedido ni cancelación
    await sleep(400);
    assert.doesNotMatch(await $('.hi-plot[data-plot="1"] .hi-plot-time').textContent(), /aviso/);
    assert.equal(await $('.hi-notice-hint').isVisible(), false);
    assert.equal((await st()).seeds.chispa, 2);
  });

  await step('Nubecilla (40 min) sí lleva aviso', async () => {
    await $('#hi-tab-tienda').click();
    await $('[data-fk="buy1-nubecilla"]').click();
    await until(async () => (await st()).seeds.nubecilla === 1, 5000, 'semilla de nubecilla');
    assert.equal((await st()).coins, 8);
    await $('.hi-plot[data-plot="3"] .hi-plot-act').click();
    await $('[data-fk="plant-nubecilla"]').click();
    await until(async () => (await plotAttr(3, 'stage')) === 'semilla', 5000, 'nubecilla');
    const n = await cmd({ cmd: 'notices' });
    assert.deepEqual(n.pending.map((x) => x.key), ['parcela_3']);
    await until(async () => /aviso \d/.test(await $('.hi-plot[data-plot="3"] .hi-plot-time').textContent()), 5000, 'hora del aviso');
    assert.equal(await $('.hi-notice-hint').isVisible(), false);
  });

  await step('regar adelanta el aviso (misma clave: no cuenta como nuevo)', async () => {
    const before = (await cmd({ cmd: 'notices' })).pending[0].at;
    await $('.hi-plot[data-plot="3"] .hi-plot-act').click(); // «Regar»
    await until(async () => (await st()).plots[2].watered, 5000, 'regada');
    const after = (await cmd({ cmd: 'notices' })).pending[0].at;
    assert.ok(after < before, `${after} < ${before}`);
  });

  await step('Iris siembra (caller iris, by iris) y la ventana lo muestra al refrescar', async () => {
    const r = await iris('plant', { plot: 2, crop: 'chispa', by: 'iris' }, 'iris');
    assert.match(r.message, /Iris sembró/);
    assert.equal(await rejected('buy_seeds', { crop: 'chispa', amount: 1 }, 'iris') !== null, true);
    const bad = await iris('plant', { plot: 4, crop: 'chispa', by: 'persona' }, 'iris');
    assert.equal(bad.error, 'origen_no_coincide');
    await refreshAll();
    assert.equal(await plotAttr(2, 'stage'), 'semilla');
    assert.equal(await $('.hi-plot[data-plot="2"] .hi-badge-iris').count(), 1);
    assert.deepEqual((await cmd({ cmd: 'notices' })).pending.map((x) => x.key), ['parcela_3']);
  });

  await step('madurar con la ventana cerrada: el aviso queda en Core', async () => {
    await page.evaluate(() => window.__harness.setAppVisible(false));
    assert.equal(await page.evaluate(() => window.__app._debug.timers), 0);
    const { now_ms: backendNow } = await cmd({ cmd: 'advance', seconds: 1805 });
    const n = await cmd({ cmd: 'notices' });
    assert.deepEqual(n.pending.map((x) => x.key), ['parcela_3']);
    assert.ok(n.pending.every((x) => x.at <= backendNow), 'aviso vencido: Core lo entregaría con la ventana cerrada');
    await page.evaluate(() => window.__harness.setAppVisible(true));
    await until(async () => (await plotAttr(1, 'stage')) === 'lista', 5000, 'lista');
    await until(async () => (await plotAttr(3, 'stage')) === 'lista', 5000, 'nubecilla lista');
    assert.equal(await $('.hi-plot[data-plot="1"] .hi-plot-act').textContent(), 'Cosechar');
    assert.equal(await $('.hi-notice-hint').isVisible(), false);
    await shot('huerto-01-maduro.png', '#win');
  });

  await step('cosechar y vender desde la cesta', async () => {
    await $('.hi-plot[data-plot="1"] .hi-plot-act').click();
    await until(async () => (await plotAttr(1, 'stage')) === 'vacia', 5000, 'vacía');
    assert.equal((await st()).basket.chispa, 1);
    await $('#hi-tab-cesta').click();
    await $('[data-fk="sell1-chispa"]').click();
    await until(async () => (await st()).coins === 15, 5000, 'monedas');
    assert.equal(await $('.hi-coins-n').textContent(), '15');
  });

  await step('tienda: comprar semillas', async () => {
    await $('#hi-tab-tienda').click();
    await $('[data-fk="buy1-chispa"]').click();
    await until(async () => (await st()).seeds.chispa === 2, 5000, 'semilla de chispa');
    assert.equal((await st()).coins, 11);
    // El foco se conserva tras rehacer el panel.
    assert.equal(await page.evaluate(() => document.activeElement?.dataset.fk), 'buy1-chispa');
    await $('[data-fk="buy1-lunabaya"]').click();
    await until(async () => (await st()).seeds.lunabaya === 1, 5000, 'semilla');
    assert.equal((await st()).coins, 1);
    await shot('huerto-02-tienda.png', '#win');
  });

  await step('teclado: flechas entre parcelas y pestañas', async () => {
    await $('.hi-plot[data-plot="1"] .hi-plot-main').focus();
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.evaluate(() => document.activeElement?.dataset.fk), 'plot-2');
    await page.keyboard.press('ArrowDown');
    assert.equal(await page.evaluate(() => document.activeElement?.dataset.fk), 'plot-5');
    assert.equal(await page.evaluate(() => window.__app._debug.selected), 5);
    await $('#hi-tab-tienda').focus();
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.evaluate(() => window.__app._debug.section), 'cesta');
  });

  await step('«Cuidar con Iris»: solo con un clic real y datos válidos', async () => {
    await sleep(3200); // que caduque el gesto de los clics anteriores
    const r = await page.evaluate(() => window.__askFromTimer());
    assert.equal(r.reason, 'gesture');
    await $('.hi-ask').click();
    await until(async () => (await $('.hi-ask-status').getAttribute('data-kind')) === 'sent', 5000, 'enviado');
    const asks = await page.evaluate(() => window.__log.asks);
    const a = asks[asks.length - 1];
    assert.match(a.text, /^Mira mi Huerto de Iris:/);
    assert.ok(a.text.length <= 300);
    assert.ok(sdkJsonBytes(a.data) <= 4096);
    assert.equal(a.data.app, 'huerto-de-iris');
    assert.equal(a.result.sent, true);
    // Iris responde: cuidado diario.
    const care = await iris('iris_cuidar', { nota: 'Regué la lunabaya y dejé una semilla de regalo.' }, 'iris');
    assert.equal(care.ok, true);
    assert.equal(await rejected('iris_cuidar', { nota: '' }, 'ui') !== null, true);
    await refreshAll();
    assert.match(await $('.hi-iris-line').textContent(), /Regué la lunabaya/);
    // Cancelado, Iris sin conexión, rechazo con el motivo de IRIS y excepción
    const askAs = async (mode, kind) => {
      await page.evaluate((m) => { window.__ask.mode = m; }, mode);
      await $('.hi-ask').click();
      await until(async () => (await $('.hi-ask-status').getAttribute('data-kind')) === kind, 5000, mode);
      return $('.hi-ask-status').textContent();
    };
    assert.equal(await askAs('cancelled', 'cancelled'), 'Envío cancelado.');
    const off = await askAs('offline', 'offline');
    assert.equal(off, 'Iris no está conectada ahora; revisa el chat.');
    await shot('huerto-10-iris-desconectada.png', '.hi-top');
    const refused = await askAs('refused', 'error');
    assert.match(refused, /Iris no lo aceptó: Ya me pediste ayuda hace un momento/);
    assert.doesNotMatch(refused, /\(refused\)/);
    assert.match(await askAs('throw', 'error'), /Iris no está disponible/);
    await page.evaluate(() => { window.__ask.mode = 'sent'; });
  });

  await step('widget: resumen, sin redibujar si nada cambió, abre la parcela', async () => {
    await page.evaluate(() => { window.__harness.disposeWidget(); window.__harness.mountWidget(); });
    await until(() => page.evaluate(() => window.__widget._debug.renders === 1), 5000, 'widget');
    const r0 = await page.evaluate(() => window.__widget._debug.renders);
    await page.evaluate(() => { window.__widget.setVisibility(false); window.__widget.setVisibility(true); });
    await sleep(400);
    assert.equal(await page.evaluate(() => window.__widget._debug.renders), r0);
    assert.equal(await $('.hiw-cell').count(), 6);
    await $('.hiw-cell[data-plot="2"]').click();
    const opened = await page.evaluate(() => window.__log.opened);
    assert.deepEqual(opened[opened.length - 1], { id: 'huerto-de-iris', data: { plot: 2 } });
    await shot('huerto-03-widget.png', '#widget');
  });

  await step('reiniciar pide confirmación; cancelar no borra nada', async () => {
    await page.evaluate(() => { window.__confirm.value = false; });
    await $('[data-fk="reset"]').click();
    await sleep(300);
    const c = await page.evaluate(() => window.__log.confirms);
    assert.equal(c.length, 1);
    assert.deepEqual(Object.keys(c[0]).sort(), ['cancelLabel', 'confirmLabel', 'message', 'question', 'title']);
    assert.equal((await st()).coins, 1);
    await page.evaluate(() => { window.__confirm.value = true; });
    await $('[data-fk="reset"]').click();
    await until(async () => (await st()).coins === 30, 5000, 'reinicio');
    assert.deepEqual((await cmd({ cmd: 'notices' })).pending, []);
    assert.ok((await cmd({ cmd: 'notices' })).log.some((e) => e[0] === 'cancelled' && e[1] === 'parcela_3'));
  });

  await step('IRIS rechaza un aviso (cuota agotada): la ventana lo dice con calma', async () => {
    await cmd({ cmd: 'quota', limit: 0 });
    await $('#hi-tab-tienda').click();
    await $('[data-fk="buy1-nubecilla"]').click();
    await until(async () => (await st()).seeds.nubecilla === 1, 5000, 'semilla de nubecilla');
    await $('.hi-plot[data-plot="1"] .hi-plot-act').click();
    await $('[data-fk="plant-nubecilla"]').click();
    await until(async () => (await plotAttr(1, 'stage')) === 'semilla', 5000, 'nubecilla');
    const n = await cmd({ cmd: 'notices' });
    assert.deepEqual(n.pending, []);
    assert.deepEqual(n.log[n.log.length - 1], ['quota', 'parcela_1']);
    await until(() => $('.hi-notice-hint').isVisible(), 5000, 'pista');
    const hint = await $('.hi-notice-hint').textContent();
    assert.match(hint, /no aceptó el aviso de la parcela 1/);
    assert.match(hint, /Pásate a mirarla tú/);
    assert.match(await $('.hi-plot[data-plot="1"] .hi-plot-time').textContent(), /sin aviso/);
    await shot('huerto-09-aviso-rechazado.png', '#win');
    // con cuota, regar vuelve a pedirlo y la pista desaparece
    await cmd({ cmd: 'quota', limit: 30 });
    await $('.hi-plot[data-plot="1"] .hi-plot-act').click(); // «Regar»
    await until(async () => (await st()).plots[0].watered, 5000, 'regada');
    await until(async () => !(await $('.hi-notice-hint').isVisible()), 5000, 'sin pista');
    assert.deepEqual((await cmd({ cmd: 'notices' })).pending.map((x) => x.key), ['parcela_1']);
  });

  // ---- Escaparate: un huerto avanzado para las capturas (se escribe el archivo de datos como fixture).
  await step('escaparate: huerto avanzado', async () => {
    const now = (await cmd({ cmd: 'advance', seconds: 0 })).now_ms;
    const P = (crop, startAgo, grow, extra = {}) => ({ crop, planted_ms: now - startAgo * 1000, ready_ms: now - startAgo * 1000 + grow * 1000, watered: false, iris: false, ...extra });
    const showcase = {
      version: 1, coins: 186,
      seeds: { chispa: 4, lunabaya: 3, nubecilla: 1, campanilla: 1, cristalina: 0 },
      basket: { chispa: 6, lunabaya: 2, nubecilla: 1, campanilla: 0, cristalina: 0 },
      plots: [
        P('cristalina', 21000, 21600 * 0.75, { watered: true }),
        P('lunabaya', 700, 600),
        P('campanilla', 3000, 7200),
        P('nubecilla', 600, 2400, { iris: true, watered: true }),
        P('chispa', 20, 120),
        { crop: '', planted_ms: 0, ready_ms: 0, watered: false, iris: false },
      ],
      upgrades: { aspersor: true, cesta: false, semillero: false },
      harvested: { chispa: 31, lunabaya: 9, nubecilla: 3, campanilla: 1, cristalina: 0 },
      auto: { chispa: 0, lunabaya: 0, nubecilla: 0, campanilla: 0, cristalina: 0 },
      iris_day: '', iris_helps: 4,
      notes: [{ text: 'La nubecilla va bien; la regué y te dejé dos semillas de lunabaya.', kind: 'cuidado', at_ms: now - 600000 }],
      notice_plots: [],
      updated_ms: now,
    };
    await writeFile(path.join(dataDir, 'huerto.json'), JSON.stringify(showcase));
    // Avisos reales en Core para las parcelas largas (como si se hubieran sembrado desde la ventana).
    await iris('water', { plot: 3, by: 'persona' }, 'ui');
    await page.evaluate(() => {
      window.__harness.disposeWidget(); window.__harness.mountWidget();
      window.__harness.disposeApp(); window.__harness.mountApp({ navigate: { plot: 3 } });
    });
    await until(() => page.evaluate(() => window.__app._debug.selected === 3), 5000, 'parcela 3');
    await until(async () => (await plotAttr(1, 'stage')) === 'lista', 5000, 'escaparate');
    await sleep(600);
    await shot('huerto-04-escaparate.png');
    await shot('huerto-05-ventana.png', '#win');
  });

  await step('tema claro', async () => {
    await page.evaluate(() => document.body.classList.add('light'));
    await shot('huerto-06-claro.png');
    await page.evaluate(() => document.body.classList.remove('light'));
  });

  await step('navigate({ plot }) hacia una ventana que aún carga', async () => {
    await page.evaluate(() => window.__harness.disposeApp());
    const ok = await page.evaluate(() => { window.__harness.mountApp({ navigate: { plot: 4 } }); return window.__harness.navBeforeMount; });
    assert.equal(ok, true);
    await until(() => page.evaluate(() => document.querySelector('.hi-root')?.dataset.loaded === 'true'), 5000, 'carga');
    await until(() => page.evaluate(() => window.__app._debug.selected === 4), 5000, 'parcela 4');
    assert.equal(await page.evaluate(() => document.activeElement?.dataset.fk), 'plot-4');
    assert.equal(await page.evaluate(() => window.__app.navigate({ section: 'mejoras' })), true);
    assert.equal(await page.evaluate(() => window.__app._debug.section), 'mejoras');
    await shot('huerto-07-mejoras.png', '#win');
    assert.equal(await page.evaluate(() => window.__app.navigate({ plot: 9 })), false);
    assert.match(await $('.hi-banner').textContent(), /No se pudo abrir ese lugar/);
  });

  await step('Iris antiguo (QA15–QA17): sin botón ni avisos', async () => {
    await page.evaluate(() => window.__harness.disposeApp());
    await page.evaluate(() => window.__harness.mountApp({ legacy: true }));
    await until(() => page.evaluate(() => document.querySelector('.hi-root')?.dataset.loaded === 'true'), 5000, 'carga');
    assert.equal(await $('.hi-ask').isVisible(), false);
    assert.match(await $('.hi-foot').textContent(), /no programa avisos/);
  });

  await step('pantalla estrecha', async () => {
    await page.setViewportSize({ width: 760, height: 900 });
    await page.evaluate(() => { const w = document.getElementById('win'); w.style.width = '700px'; w.style.height = '860px'; });
    await sleep(300);
    const overflow = await page.evaluate(() => { const r = document.querySelector('.hi-root'); return r.scrollWidth - r.clientWidth; });
    assert.ok(overflow <= 1, `desborde ${overflow}`);
    await shot('huerto-08-estrecha.png', '#win');
    await page.evaluate(() => { const w = document.getElementById('win'); w.style.width = ''; w.style.height = ''; });
    await page.setViewportSize({ width: 1390, height: 770 });
  });

  await step('contraste ≥ 4.5 con cristal, cristal claro y sin variables (también estados de color)', async () => {
    // Muestras de los textos de color de estado, por si el huerto no los tiene en pantalla ahora.
    await page.evaluate(() => {
      const box = document.createElement('div'); box.id = 'contrast-samples'; box.style.cssText = 'display:flex;gap:8px';
      box.innerHTML = '<span class="hi-ask-status" data-kind="error">Iris no está disponible</span><span class="hi-ask-status" data-kind="sent">Pedido enviado</span>'
        + '<span class="hi-owned-tag">Comprada</span><span class="hi-badge hi-badge-iris">Iris</span><button class="hi-link">enlace</button>';
      document.querySelector('.hi-root').prepend(box);
    });
    for (const profile of ['glass', 'glass-light', 'novars', 'novars-light']) {
      const r = await auditProfile(page, profile, ['#win *', '#widget *']);
      assert.ok(r.n > 20, `${profile}: pocos textos medidos (${r.n})`);
      assert.deepEqual(r.bad, [], `${profile}: contraste < 4.5`);
      console.log(`   ${profile}: ${r.n} textos, mínimo ${r.min}`);
    }
    await page.evaluate(() => document.getElementById('contrast-samples').remove());
  });

  await step('acciones rápidas: regar y cosechar todo desde la ventana', async () => {
    await cmd({ action: 'reset', args: {}, caller: 'ui' });
    for (const plot of [1, 2]) await cmd({ action: 'plant', args: { plot, crop: 'chispa', by: 'persona' }, caller: 'ui' });
    await page.evaluate(() => window.__app.refresh());
    await page.getByRole('button', { name: 'Regar todas las parcelas que necesitan agua', exact: true }).click();
    await until(async () => (await cmd({ action: 'get_state', args: {}, caller: 'ui' })).plots.slice(0, 2).every((p) => p.watered), 5000, 'riego completo');
    await cmd({ cmd: 'advance', seconds: 200 });
    await page.evaluate(() => window.__app.refresh());
    await page.getByRole('button', { name: 'Cosechar todo (2)', exact: true }).click();
    await until(async () => (await cmd({ action: 'get_state', args: {}, caller: 'ui' })).plots.every((p) => !p.crop), 5000, 'cosecha completa');
  });


  await step('metas: recompensa una sola vez y plantas nuevas', async () => {
    const before = await cmd({ action: 'get_state', args: {}, caller: 'ui' });
    assert.ok(before.crops.some((c) => c.id === 'azucena'));
    assert.ok(before.crops.some((c) => c.id === 'aurora'));
    await page.getByRole('tab', { name: /Metas/ }).click();
    await page.locator('[data-fk="goal-sembrar"]').click();
    await until(async () => (await cmd({ action: 'get_state', args: {}, caller: 'ui' })).goals.find((g) => g.id === 'sembrar').claimed, 5000, 'meta recogida');
    assert.equal((await cmd({ action: 'get_state', args: {}, caller: 'ui' })).coins, before.coins + 5);
    assert.equal(await page.locator('[data-fk="goal-sembrar"]').isDisabled(), true);
    await shot('v03-metas.png');
  });


  await step('copias locales: descargar, cancelar y restaurar sin IA', async () => {
    const askCount = await page.evaluate(() => window.__log.asks.length);
    await page.locator('.iris-data-tools > summary').click();
    const pending = page.waitForEvent('download'); pending.catch(() => {});
    await page.getByRole('button', { name: 'Guardar copia', exact: true }).click();
    const download = await pending;
    const raw = await readFile(await download.path());
    const value = JSON.parse(raw.toString('utf-8'));
    assert.equal(value.schema, 'iris.app-backup/v1');
    assert.ok(Object.keys(value.files).length > 0);
    assert.ok(!JSON.stringify(value).includes('FileSystemFileHandle'));
    await until(async () => /Copia lista/.test(await page.locator('.iris-data-status').textContent()), 10000, 'copia');
    await page.evaluate(() => { window.__confirm.value = false; });
    await page.locator('.iris-data-tools input[data-backup-file]').first().setInputFiles({ name: 'copia.json', mimeType: 'application/json', buffer: raw });
    await until(async () => /cancelada/.test(await page.locator('.iris-data-status').textContent()), 10000, 'cancelación');
    await page.evaluate(() => { window.__confirm.value = true; });
    await page.locator('.iris-data-tools input[data-backup-file]').first().setInputFiles({ name: 'copia.json', mimeType: 'application/json', buffer: raw });
    await until(async () => /Copia restaurada/.test(await page.locator('.iris-data-status').textContent()), 10000, 'restauración');
    assert.equal(await page.evaluate(() => window.__log.asks.length), askCount);
    for (const profile of ['glass', 'glass-light', 'novars', 'novars-light']) {
      const contrast = await auditProfile(page, profile, ['.iris-data-tools *'], 100);
      assert.ok(contrast.n >= 4); assert.deepEqual(contrast.bad, [], profile + ': contraste del menú');
    }
    await page.evaluate(() => document.body.classList.remove('light'));
    await shot('v03-copias.png');
    await page.locator('.iris-data-tools > summary').click();
  });

  await step('dispose limpia temporizadores y escuchas', async () => {
    const left = await page.evaluate(() => window.__harness.disposeApp());
    assert.equal(left, 0);
    const wl = await page.evaluate(() => window.__harness.disposeWidget());
    assert.equal(wl, 0);
    await sleep(200);
    const live = await page.evaluate(() => window.__live());
    assert.equal(live.intervals, 0, JSON.stringify(live));
    assert.equal(live.timeouts, 0, JSON.stringify(live));
    assert.equal(live.listeners, 0, JSON.stringify(live));
    assert.equal(live.observers, 0, JSON.stringify(live));
  });

  assert.deepEqual(errors, []);
  console.log(`\n${passed} pasos OK`);
} catch (err) {
  console.error('FALLO:', err);
  console.error('errores de página:', errors);
  if (shots) await page.screenshot({ path: path.join(shots, 'huerto-fallo.png') }).catch(() => {});
  process.exitCode = 1;
} finally {
  await browser.close();
  server.close();
  proc.stdin.end();
}
