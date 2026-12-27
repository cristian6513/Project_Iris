// Prueba de humo + capturas. Chrome headless + backend Python real (tests/bridge.py).
// Uso: SHOTS_DIR=../shots-lector-documentos node tests/smoke/smoke.mjs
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
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.docx': 'application/octet-stream' };
// Sin red: todo sale del propio origen; las imágenes del documento van por blob:.
const CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:";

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
const banner = () => $('.ld-banner-text').textContent();
const button = (name, scope = '.ld-root') => page.locator(scope).getByRole('button', { name, exact: true }).first();
const lastAsk = async () => (await asks()).at(-1);
async function pickFile(trigger, file) {
  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), trigger()]);
  await chooser.setFiles(file);
}
async function openFx(name, tipo) {
  await pickFile(() => $('.ld-top').getByRole('button', { name: 'Abrir', exact: true }).click(), fx(name));
  await until(() => page.evaluate((n) => window.__app._debug.doc?.nombre === n, name), 10000, `abrir ${name}`);
  assert.equal(await dbg('tipo'), tipo, name);
}
async function selectText(sel, re) {
  const box = await page.evaluate(({ sel, re }) => {
    const el = [...document.querySelectorAll(sel)].find((n) => new RegExp(re).test(n.textContent));
    el?.scrollIntoView({ block: 'center' });
    const r = el?.getBoundingClientRect();
    return r && { x: r.left, y: r.top, w: r.width, h: r.height };
  }, { sel, re });
  assert.ok(box, `sin texto ${re}`);
  await page.mouse.move(box.x + 1, box.y + 8);
  await page.mouse.down();
  await page.mouse.move(box.x + box.w * 0.5, box.y + 8, { steps: 4 });
  await page.mouse.move(box.x + box.w - 1, box.y + box.h - 7, { steps: 4 });
  await page.mouse.up();
}

try {
  await page.goto(`${base}/tests/smoke/harness.html`);
  await until(() => page.evaluate(() => window.__ready === true), 10000, 'arranque');

  await step('exporta createApp/createWidget; pantalla vacía y widget vacío', async () => {
    const ex = await page.evaluate(() => window.__exports);
    assert.deepEqual(ex.app, ['createApp', 'parseNavigate']);
    assert.equal(ex.createWidget, 'function');
    await until(() => $('.ld-empty h2').isVisible(), 5000, 'pantalla vacía');
    assert.match(await $('.ld-empty').textContent(), /guárdalos antes como \.docx/);
    await until(async () => /Abrir Lector de documentos/.test(await $('#widget').textContent()), 5000, 'widget');
    assert.equal(await $('.ld-root').getAttribute('data-theme'), 'dark');
    await shot('lector-00-vacio.png');
  });

  await step('Word (.docx): títulos, listas, tabla, imagen por blob: y enlace sin abrir', async () => {
    await openFx('informe.docx', 'texto');
    assert.equal(await $('.ld-paper h2.ld-h1').first().textContent(), 'Informe del huerto escolar');
    assert.ok(await $('.ld-paper .ld-li').count() >= 4);
    assert.equal(await $('.ld-paper table.ld-table tr').count(), 3);
    await until(async () => (await $('.ld-paper img.ld-img').count()) >= 1, 5000, 'imagen');
    const src = await $('.ld-paper img.ld-img').first().getAttribute('src');
    assert.match(src, /^blob:/);
    assert.ok(await dbg('blobs') >= 1);
    assert.equal(await $('.ld-paper a').count(), 0, 'ningún <a> en el documento');
    assert.equal(await $('.ld-kind').textContent(), 'Word');
    await shot('lector-01-word.png');
    await $('.ld-reading-focus').click();
    assert.equal(await $('.ld-root').getAttribute('data-focus'), 'true');
    assert.equal(await $('.ld-top').isVisible(), false);
    assert.equal(await $('.ld-reading-focus').textContent(), 'Mostrar controles');
    await shot('ld-focus-reading.png', '#win');
    await page.keyboard.press('Escape');
    assert.equal(await $('.ld-root').getAttribute('data-focus'), 'false');
    assert.equal(await $('.ld-top').isVisible(), true);
    await page.keyboard.press('f');
    assert.equal(await $('.ld-root').getAttribute('data-focus'), 'true');
    await $('.ld-reading-focus').click();
    assert.equal(await $('.ld-root').getAttribute('data-focus'), 'false');

  });

  await step('buscar (Ctrl+F) marca y salta a la coincidencia', async () => {
    await $('.ld-view').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('Control+f');
    await until(() => $('.ld-side input[type="search"]').isVisible(), 3000, 'panel buscar');
    await $('.ld-side input[type="search"]').fill('girasol');
    await $('.ld-side input[type="search"]').press('Enter');
    await until(async () => (await dbg('search')).n >= 1, 3000, 'resultados');
    assert.match(await $('.ld-hits').textContent(), /girasol/);
    const painted = await page.evaluate(() => (CSS.highlights ? CSS.highlights.get('ld-hit')?.size || 0 : document.querySelectorAll('.ld-hitbox').length));
    assert.ok(painted >= 1, 'coincidencia pintada');
    await $('.ld-side input[type="search"]').fill('zzzz-no-existe');
    await $('.ld-side input[type="search"]').press('Enter');
    await until(async () => /Sin resultados/.test(await $('.ld-side').textContent()), 3000, 'sin resultados');
  });

  await step('zoom, letra grande y papel oscuro (se guardan)', async () => {
    const w0 = await $('.ld-paper').evaluate((n) => n.getBoundingClientRect().width);
    await button('Acercar (Ctrl++)').click();
    assert.equal(await dbg('zoom'), 1.1);
    const w1 = await $('.ld-paper').evaluate((n) => n.getBoundingClientRect().width);
    assert.ok(w1 > w0 || w0 >= 700, `${w0} → ${w1}`);
    await button('Alejar (Ctrl+−)').click();
    await button('Letra grande').click();
    assert.equal(await $('.ld-root').getAttribute('data-letra'), 'grande');
    await button('Letra grande').click();
    await button('Papel oscuro').click();
    assert.equal(await $('.ld-root').getAttribute('data-papel'), 'oscuro');
    const bg = await $('.ld-paper').evaluate((n) => getComputedStyle(n).backgroundColor);
    assert.equal(bg, 'rgb(28, 33, 40)');
    await until(async () => (await iris('get_state', {}, 'ui')).ajustes?.papel_oscuro === true, 3000, 'ajuste guardado');
    await shot('lector-02-word-papel-oscuro.png');
    await button('Papel oscuro').click();
  });

  await step('Iris: pasa el texto, «Resúmelo» y la respuesta aparece', async () => {
    await page.getByRole('button', { name: 'Iris', exact: true }).click();
    await until(async () => /Iris puede leer el documento/.test(await $('.ld-upload').textContent()), 10000, 'texto listo');
    const leido = await iris('leer_texto', { doc: '', parte: 0 });
    assert.match(JSON.stringify(leido), /girasol/);
    await button('Resúmelo', '.ld-side').click();
    await until(async () => (await lastAsk())?.result?.sent === true, 5000, 'envío');
    const a = await lastAsk();
    assert.ok(a.text.length <= 300 && a.text.length > 0);
    assert.ok(sdkJsonBytes(a.data) <= 4096);
    assert.equal(a.data.tipo, 'resumen');
    await until(async () => (await $('.ld-ans[data-estado="esperando"]').count()) === 1, 5000, 'esperando');
    await iris('guardar_respuesta', { pedido: a.data.pedido, tipo: 'resumen', texto: 'El informe resume la cosecha de otoño del huerto escolar: 12 kg de tomates y 30 lechugas, con consejos de riego y abono.' });
    await until(async () => /cosecha de otoño del huerto/.test(await $('.ld-side').textContent()), 10000, 'resumen en el panel');
  });

  await step('Iris: «Explícame esto» con texto seleccionado', async () => {
    await selectText('.ld-paper p.ld-p', 'palabra clave es girasol');
    await until(() => $('.ld-selbar').isVisible(), 5000, 'barra de selección');
    await button('Explícame esto', '.ld-selbar').click();
    await until(async () => (await lastAsk())?.data?.tipo === 'explicacion' && (await lastAsk()).result, 5000, 'envío explicación');
    const a = await lastAsk();
    assert.equal(a.result.sent, true);
    assert.match(a.data.seleccion, /cosecha de otoño/);
    assert.match(a.data.donde || '', /Informe del huerto/);
    assert.ok(sdkJsonBytes(a.data) <= 4096);
    await until(async () => (await iris('get_state', {})).pedidos?.some((p) => p.id === a.data.pedido), 5000, 'pedido apuntado');
    await iris('guardar_respuesta', { pedido: a.data.pedido, tipo: 'explicacion', texto: 'Quiere decir que el informe cuenta qué se cosechó y qué se aprendió.' });
    await until(() => $('.ld-ans[data-tipo="explicacion"] .ld-quote-s').isVisible(), 10000, 'explicación');
  });

  await step('Iris: «Hazme un quiz» y llevarlo a Aprende con Iris', async () => {
    await $('.ld-side select.ld-select').selectOption('5');
    await button('Hazme un quiz', '.ld-side').click();
    await until(async () => (await lastAsk())?.data?.tipo === 'quiz' && (await lastAsk()).result, 5000, 'envío quiz');
    const a = await lastAsk();
    assert.equal(a.data.cantidad, 5);
    await until(async () => (await iris('get_state', {})).pedidos?.some((p) => p.id === a.data.pedido), 5000, 'pedido quiz');
    const preguntas = [
      ['¿Cuántos kilos de tomate se cosecharon?', ['12 kg', '8 kg', '30 kg', '3 kg'], 0],
      ['¿Cuántas lechugas salieron?', ['12', '30', '8', '50'], 1],
      ['¿Cuándo conviene regar?', ['A mediodía', 'De noche', 'Por la mañana', 'Nunca'], 2],
      ['¿Cada cuánto se abona?', ['Cada día', 'Cada año', 'Cada semana', 'Cada mes'], 3],
      ['¿Qué cultivo fue tardío?', ['La calabaza', 'El tomate', 'La lechuga', 'El girasol'], 0],
    ].map(([enunciado, opciones, correcta]) => ({ enunciado, opciones, correcta, explicacion: `Es «${opciones[correcta]}».` }));
    const r = await iris('guardar_quiz', { pedido: a.data.pedido, tema: 'El huerto escolar', preguntas });
    assert.equal(r.guardadas, 5);
    await until(async () => (await $('.ld-q').count()) === 5, 10000, 'quiz en el panel');
    await $('.ld-q').nth(0).locator('.ld-opt').nth(0).click();
    await $('.ld-q').nth(1).locator('.ld-opt').nth(0).click();
    await until(async () => /1 de 2 bien/.test(await $('.ld-score').textContent()), 5000, 'puntuación');
    await shot('lector-05-iris-quiz.png');
    await button('Llevar a Aprende con Iris', '.ld-side').click();
    await until(() => page.evaluate(() => window.__log.opened.some((o) => o.id === 'aprende-con-iris')), 5000, 'abrir Aprende');
    const op = await page.evaluate(() => window.__log.opened.find((o) => o.id === 'aprende-con-iris'));
    assert.equal(op.data.tab, 'aprender');
    assert.equal(op.data.tema, 'El huerto escolar');
    const notes = await dbg('lastNotes');
    assert.match(notes, /cosecha de otoño del huerto/);
    assert.match(notes, /calabaza/);
    await until(() => $('.ld-notes-box').isVisible(), 5000, 'apuntes visibles');
  });

  await step('Iris rechaza, sin conexión, error y sin gesto: se ve el motivo', async () => {
    const status = () => $('.ld-iris-status').textContent();
    await page.evaluate(() => { window.__ask.mode = 'refused'; });
    await button('Resúmelo', '.ld-side').click();
    await until(async () => /Ya me pediste ayuda hace un momento/.test(await status()), 5000, 'motivo del rechazo');
    await page.evaluate(() => { window.__ask.mode = 'offline'; });
    await button('Resúmelo', '.ld-side').click();
    await until(async () => /revisa el chat/.test(await status()), 5000, 'sin conexión');
    await page.evaluate(() => { window.__ask.mode = 'throw'; });
    await button('Resúmelo', '.ld-side').click();
    await until(async () => /No se pudo enviar: Iris no está disponible/.test(await status()), 5000, 'error');
    await page.evaluate(() => { window.__ask.mode = 'sent'; document.querySelector('.ld-side [data-needs-text]').click(); });
    await until(async () => /pulsar el botón otra vez/.test(await status()), 5000, 'sin gesto');
    for (const a of await asks()) { assert.ok(a.text.length >= 1 && a.text.length <= 300); assert.ok(sdkJsonBytes(a.data) <= 4096); }
  });

  await step('Excel (.xlsx): pestañas, celdas combinadas, números a la derecha y cambio de hoja', async () => {
    await openFx('ventas.xlsx', 'hoja');
    assert.ok(await $('.ld-sheettab').count() >= 2);
    assert.equal(await $('.ld-sheettab[aria-selected="true"]').textContent(), 'Ventas');
    assert.equal(await $('.ld-grid thead th').nth(1).textContent(), 'A');
    const merged = page.locator('.ld-grid td', { hasText: 'Celda combinada' });
    assert.equal(await merged.getAttribute('colspan'), '3');
    assert.ok(await page.locator('.ld-grid td.ld-num', { hasText: '2,5' }).count() >= 1);
    // el panel de Iris sigue abierto: la hoja se vuelve a pasar
    await until(async () => /la hoja «Ventas»/.test(await $('.ld-upload').textContent()), 10000, 'hoja pasada a Iris');
    const leido = await iris('leer_texto', { doc: '', parte: 0 });
    assert.match(JSON.stringify(leido), /Enero/);
    await shot('lector-03-excel.png');
    await $('.ld-sheettab').nth(1).click();
    assert.equal(await dbg('sheet'), 1);
    await until(async () => /la hoja «Costes»/.test(await $('.ld-upload').textContent()), 10000, 'segunda hoja pasada');
    await button('Hoja anterior').click();
    assert.equal(await dbg('sheet'), 0);
  });

  await step('PowerPoint (.pptx): diapositivas con lista lateral, imagen, tabla y notas', async () => {
    await page.getByRole('button', { name: 'Iris', exact: true }).click();
    await openFx('clase.pptx', 'diapos');
    assert.equal(await dbg('total'), await $('.ld-sbtn').count());
    assert.equal(await $('.ld-sbtn').first().textContent(), '1Clase de ciencias');
    assert.ok(await $('.ld-slide .ld-stitle').count() >= 2);
    assert.match(await $('.ld-notes').first().textContent(), /empezar con una pregunta/);
    await until(async () => (await $('.ld-slide img.ld-simg').count()) >= 1, 5000, 'imagen de diapositiva');
    const cq = await $('.ld-slide').first().evaluate((n) => getComputedStyle(n).containerType);
    assert.equal(cq, 'inline-size');
    await button('Diapositiva siguiente').click();
    await until(async () => (await dbg('cur')) === 1, 3000, 'diapositiva 2');
    assert.equal(await $('.ld-sbtn[aria-current="true"] .ld-sbtn-n').textContent(), '2');
    await shot('lector-04-powerpoint.png');
  });

  await step('OpenDocument, RTF, TXT, CSV y Markdown se abren', async () => {
    for (const [f, tipo, re] of [['informe.odt', 'texto', /girasol/], ['ventas.ods', 'hoja', /Enero/], ['clase.odp', 'diapos', /Clase de ciencias/],
      ['informe.rtf', 'texto', /girasol/], ['notas.txt', 'texto', /Girasol al final/], ['datos.csv', 'hoja', /Bogotá/], ['guia.md', 'texto', /Guía rápida/]]) {
      await openFx(f, tipo);
      assert.match(await $('.ld-paper').textContent(), re, f);
    }
    assert.equal(await $('.ld-paper a').count(), 0);
    assert.ok(await $('.ld-paper code.ld-code-i').count() >= 1);
    // imagen remota: solo un hueco con texto, nunca se pide; el HTML crudo se ve como texto
    const txt = await $('.ld-paper').textContent();
    assert.match(txt, /\[imagen bloqueada: img\]/);
    assert.match(txt, /<b>html crudo<\/b>/);
    assert.match(txt, /<script>alert\(1\)<\/script>/);
    assert.equal(await page.locator('#win script, #win img[src^="http"], #win iframe').count(), 0);
  });

  await step('formatos antiguos, protegidos y dañados: aviso claro y el actual sigue abierto', async () => {
    for (const [f, re, kind] of [['informe.doc', /guárdalo como \.docx/, 'warn'], ['ventas.xls', /\.xlsx/, 'warn'], ['clase.ppt', /\.pptx/, 'warn'],
      ['protegido.docx', /protegido con contraseña/, 'warn'], ['danado.docx', /dañado/, 'error']]) {
      await pickFile(() => $('.ld-top').getByRole('button', { name: 'Abrir', exact: true }).click(), fx(f));
      await until(async () => re.test(await banner()), 5000, `aviso ${f}`);
      assert.equal(await $('.ld-banner').getAttribute('data-kind'), kind, f);
      assert.equal((await dbg('doc')).nombre, 'guia.md');
    }
  });

  await step('recientes: se recuerda la posición y se vuelve a ella', async () => {
    await openFx('clase.pptx', 'diapos');
    await button('Diapositiva siguiente').click();
    await button('Diapositiva siguiente').click();
    await until(async () => (await iris('get_state', {}, 'ui')).recientes?.[0]?.posicion === 2, 5000, `progreso guardado ${JSON.stringify((await iris('get_state', {}, 'ui')).recientes?.[0])} cur=${await dbg('cur')}`);
    const st = await iris('get_state', {}, 'ui');
    assert.ok(st.recientes.length >= 8);
    assert.ok(!JSON.stringify(st).includes('empezar con una pregunta'), 'el estado no guarda el contenido del archivo');
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp(); });
    await until(async () => (await $('.ld-rec').count()) >= 8, 5000, 'lista de recientes');
    assert.match(await $('.ld-rec').first().textContent(), /Diapositiva 3 de/);
    await shot('lector-06-recientes.png');
    await pickFile(() => $('.ld-rec-main').first().click(), fx('clase.pptx'));
    await until(async () => (await dbg('cur')) === 2, 5000, 'vuelve a la diapositiva 3');
    assert.match(await banner(), /donde lo dejaste/);
  });

  await step('widget «Seguir leyendo» y navigate()', async () => {
    await page.evaluate(() => { window.__harness.disposeWidget(); window.__harness.mountWidget(); });
    await until(async () => /clase\.pptx/.test(await $('#widget').textContent()), 5000, 'widget con reciente');
    assert.match(await $('#widget').textContent(), /Diapositiva 3 de/);
    await $('#widget button').click();
    const op = await page.evaluate(() => window.__log.opened.at(-1));
    assert.equal(op.id, 'lector-documentos');
    assert.match(op.data.doc, /^[A-Za-z0-9_-]+$/);
    assert.equal(await page.evaluate(() => window.__app.navigate({ panel: 'iris' })), true);
    await until(() => $('.ld-side .ld-upload').isVisible(), 3000, 'panel Iris por navigate');
    assert.equal(await page.evaluate(() => window.__app.navigate({ evil: 1 })), false);
    assert.equal(await page.evaluate(() => window.__app.navigate({ doc: '../x' })), false);
  });

  await step('tema claro: documento de ejemplo con el panel de Iris', async () => {
    await page.evaluate(() => { document.body.classList.add('light'); });
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp(); });
    await until(() => $('.ld-empty h2').isVisible(), 5000, 'vacío');
    assert.equal(await $('.ld-root').getAttribute('data-theme'), 'light');
    await button('Probar con un ejemplo', '.ld-empty').click();
    await until(() => page.evaluate(() => window.__app._debug.doc?.nombre === 'ejemplo-ciclo-del-agua.docx'), 8000, 'ejemplo');
    await page.getByRole('button', { name: 'Iris', exact: true }).click();
    await until(async () => /Iris puede leer/.test(await $('.ld-upload').textContent()), 10000, 'texto listo');
    await shot('lector-07-claro-iris.png');
    await openFx('ventas.xlsx', 'hoja');
    await shot('lector-08-claro-excel.png');
    await openFx('clase.pptx', 'diapos');
    await shot('lector-09-claro-powerpoint.png');
  });

  await step('contraste ≥ 4.5 en 4 perfiles (barra, panel Iris, documento, avisos) y selects fijos', async () => {
    await openFx('informe.docx', 'texto');
    await button('Resúmelo', '.ld-side').isVisible();
    await page.evaluate(() => {
      const box = document.createElement('div'); box.id = 'contrast-samples'; box.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;padding:4px';
      box.innerHTML = '<span class="ld-iris-status" data-kind="error">Error</span><span class="ld-iris-status" data-kind="ok">Hecho</span>'
        + '<span class="ld-iris-status" data-kind="warn">Aviso</span><span class="ld-iris-status" data-kind="sent">Enviado</span>'
        + '<span class="ld-good">¡Bien!</span><span class="ld-bad">Era otra</span><p class="ld-error">Error</p>'
        + '<p class="ld-warnbox">Actualiza IRIS</p><span class="ld-kind">Word</span>'
        + '<button class="ld-opt" data-state="ok"><span>Correcta</span></button><button class="ld-opt" data-state="bad"><span>Elegida</span></button>';
      document.querySelector('.ld-side').prepend(box);
    });
    const sels = ['#win *', '#widget *'];
    for (const papel of ['claro', 'oscuro']) {
      await page.evaluate((p) => { document.querySelector('.ld-root').dataset.papel = p; }, papel);
      for (const profile of ['glass', 'glass-light', 'novars', 'novars-light']) {
        const r = await auditProfile(page, profile, sels, 200);
        assert.ok(r.n > 40, `${profile}: pocos textos medidos (${r.n})`);
        assert.deepEqual(r.bad, [], `${profile}/${papel}: contraste < 4.5`);
        console.log(`   ${profile} (papel ${papel}): ${r.n} textos, mínimo ${r.min}`);
      }
    }
    await page.evaluate(() => { document.querySelector('.ld-root').dataset.papel = 'claro'; });
    const pairs = await page.$$eval('select', (els) => els.map((s) => [getComputedStyle(s).color, getComputedStyle(s).backgroundColor, getComputedStyle(s).appearance]));
    assert.ok(pairs.length >= 1);
    for (const [fg, bg, ap] of pairs) {
      assert.ok(['rgb(238, 248, 251)', 'rgb(16, 32, 42)'].includes(fg), `select color ${fg}`);
      assert.ok(['rgb(18, 32, 42)', 'rgb(255, 255, 255)'].includes(bg), `select fondo ${bg}`);
      assert.equal(ap, 'none');
    }
    await page.evaluate(() => document.getElementById('contrast-samples').remove());
    await page.evaluate(() => document.body.classList.remove('light'));
    await page.evaluate(() => window.__app.refresh());
  });

  await step('IRIS sin askIris: leer sí, pedir a Iris no', async () => {
    await page.evaluate(() => { window.__harness.disposeApp(); window.__harness.mountApp({ legacy: true }); });
    await until(() => $('.ld-empty h2').isVisible(), 5000, 'vacío');
    await button('Probar con un ejemplo', '.ld-empty').click();
    await until(() => page.evaluate(() => window.__app._debug.doc != null), 8000, 'ejemplo');
    await page.evaluate(() => window.__app.navigate({ panel: 'iris' }));
    await until(() => $('.ld-warnbox').isVisible(), 5000, 'aviso');
    assert.equal(await button('Resúmelo', '.ld-side').isDisabled(), true);
  });


  await step('índice de títulos y salto a sección', async () => {
    await page.getByRole('button', { name: 'Índice', exact: true }).click();
    await until(() => page.locator('.ld-contents button').first().isVisible(), 5000, 'índice');
    assert.ok(await page.locator('.ld-contents button').count() >= 2);
    await page.locator('.ld-contents button').last().click();
    await shot('v03-indice-documento.png');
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

  await step('dispose limpia temporizadores, escuchas, observadores y URL blob', async () => {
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
  try { console.error('llamadas:', JSON.stringify((await page.evaluate(() => window.__calls || [])).slice(-3).map((c) => c.action))); } catch { /* nada */ }
  if (shots) await page.screenshot({ path: path.join(shots, 'lector-fallo.png') }).catch(() => {});
  process.exitCode = 1;
} finally {
  await browser.close();
  server.close();
  proc.stdin.end();
}
