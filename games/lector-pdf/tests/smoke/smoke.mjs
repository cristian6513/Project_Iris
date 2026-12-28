// Prueba de humo + capturas. Chrome headless + backend Python real (tests/bridge.py).
// Uso: SHOTS_DIR=../shots-lector-pdf node tests/smoke/smoke.mjs
//   PYTHON=python  (en Windows, si python3 es el alias de Microsoft Store)
//   PLAYWRIGHT_CORE=/ruta/a/node_modules/playwright-core  CHROME_PATH=/ruta/a/chrome
import { createServer } from 'node:http';
import { readFile, mkdir, mkdtemp } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { tmpdir } from 'node:os';
import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';
import { sdkJsonBytes } from '../../ui/sdk.js';
import { PDFDocument, PDFName } from '../../ui/pdf-lib.min.js';
import { auditProfile } from './contrast.mjs';

const require = createRequire(import.meta.url);
let chromium;
for (const id of [process.env.PLAYWRIGHT_CORE, 'playwright-core', '/tmp/pwtest/node_modules/playwright-core'].filter(Boolean)) {
  try { ({ chromium } = require(id)); break; } catch { /* siguiente */ }
}
if (!chromium) { console.log('SKIP: falta playwright-core'); process.exit(0); }
const CHROME = process.env.CHROME_PATH || [
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
].find((p) => existsSync(p));
if (!CHROME) { console.log('SKIP: no encontré Chrome'); process.exit(0); }
const PY = process.env.PYTHON || 'python3';

const appDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const fx = (n) => path.join(appDir, 'tests', 'fixtures', n);
const shots = process.env.SHOTS_DIR ? path.resolve(process.env.SHOTS_DIR) : null;
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.pdf': 'application/pdf' };
// Sin red: todo sale del propio origen. worker-src para el worker de pdf.js.
const CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; worker-src 'self' blob:";

const dataDir = await mkdtemp(path.join(tmpdir(), 'lector-smoke-'));
const proc = spawn(PY, ['-B', path.join(appDir, 'tests', 'bridge.py'), dataDir], { stdio: ['pipe', 'pipe', 'inherit'] });
const waiting = [];
createInterface({ input: proc.stdout }).on('line', (line) => waiting.shift()?.(line));
let chain = Promise.resolve();
const send = (body) => (chain = chain.then(() => new Promise((resolve) => {
  waiting.push(resolve);
  proc.stdin.write(`${body}\n`);
})));

const readBody = (req) => new Promise((resolve) => { let b = ''; req.on('data', (c) => { b += c; }); req.on('end', () => resolve(b)); });
const external = [];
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
    res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'content-security-policy': CSP }).end(b);
  } catch { res.writeHead(404).end(rel); }
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}`;

async function iris(action, args, caller = 'iris') {
  const out = JSON.parse(await send(JSON.stringify({ action, args, caller })));
  if (!out.ok) throw new Error(out.error);
  return out.result;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 15000, what = 'condición') {
  const end = Date.now() + ms;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) throw new Error(`tiempo agotado esperando ${what}`);
    await sleep(100);
  }
}

if (shots) await mkdir(shots, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--no-sandbox'] });
const errors = [];
let passed = 0;
const step = async (name, fn) => {
  await fn();
  // Ningún «null» / «undefined» suelto en la interfaz (hijos nulos colados en el DOM).
  const stray = await page.evaluate(() => ['#win', '#widget'].map((q) => document.querySelector(q)?.innerText || '').join('\n').split('\n').filter((l) => /^(null|undefined)+$/.test(l.trim())));
  assert.deepEqual(stray, [], `texto «null» en la interfaz tras «${name}»`);
  passed++; console.log(`ok - ${name}`);
};

const ctx = await browser.newContext({ viewport: { width: 1400, height: 780 }, acceptDownloads: true });
const page = await ctx.newPage();
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); else if (process.env.SMOKE_DEBUG) console.log('   [consola]', m.text().slice(0, 300)); });
page.on('request', (r) => { if (!r.url().startsWith(base) && !/^(data|blob):/.test(r.url())) external.push(r.url()); });
const $ = (sel) => page.locator(sel);
const dbg = (k) => page.evaluate((k) => window.__app._debug[k], k);
const asks = () => page.evaluate(() => window.__log.asks.map((a) => ({ text: a.text, data: a.data, result: a.result })));
async function shot(name, sel = 'body') {
  if (!shots) return;
  await sleep(400);
  const file = path.join(shots, name);
  if (sel === 'body') await page.screenshot({ path: file });
  else await page.locator(sel).screenshot({ path: file });
  console.log('   captura', file);
}
const banner = () => $('.lp-banner-text').textContent();
const pageEl = (i) => $(`.lp-page[data-i="${i}"]`);
async function waitDoc(n) {
  await until(() => page.evaluate((n) => window.__app._debug.doc?.paginas === n && document.querySelector('.lp-page canvas.lp-canvas') != null, n), 20000, `PDF de ${n} páginas`);
  await until(() => page.evaluate(() => document.querySelectorAll('.lp-page .textLayer span').length > 5), 15000, 'capa de texto');
}
async function pickFile(trigger, file) {
  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), trigger()]);
  await chooser.setFiles(file);
}
async function download(trigger) {
  const [dl] = await Promise.all([page.waitForEvent('download'), trigger()]);
  const file = path.join(dataDir, `dl-${Date.now()}-${dl.suggestedFilename()}`);
  await dl.saveAs(file);
  return { name: dl.suggestedFilename(), bytes: new Uint8Array(await readFile(file)) };
}
async function goPage(n) {
  await $('.lp-pagein').fill(String(n));
  await $('.lp-pagein').press('Enter');
  await until(() => page.evaluate((n) => { const v = window.__app._debug.viewOf(n - 1); return v?.state === 'done'; }, n), 15000, `página ${n} dibujada`);
  await sleep(250);
}
async function pageAt(i, x, y) { const b = await pageEl(i).boundingBox(); return [b.x + x, b.y + y]; }
async function clickPage(i, x, y) { const [px, py] = await pageAt(i, x, y); await page.mouse.click(px, py); }
async function dragOverSpan(i, re) {
  const box = await page.evaluate(({ i, re }) => {
    const sp = [...document.querySelectorAll(`.lp-page[data-i="${i}"] .textLayer span`)].find((s) => new RegExp(re).test(s.textContent));
    const r = sp?.getBoundingClientRect();
    return r && { x: r.left, y: r.top, w: r.width, h: r.height };
  }, { i, re });
  assert.ok(box, `sin texto ${re}`);
  await page.mouse.move(box.x + 2, box.y + box.h / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.w * 0.5, box.y + box.h / 2, { steps: 4 });
  await page.mouse.move(box.x + box.w - 2, box.y + box.h / 2, { steps: 4 });
  await page.mouse.up();
}
const annotsOf = async (key) => (await dbg('annots'))[key] || [];
const lastAsk = async () => (await asks()).at(-1);
const tool = (t) => $(`.lp-tool[data-tool="${t}"]`).click();
const button = (name, scope = '.lp-root') => page.locator(scope).getByRole('button', { name, exact: true }).first();

try {
  await page.goto(`${base}/tests/smoke/harness.html`);
  await until(() => page.evaluate(() => window.__ready === true), 10000, 'arranque');

  await step('exporta createApp/createWidget; pantalla vacía y widget vacío', async () => {
    const ex = await page.evaluate(() => window.__exports);
    assert.equal(ex.createApp, 'function');
    assert.equal(ex.createWidget, 'function');
    await until(() => $('.lp-empty h2').isVisible(), 5000, 'pantalla vacía');
    assert.match(await $('.lp-empty').textContent(), /Guardar una copia/);
    await until(async () => /Abrir Lector PDF/.test(await $('#widget').textContent()), 5000, 'widget');
    assert.equal(await $('.lp-root').getAttribute('data-theme'), 'dark');
    await shot('lector-00-vacio.png');
  });

  await step('abre un PDF con el selector clásico (<input type=file>) y dibuja solo lo visible', async () => {
    await pickFile(() => button('Abrir PDF', '.lp-empty').click(), fx('ejemplo.pdf'));
    await waitDoc(5);
    assert.equal(await $('.lp-root').getAttribute('data-hasdoc'), 'true');
    assert.match(await $('.lp-nav').textContent(), /\/ 5/);
    assert.equal(await $('.lp-docname').textContent(), 'ejemplo.pdf');
    assert.ok((await dbg('rendered')) <= 3, `demasiadas páginas dibujadas: ${await dbg('rendered')}`);
    assert.equal(await $('.lp-page').count(), 5);
    const s = await iris('get_state', {}, 'ui');
    assert.equal(s.recientes[0].nombre, 'ejemplo.pdf');
    assert.equal(s.recientes[0].paginas, 5);
    const briefs = await page.evaluate(() => window.__log.briefs);
    assert.ok(briefs.some((b) => /ejemplo\.pdf/.test(b)), 'setBrief con el PDF');
    await shot('lector-01-lector-oscuro.png');
    await $('.lp-reading-focus').click();
    assert.equal(await $('.lp-root').getAttribute('data-focus'), 'true');
    assert.equal(await $('.lp-top').isVisible(), false);
    assert.equal(await $('.lp-reading-focus').textContent(), 'Mostrar controles');
    await shot('lp-focus-reading.png', '#win');
    await page.keyboard.press('Escape');
    assert.equal(await $('.lp-root').getAttribute('data-focus'), 'false');
    assert.equal(await $('.lp-top').isVisible(), true);
    await page.keyboard.press('f');
    assert.equal(await $('.lp-root').getAttribute('data-focus'), 'true');
    await $('.lp-reading-focus').click();
    assert.equal(await $('.lp-root').getAttribute('data-focus'), 'false');

  });

  await step('navegar, zoom y ajuste', async () => {
    await goPage(4);
    assert.equal(await dbg('cur'), 3);
    const z0 = await dbg('zoom');
    await page.getByRole('button', { name: 'Acercar' }).click();
    await until(async () => (await dbg('zoom')) > z0, 5000, 'zoom');
    await $('.lp-nav select.lp-select').selectOption('pagina');
    await until(async () => (await dbg('zoom')) < z0, 5000, 'ajuste a página');
    await $('.lp-nav select.lp-select').selectOption('ancho');
    await sleep(300);
    await goPage(1);
  });

  await step('buscar (Ctrl+F) con resultados marcados', async () => {
    await $('.lp-pages').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('Control+f');
    await until(() => $('.lp-side input[type=search]').isVisible(), 5000, 'panel buscar');
    await $('.lp-side input[type=search]').fill('vapor');
    await button('Buscar', '.lp-side').click();
    await until(async () => (await dbg('search')).n >= 4, 15000, 'resultados');
    assert.ok(await $('.lp-hit-btn').count() >= 4);
    await $('.lp-hit-btn').nth(1).click();
    await until(() => page.evaluate(() => document.querySelectorAll('.textLayer .lp-hit').length > 0), 8000, 'marcas');
    await shot('lector-02-buscar.png');
    await page.getByRole('button', { name: 'Cerrar panel' }).click();
  });

  await step('modo oscuro: invertir las páginas', async () => {
    await page.getByRole('button', { name: 'Invertir colores de las páginas' }).click();
    assert.equal(await $('.lp-root').getAttribute('data-invert'), 'true');
    const f = await page.evaluate(() => getComputedStyle(document.querySelector('.lp-paint')).filter);
    assert.match(f, /invert/);
    await shot('lector-03-invertido.png');
    await page.getByRole('button', { name: 'Invertir colores de las páginas' }).click();
    assert.equal(await $('.lp-root').getAttribute('data-invert'), 'false');
    assert.equal((await iris('get_state', {}, 'ui')).ajustes.invertir, false);
  });

  await step('editar: resaltar, subrayar, nota, dibujo, texto y firma', async () => {
    await goPage(1);
    await $('.lp-tab[data-mode="editar"]').click();
    assert.equal(await $('.lp-toolrow').isVisible(), true);
    // resaltar seleccionando texto (ratón real) → barra de selección
    await dragOverSpan(0, 'El agua de la Tierra');
    await until(() => $('.lp-selbar').isVisible(), 5000, 'barra de selección');
    await button('Resaltar', '.lp-selbar').click();
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'hl'), 5000, 'resaltado');
    // subrayar
    await dragOverSpan(0, 'sin fin lo llamamos');
    await until(() => $('.lp-selbar').isVisible(), 5000, 'barra de selección 2');
    await button('Subrayar', '.lp-selbar').click();
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'ul'), 5000, 'subrayado');
    // nota
    await tool('note');
    await clickPage(0, 560, 120);
    await $('.lp-pop textarea').fill('Repasar las cuatro etapas.');
    await button('Guardar', '.lp-pop').click();
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'note' && a.text === 'Repasar las cuatro etapas.'), 5000, 'nota');
    // dibujo a mano
    await tool('ink');
    const [x0, y0] = await pageAt(0, 120, 430);
    await page.mouse.move(x0, y0); await page.mouse.down();
    for (let k = 1; k <= 12; k++) await page.mouse.move(x0 + k * 18, y0 + Math.sin(k / 2) * 20);
    await page.mouse.up();
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'ink'), 5000, 'dibujo');
    // texto
    await tool('txt');
    await clickPage(0, 80, 500);
    await $('.lp-pop textarea').fill('Leído en clase · ¡repasar!');
    await button('Añadir', '.lp-pop').click();
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'txt'), 5000, 'texto');
    // firma dibujada (se guarda en el backend, solo en este equipo)
    await tool('sig');
    await until(() => $('.lp-dialog canvas.lp-firma-canvas').isVisible(), 5000, 'diálogo de firma');
    const cb = await $('.lp-firma-canvas').boundingBox();
    await page.mouse.move(cb.x + 40, cb.y + 110); await page.mouse.down();
    for (let k = 1; k <= 20; k++) await page.mouse.move(cb.x + 40 + k * 16, cb.y + 110 - Math.sin(k / 2.5) * 45);
    await page.mouse.up();
    await button('Guardar firma', '.lp-dialog').click();
    await until(async () => (await iris('get_state', {}, 'ui')).firma?.tipo === 'dibujo', 5000, 'firma guardada');
    await until(async () => (await $('.lp-dialog').count()) === 0, 5000, 'diálogo cerrado');
    await clickPage(0, 420, 600);
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'sig'), 5000, 'firma puesta');
    // firma escrita
    await button('Mi firma…', '.lp-toolrow').click();
    await $('.lp-dialog .lp-tab[data-t="texto"]').click();
    await $('.lp-dialog input[aria-label="Firma escrita"]').fill('Cristian B.');
    await button('Guardar firma', '.lp-dialog').click();
    await until(async () => (await iris('get_state', {}, 'ui')).firma?.tipo === 'texto', 5000, 'firma escrita');
    await until(async () => (await $('.lp-dialog').count()) === 0, 5000, 'diálogo cerrado');
    await clickPage(0, 420, 680);
    await until(async () => (await annotsOf('0:0')).some((a) => a.t === 'txt' && a.font === 'cursiva'), 5000, 'firma escrita puesta');
    const n = (await annotsOf('0:0')).length;
    assert.equal(n, 7);
    // deshacer / rehacer
    await page.getByRole('button', { name: 'Deshacer (Ctrl+Z)' }).click();
    assert.equal((await annotsOf('0:0')).length, n - 1);
    await page.getByRole('button', { name: 'Rehacer (Ctrl+Y)' }).click();
    assert.equal((await annotsOf('0:0')).length, n);
    await tool('sel');
    await page.getByRole('button', { name: 'Anotaciones' }).click();
    await until(async () => (await $('.lp-ann').count()) === n, 5000, 'lista de anotaciones');
    await shot('lector-04-anotaciones.png');
    await page.getByRole('button', { name: 'Cerrar panel' }).click();
  });

  await step('rellenar el formulario AcroForm', async () => {
    await goPage(5);
    await until(() => $('.lp-field[data-field="nombre"]').isVisible(), 8000, 'campos');
    await $('.lp-field[data-field="nombre"]').fill('Ana Pérez');
    await $('select.lp-field[data-field="curso"]').selectOption({ label: 'Segundo' });
    await $('.lp-field[data-field="terminado"]').check();
    await $('.lp-field[data-field="nivel"]').nth(1).check();
    await $('.lp-field[data-field="comentario"]').fill('Me gustó la parte de las nubes.');
    await $('.lp-field[data-field="comentario"]').blur();
    const f = await dbg('form');
    assert.equal(f.nombre, 'Ana Pérez');
    assert.equal(f.terminado, true);
    assert.ok(f.nivel);
    assert.ok(f.curso);
    await shot('lector-05-formulario.png');
  });

  await step('«Guardar una copia» sin selector nativo → descarga con todo dentro', async () => {
    const { name, bytes } = await download(() => button('Guardar una copia', '.lp-top').click());
    assert.match(name, /ejemplo.*copia.*\.pdf$/);
    const pdf = await PDFDocument.load(bytes);
    assert.equal(pdf.getPageCount(), 5);
    const form = pdf.getForm();
    assert.equal(form.getTextField('nombre').getText(), 'Ana Pérez');
    assert.equal(form.getCheckBox('terminado').isChecked(), true);
    assert.equal(form.getRadioGroup('nivel').getSelected(), 'normal');
    assert.equal(form.getDropdown('curso').getSelected()[0], 'Segundo');
    const annots = pdf.getPage(0).node.Annots();
    const subs = annots ? annots.asArray().map((r) => String(pdf.context.lookup(r).get(PDFName.of('Subtype')))) : [];
    assert.ok(subs.includes('/Text'), `sin nota: ${subs}`);
    assert.ok(bytes.length > 8000);
    await until(async () => /descargada/.test(await banner()), 5000, 'aviso de descarga');
    assert.equal(await dbg('dirty'), false);
  });

  await step('«Guardar una copia» con selector nativo (simulado) y cancelación', async () => {
    await page.evaluate(() => window.__pickers({ save: true }));
    await button('Guardar una copia', '.lp-top').click();
    await until(() => page.evaluate(() => window.__saved.length === 1), 10000, 'copia escrita');
    assert.match(await banner(), /Copia guardada como «ejemplo \(copia\)\.pdf»|Copia guardada como/);
    const saved = await page.evaluate(() => window.__saved[0]);
    assert.equal((await PDFDocument.load(new Uint8Array(saved.bytes))).getPageCount(), 5);
    await page.evaluate(() => window.__pickers({ save: 'cancel' }));
    await button('Guardar una copia', '.lp-top').click();
    await until(async () => /cancelado/.test(await banner()), 5000, 'cancelado');
    await page.evaluate(() => window.__pickers({}));
    assert.equal(await $('.lp-top').getByRole('button', { name: 'Guardar en el original' }).isVisible(), false);
  });

  await step('organizar: girar, mover, arrastrar, eliminar, unir, dividir y extraer', async () => {
    await $('.lp-tab[data-mode="organizar"]').click();
    await until(async () => (await $('.lp-card').count()) === 5, 5000, 'tarjetas');
    const ids = async () => (await dbg('plan')).map((p) => `${p.src}:${p.page}`);
    await $('.lp-card').nth(0).click();
    await page.getByRole('button', { name: 'Girar a la derecha' }).click();
    assert.equal((await dbg('plan'))[0].rot, 90);
    await page.getByRole('button', { name: 'Mover después' }).click();
    assert.deepEqual(await ids(), ['0:1', '0:0', '0:2', '0:3', '0:4']);
    await button('Todas', '.lp-orgrow').click();
    await button('Todas', '.lp-orgrow').click(); // vacía la selección
    await $('.lp-card').nth(4).dragTo($('.lp-card').nth(0), { targetPosition: { x: 10, y: 60 } });
    await until(async () => (await ids())[0] === '0:4', 5000, 'arrastrar');
    assert.deepEqual(await ids(), ['0:4', '0:1', '0:0', '0:2', '0:3']);
    await $('.lp-card').nth(0).click();
    await page.getByRole('button', { name: 'Eliminar páginas' }).click();
    assert.deepEqual(await ids(), ['0:1', '0:0', '0:2', '0:3']);
    await pickFile(() => button('Unir otro PDF…', '.lp-orgrow').click(), fx('anexo.pdf'));
    await until(async () => (await ids()).length === 6, 8000, 'unir');
    await until(async () => (await $('.lp-card').count()) === 6, 5000, 'tarjetas tras unir');
    await sleep(800);
    await shot('lector-06-organizar.png');
    // dividir tras la 3
    await $('.lp-orgrow .lp-num').fill('3');
    const p1 = await download(() => button('Guardar parte 1', '.lp-orgrow').click());
    const p2 = await download(() => button('Guardar parte 2', '.lp-orgrow').click());
    assert.match(p1.name, /parte 1/);
    const d1 = await PDFDocument.load(p1.bytes), d2 = await PDFDocument.load(p2.bytes);
    assert.equal(d1.getPageCount(), 3);
    assert.equal(d2.getPageCount(), 3);
    assert.equal(d1.getPage(1).getRotation().angle, 90);
    // extraer la selección (páginas 5-6 = anexo)
    await $('.lp-orgrow .lp-range').fill('5-6');
    await $('.lp-orgrow .lp-range').press('Enter');
    await until(async () => /2 seleccionadas/.test(await $('.lp-orgrow').textContent()), 5000, 'rango');
    const ex = await download(() => button('Guardar selección…', '.lp-orgrow').click());
    assert.equal((await PDFDocument.load(ex.bytes)).getPageCount(), 2);
    // copia completa: 6 páginas, la nota sigue en la página original 1 (ahora 2.ª)
    const all = await download(() => button('Guardar una copia', '.lp-top').click());
    const d = await PDFDocument.load(all.bytes);
    assert.equal(d.getPageCount(), 6);
    assert.equal(d.getPage(1).getRotation().angle, 90);
    assert.ok(d.getPage(1).node.Annots(), 'anotaciones en la página movida');
  });

  await step('Iris: pasa el texto, «Resúmelo» y la respuesta aparece', async () => {
    await $('.lp-tab[data-mode="leer"]').click();
    await page.getByRole('button', { name: 'Iris', exact: true }).click();
    await until(async () => /Iris puede leer este PDF/.test(await $('.lp-upload').textContent()), 15000, 'texto listo');
    const leido = await iris('leer_texto', { doc: '', parte: 0 });
    assert.match(JSON.stringify(leido), /condens/i);
    await button('Resúmelo', '.lp-side').click();
    await until(async () => (await lastAsk())?.result?.sent === true, 5000, 'envío');
    const a = await lastAsk();
    assert.ok(a.text.length <= 300 && a.text.length > 0);
    assert.ok(sdkJsonBytes(a.data) <= 4096);
    assert.equal(a.data.tipo, 'resumen');
    await until(async () => /Enviado a Iris/.test(await $('.lp-iris-status').textContent()), 5000, 'estado enviado');
    await until(async () => (await $('.lp-ans[data-estado="esperando"]').count()) === 1, 5000, 'esperando');
    await iris('guardar_respuesta', { pedido: a.data.pedido, tipo: 'resumen', texto: 'El documento explica el ciclo del agua: evaporación, condensación, precipitación y escorrentía. El Sol y la gravedad lo mueven.' });
    await until(async () => /ciclo del agua: evaporación/.test(await $('.lp-side').textContent()), 10000, 'resumen en el panel');
  });

  await step('Iris: «Explícame esto» con texto seleccionado', async () => {
    await goPage(4);
    const i = 3;
    await dragOverSpan(i, 'Precipitaci|gotas chocan|Escorrent|escorrent');
    await until(() => $('.lp-selbar').isVisible(), 5000, 'barra de selección');
    await button('Explícame esto', '.lp-selbar').click();
    await until(async () => (await lastAsk())?.data?.tipo === 'explicacion' && (await lastAsk()).result, 5000, 'envío explicación');
    const a = await lastAsk();
    assert.equal(a.result.sent, true);
    assert.ok(a.data.seleccion?.length > 3);
    assert.ok(sdkJsonBytes(a.data) <= 4096);
    await until(async () => (await iris('get_state', {})).pedidos?.some((p) => p.id === a.data.pedido), 5000, 'pedido apuntado');
    await iris('guardar_respuesta', { pedido: a.data.pedido, tipo: 'explicacion', texto: 'Quiere decir que las gotas se juntan hasta pesar tanto que caen como lluvia.' });
    await until(() => $('.lp-ans[data-tipo="explicacion"] .lp-quote').isVisible(), 10000, 'explicación');
  });

  await step('Iris: «Hazme un quiz» y llevarlo a Aprende con Iris', async () => {
    await $('.lp-side select.lp-select').selectOption('5');
    await button('Hazme un quiz', '.lp-side').click();
    await until(async () => (await lastAsk())?.data?.tipo === 'quiz' && (await lastAsk()).result, 5000, 'envío quiz');
    const a = await lastAsk();
    assert.equal(a.data.cantidad, 5);
    await until(async () => (await iris('get_state', {})).pedidos?.some((p) => p.id === a.data.pedido), 5000, 'pedido quiz');
    const preguntas = [
      ['¿Qué pone en marcha el ciclo del agua?', ['La energía del Sol', 'La Luna', 'El viento solo', 'Los volcanes'], 0],
      ['¿Cómo se llama el paso de líquido a vapor?', ['Condensación', 'Evaporación', 'Escorrentía', 'Fusión'], 1],
      ['¿Qué forman millones de gotas diminutas?', ['Ríos', 'Acuíferos', 'Nubes y niebla', 'Granizo'], 2],
      ['¿Qué hace que la lluvia caiga?', ['El calor', 'La sal', 'La luz', 'La gravedad'], 3],
      ['¿Qué es la transpiración?', ['Vapor que liberan las plantas', 'Lluvia fuerte', 'Hielo que se derrite', 'Agua subterránea'], 0],
    ].map(([enunciado, opciones, correcta]) => ({ enunciado, opciones, correcta, explicacion: `Es «${opciones[correcta]}».` }));
    const r = await iris('guardar_quiz', { pedido: a.data.pedido, tema: 'El ciclo del agua', preguntas });
    assert.equal(r.guardadas, 5);
    await until(async () => (await $('.lp-q').count()) === 5, 10000, 'quiz en el panel');
    await $('.lp-q').nth(0).locator('.lp-opt').nth(0).click();
    await $('.lp-q').nth(1).locator('.lp-opt').nth(0).click();
    await until(async () => /1 de 2 bien/.test(await $('.lp-score').textContent()), 5000, 'puntuación');
    await shot('lector-07-iris.png');
    await button('Llevar a Aprende con Iris', '.lp-side').click();
    await until(() => page.evaluate(() => window.__log.opened.some((o) => o.id === 'aprende-con-iris')), 5000, 'abrir Aprende');
    const op = await page.evaluate(() => window.__log.opened.find((o) => o.id === 'aprende-con-iris'));
    assert.equal(op.data.tab, 'aprender');
    assert.ok(op.data.tema && op.data.tema.length <= 80);
    const notes = await dbg('lastNotes');
    assert.match(notes, /ciclo del agua: evaporación/);
    assert.match(notes, /transpiración/);
    await until(() => $('.lp-notes-box').isVisible(), 5000, 'apuntes visibles');
  });

  await step('Iris rechaza, sin conexión, error y sin gesto: se ve el motivo', async () => {
    const status = () => $('.lp-iris-status').textContent();
    await page.evaluate(() => { window.__ask.mode = 'refused'; });
    await button('Resúmelo', '.lp-side').click();
    await until(async () => /Ya me pediste ayuda hace un momento/.test(await status()), 5000, 'motivo del rechazo');
    await page.evaluate(() => { window.__ask.mode = 'offline'; });
    await button('Resúmelo', '.lp-side').click();
    await until(async () => /revisa el chat/.test(await status()), 5000, 'sin conexión');
    await page.evaluate(() => { window.__ask.mode = 'throw'; });
    await button('Resúmelo', '.lp-side').click();
    await until(async () => /No se pudo enviar: Iris no está disponible/.test(await status()), 5000, 'error');
    await page.evaluate(() => { window.__ask.mode = 'sent'; document.querySelector('.lp-side [data-needs-text]').click(); });
    await until(async () => /pulsar el botón otra vez/.test(await status()), 5000, 'sin gesto');
    const all = await asks();
    for (const a of all) { assert.ok(a.text.length >= 1 && a.text.length <= 300); assert.ok(sdkJsonBytes(a.data) <= 4096); }
  });

  await step('respuesta iniciada desde el chat (sin pedido) también aparece', async () => {
    const before = await $('.lp-ans').count();
    await iris('guardar_respuesta', { pedido: '', tipo: 'resumen', texto: 'Resumen pedido desde el chat de Iris.' });
    await page.evaluate(() => window.__app.refresh());
    await until(async () => (await $('.lp-ans').count()) === before + 1, 8000, 'respuesta del chat');
  });

  await step('PDF protegido: pide contraseña, avisa si es incorrecta y abre solo para leer', async () => {
    await page.evaluate(() => { window.__confirm.value = true; });
    await pickFile(() => button('Abrir', '.lp-top').click(), fx('protegido.pdf'));
    await until(() => $('.lp-dialog input[type=password]').isVisible(), 8000, 'contraseña');
    await $('.lp-dialog input[type=password]').fill('mala');
    await $('.lp-dialog input[type=password]').press('Enter');
    await until(() => $('.lp-dialog .lp-error').isVisible(), 8000, 'contraseña incorrecta');
    await $('.lp-dialog input[type=password]').fill('iris');
    await page.keyboard.press('Enter');
    await waitDoc(2);
    assert.match(await banner(), /PDF protegido/);
    assert.equal(await $('.lp-tab[data-mode="editar"]').isDisabled(), true);
    assert.equal(await button('Guardar una copia', '.lp-top').isDisabled(), true);
    await shot('lector-08-protegido.png');
  });

  await step('PDF dañado y archivo que no es PDF: aviso claro, el actual sigue abierto', async () => {
    await pickFile(() => button('Abrir', '.lp-top').click(), fx('roto.pdf'));
    await until(async () => /dañado o incompleto/.test(await banner()), 8000, 'dañado');
    await pickFile(() => button('Abrir', '.lp-top').click(), { name: 'nota.txt', mimeType: 'text/plain', buffer: Buffer.from('hola') });
    await until(async () => /no es un PDF/.test(await banner()), 5000, 'no es PDF');
    assert.equal((await dbg('doc')).nombre, 'protegido.pdf');
  });

  await step('«Guardar en el original» con File System Access (simulado): permiso y confirmación', async () => {
    await page.evaluate(() => window.__pickers({ open: { url: '/tests/fixtures/anexo.pdf', name: 'anexo.pdf', perm: 'granted' } }));
    await button('Abrir', '.lp-top').click();
    await until(async () => (await dbg('doc'))?.nombre === 'anexo.pdf', 8000, 'anexo abierto');
    await waitDoc(2);
    const over = page.locator('.lp-top').getByRole('button', { name: 'Guardar en el original' });
    assert.equal(await over.isVisible(), true);
    await $('.lp-tab[data-mode="organizar"]').click();
    await $('.lp-card').nth(1).click();
    await page.getByRole('button', { name: 'Girar a la derecha' }).click();
    const nConf = await page.evaluate(() => window.__log.confirms.length);
    await over.click();
    await until(() => page.evaluate(() => window.__saved.some((s) => s.name === 'anexo.pdf')), 8000, 'sobrescrito');
    const c = await page.evaluate((n) => window.__log.confirms.slice(n), nConf);
    assert.ok(c.some((x) => /Sobrescribir/.test(x.title)), 'pidió confirmación');
    const b = await page.evaluate(() => window.__saved.filter((s) => s.name === 'anexo.pdf').at(-1).bytes);
    assert.equal((await PDFDocument.load(new Uint8Array(b))).getPage(1).getRotation().angle, 90);
    // sin confirmación no se escribe
    await page.evaluate(() => { window.__confirm.value = false; });
    const nSaved = await page.evaluate(() => window.__saved.length);
    await over.click();
    await sleep(600);
    assert.equal(await page.evaluate(() => window.__saved.length), nSaved);
    await page.evaluate(() => { window.__confirm.value = true; window.__pickers({}); });
    await $('.lp-tab[data-mode="leer"]').click();
  });

  await step('widget «Seguir leyendo» y navigate()', async () => {
    await page.evaluate(() => { window.__harness.disposeWidget(); window.__harness.mountWidget(); });
    await until(async () => /anexo\.pdf/.test(await $('#widget').textContent()), 5000, 'widget con el último PDF');
    await shot('lector-09-widget.png', '#widget');
    await $('#widget .lpw-primary').click();
    const op = await page.evaluate(() => window.__log.opened.filter((o) => o.id === 'lector-pdf').at(-1));
    assert.equal(op.data.doc, (await dbg('doc')).id);
    assert.equal(await page.evaluate(() => window.__app.navigate({ panel: 'iris' })), true);
    assert.equal(await $('.lp-root').getAttribute('data-panel'), 'iris');
    assert.equal(await page.evaluate(() => window.__app.navigate({ raro: 1 })), false);
  });

  await step('tema claro y PDF de ejemplo generado en la app', async () => {
    await page.evaluate(() => document.body.classList.add('light'));
    await page.evaluate(() => window.__app.refresh());
    assert.equal(await $('.lp-root').getAttribute('data-theme'), 'light');
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp(); });
    await until(() => $('.lp-empty h2').isVisible(), 5000, 'vacío');
    await until(async () => (await $('.lp-rec').count()) >= 2, 5000, 'recientes');
    await shot('lector-10-recientes-claro.png');
    await button('Probar con un PDF de ejemplo', '.lp-empty').click();
    await waitDoc(5);
    await page.evaluate(() => window.__app.navigate({ panel: 'iris' }));
    await until(async () => /Iris puede leer/.test(await $('.lp-upload').textContent()), 15000, 'texto listo');
    await shot('lector-11-claro.png');
  });

  await step('contraste ≥ 4.5 en 4 perfiles (barra, panel Iris, herramientas, avisos) y selects fijos', async () => {
    await $('.lp-tab[data-mode="editar"]').click();
    await page.evaluate(() => {
      const box = document.createElement('div'); box.id = 'contrast-samples'; box.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;padding:4px';
      box.innerHTML = '<span class="lp-iris-status" data-kind="error">Error</span><span class="lp-iris-status" data-kind="ok">Hecho</span>'
        + '<span class="lp-iris-status" data-kind="warn">Aviso</span><span class="lp-iris-status" data-kind="sent">Enviado</span>'
        + '<span class="lp-good">¡Bien!</span><span class="lp-bad">Era otra</span><p class="lp-error">Contraseña incorrecta</p>'
        + '<p class="lp-warnbox">Actualiza IRIS</p><span class="lp-badge">✎ 2</span>'
        + '<button class="lp-opt" data-state="ok"><span>Correcta</span></button><button class="lp-opt" data-state="bad"><span>Elegida</span></button>';
      document.querySelector('.lp-side').prepend(box);
    });
    const sels = ['#win *:not(.lp-page):not(.lp-page *)', '#widget *'];
    for (const profile of ['glass', 'glass-light', 'novars', 'novars-light']) {
      const r = await auditProfile(page, profile, sels, 200);
      assert.ok(r.n > 40, `${profile}: pocos textos medidos (${r.n})`);
      assert.deepEqual(r.bad, [], `${profile}: contraste < 4.5`);
      console.log(`   ${profile}: ${r.n} textos, mínimo ${r.min}`);
    }
    const pairs = await page.$$eval('select.lp-select:not(.lp-field)', (els) => els.map((s) => [getComputedStyle(s).color, getComputedStyle(s).backgroundColor, getComputedStyle(s).appearance]));
    assert.ok(pairs.length >= 3);
    for (const [fg, bg, ap] of pairs) {
      assert.ok(['rgb(238, 248, 251)', 'rgb(16, 32, 42)'].includes(fg), `select color ${fg}`);
      assert.ok(['rgb(18, 32, 42)', 'rgb(255, 255, 255)'].includes(bg), `select fondo ${bg}`);
      assert.equal(ap, 'none');
    }
    await page.evaluate(() => document.getElementById('contrast-samples').remove());
    await page.evaluate(() => document.body.classList.remove('light'));
    await page.evaluate(() => window.__app.refresh());
  });

  await step('captura modo oscuro con anotaciones del borrador', async () => {
    await $('.lp-tab[data-mode="leer"]').click();
    await shot('lector-12-oscuro-iris.png');
  });

  await step('IRIS sin askIris: lectura y edición sí, pedir a Iris no', async () => {
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp({ legacy: true }); });
    await until(() => $('.lp-empty h2').isVisible(), 5000, 'vacío');
    await button('Probar con un PDF de ejemplo', '.lp-empty').click();
    await waitDoc(5);
    await page.evaluate(() => window.__app.navigate({ panel: 'iris' }));
    await until(() => $('.lp-warnbox').isVisible(), 5000, 'aviso');
    assert.equal(await button('Resúmelo', '.lp-side').isDisabled(), true);
  });


  await step('índice del PDF y marcador persistente al volver a abrir', async () => {
    await page.getByRole('button', { name: 'Índice', exact: true }).click();
    await page.getByLabel('Nombre del marcador', { exact: true }).fill('Mi página importante');
    await page.getByRole('button', { name: 'Guardar esta página', exact: true }).click();
    await until(() => page.getByRole('button', { name: 'Mi página importante', exact: true }).isVisible(), 8000, 'marcador');
    await page.getByRole('button', { name: 'Mi página importante', exact: true }).click();
    await shot('v03-indice-marcadores.png');
    await page.getByRole('button', { name: 'Índice', exact: true }).click();
    await page.getByRole('button', { name: 'Índice', exact: true }).click();
    await until(() => page.getByRole('button', { name: 'Mi página importante', exact: true }).isVisible(), 8000, 'persistencia');
    await page.evaluate(async () => {
      const { writeDraft } = await import('/ui/files.js');
      await writeDraft('backup-test', { annots: { '0:0': [{ id: 'note1', t: 'note', x: 20, y: 20, text: 'Nota del respaldo' }] }, form: {}, ts: Date.now() });
    });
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
    assert.equal(await page.evaluate(async () => (await (await import('/ui/files.js')).idbGet('drafts', 'backup-test')).annots['0:0'][0].text), 'Nota del respaldo');
    for (const profile of ['glass', 'glass-light', 'novars', 'novars-light']) {
      const contrast = await auditProfile(page, profile, ['.iris-data-tools *'], 100);
      assert.ok(contrast.n >= 4); assert.deepEqual(contrast.bad, [], profile + ': contraste del menú');
    }
    await page.evaluate(() => document.body.classList.remove('light'));
    await shot('v03-copias.png');
    await page.locator('.iris-data-tools > summary').click();
  });

  await step('cerrar durante la restauración conserva el resultado ya confirmado', async () => {
    await page.evaluate(async () => {
      const { createDataTools } = await import('/ui/data-tools.js');
      const host = document.createElement('div'); host.className = 'lp-root'; document.body.append(host);
      const probe = window.__restoreProbe = { browser: 'old', waiting: false, after: false, host };
      probe.tools = createDataTools({ app: 'lector-pdf', context: {
        confirm: async () => true,
        call: async (action, { command }) => {
          if (command === 'begin') return { ok: true, token: 'a'.repeat(32) };
          if (command === 'preview') return { ok: true, count: 1 };
          if (command === 'restore') { probe.waiting = true; return new Promise((resolve) => { probe.resolve = resolve; }); }
          return { ok: true };
        },
      }, restoreBrowser: async () => { probe.browser = 'new'; return () => { probe.browser = 'old'; }; },
        afterRestore: async () => { probe.after = true; },
      });
      host.append(probe.tools.element);
      const transfer = new DataTransfer();
      transfer.items.add(new File([JSON.stringify({ schema: 'iris.app-backup/v1', app: 'lector-pdf', files: { 'lector.json': {} } })], 'copy.json', { type: 'application/json' }));
      const input = host.querySelector('input[data-backup-file]'); input.files = transfer.files; input.dispatchEvent(new Event('change'));
    });
    await until(() => page.evaluate(() => window.__restoreProbe.waiting), 3000, 'restauración en curso');
    await page.evaluate(() => { const p = window.__restoreProbe; p.tools.dispose(); p.resolve({ ok: true }); });
    await sleep(100);
    assert.deepEqual(await page.evaluate(() => ({ browser: window.__restoreProbe.browser, after: window.__restoreProbe.after })), { browser: 'new', after: false });
    await page.evaluate(() => { window.__restoreProbe.host.remove(); delete window.__restoreProbe; });
  });

  await step('dispose limpia temporizadores, escuchas y observadores', async () => {
    const left = await page.evaluate(() => window.__harness.disposeApp());
    assert.equal(left, 0);
    const wl = await page.evaluate(() => window.__harness.disposeWidget());
    assert.equal(wl, 0);
    await sleep(300);
    const live = await page.evaluate(() => window.__live());
    assert.equal(live.intervals, 0, JSON.stringify(live));
    assert.equal(live.timeouts, 0, JSON.stringify(live));
    assert.equal(live.listeners, 0, JSON.stringify(live));
    assert.equal(live.observers, 0, JSON.stringify(live));
  });

  assert.deepEqual(external, [], 'peticiones fuera del origen');
  assert.deepEqual(errors, []);
  console.log(`\n${passed} pasos OK`);
} catch (err) {
  console.error('FALLO:', err);
  console.error('errores de página:', errors);
  try { console.error('vistas:', JSON.stringify(await page.evaluate(() => Array.from({ length: 8 }, (_, i) => { const v = window.__app._debug.viewOf(i); return v && [i, v.state, v.zoom, v.it]; }).concat([window.__app._debug.sources])))); } catch { /* nada */ }
  if (shots) await page.screenshot({ path: path.join(shots, 'lector-fallo.png') }).catch(() => {});
  process.exitCode = 1;
} finally {
  await browser.close();
  server.close();
  proc.stdin.end();
}
