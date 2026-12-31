/*
 * Browser checks for the IRIS web demo (/demo/ on the site).
 *
 * Builds the demo with pagina-iris/scripts/build-demo.mjs into a temporary folder and serves it
 * like nginx would: the homepage source at /, the demo at /demo/ with the headers of
 * deploy/nginx/iris-os-demo-security-headers.conf (its CSP included), and /demo → /demo/.
 * The server logs every request it gets, so the checks below see what the page really sent.
 *
 * Needs Playwright (like pagina_iris_interactions.test.mjs: set IRIS_SITE_PLAYWRIGHT to a local
 * package, IRIS_SITE_BROWSER_CHANNEL=msedge to use Edge), the demo's build dependencies
 * (npm ci in companion/) and WebGL 2 in the headless browser. Without them the tests skip.
 *
 * A headless browser draws without the graphics card: 1.6 frames a second on the owner's PC, too
 * few for the touches (2026-12-22). To use the card (60 a second, a minute in all), on Windows:
 * IRIS_SITE_BROWSER_ARGS="--use-angle=d3d11 --enable-gpu --ignore-gpu-blocklist"
 *
 * node --test tests/js/pagina_iris_demo_browser.test.mjs
 */
import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { mkdtempSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

import { buildDemo, demoPrerequisites } from '../../pagina-iris/scripts/build-demo.mjs';

const require = createRequire(import.meta.url);
const siteRoot = fileURLToPath(new URL('../../pagina-iris/', import.meta.url));
const WEB_AVATAR = join(siteRoot, 'demo', 'assets', 'iris-web.vrm');

let playwright;
let skipReason = false;
try {
    playwright = require(process.env.IRIS_SITE_PLAYWRIGHT || 'playwright');
} catch (error) {
    if (process.env.IRIS_SITE_PLAYWRIGHT || error.code !== 'MODULE_NOT_FOUND') throw error;
    skipReason = 'Playwright is unavailable; set IRIS_SITE_PLAYWRIGHT to an existing local package to run browser regressions.';
}
const missing = demoPrerequisites();
if (!skipReason && missing.length) skipReason = `The demo cannot be built here: ${missing.join('; ')}`;

const mime = {
    '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8', '.txt': 'text/plain; charset=utf-8', '.svg': 'image/svg+xml',
    '.webp': 'image/webp', '.png': 'image/png', '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.woff2': 'font/woff2',
    '.webmanifest': 'application/manifest+json', '.glb': 'model/gltf-binary', '.vrm': 'model/gltf-binary',
    '.vrma': 'model/gltf-binary', '.ktx2': 'image/ktx2', '.wasm': 'application/wasm', '.mp3': 'audio/mpeg',
};

// The production headers on a temporary http origin: no HSTS, no upgrade-insecure-requests.
function headersFrom(name) {
    const headers = {};
    const snippet = readFileSync(join(siteRoot, 'deploy', 'nginx', name), 'utf8');
    for (const match of snippet.matchAll(/^add_header\s+(\S+)\s+"([^"]*)"\s+always;/gm)) {
        if (match[1] !== 'Strict-Transport-Security') headers[match[1]] = match[2].replace(/\s*upgrade-insecure-requests;?/, '');
    }
    return headers;
}
const siteHeaders = headersFrom('iris-os-security-headers.conf');
const demoHeaders = headersFrom('iris-os-demo-security-headers.conf');

let server;
let browser;
let origin;
let demoOut;
let webgl = false;
const served = [];   // { method, path, bodyBytes, sentBytes }

function inside(root, file) {
    return file.startsWith(root.endsWith(sep) ? root : `${root}${sep}`);
}

before(async () => {
    if (skipReason) return;
    demoOut = mkdtempSync(join(tmpdir(), 'iris-demo-browser-'));
    await buildDemo({ out: demoOut, quiet: true });
    server = createServer((request, response) => {
        const chunks = [];
        request.on('data', (chunk) => chunks.push(chunk));
        request.on('end', () => {
            const path = decodeURIComponent(new URL(request.url, 'http://127.0.0.1').pathname);
            const entry = { method: request.method, path, bodyBytes: Buffer.concat(chunks).length, sentBytes: 0 };
            served.push(entry);
            const demo = path === '/demo' || path.startsWith('/demo/');
            const headers = demo ? demoHeaders : siteHeaders;
            if (path === '/demo') {
                response.writeHead(301, { ...headers, Location: '/demo/' }).end();
                return;
            }
            try {
                const root = demo ? demoOut : siteRoot;
                const rest = demo ? path.slice('/demo/'.length) || 'index.html' : (path === '/' ? 'index.html' : `.${path}`);
                const file = resolve(root, rest.endsWith('/') ? `${rest}index.html` : rest);
                if (!inside(root, file) || !statSync(file).isFile()) throw new Error('not found');
                const body = readFileSync(file);
                entry.sentBytes = body.length;
                response.writeHead(200, { ...headers, 'Content-Type': mime[extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
                response.end(body);
            } catch {
                response.writeHead(404, headers).end();
            }
        });
    });
    await new Promise((done, reject) => {
        server.once('error', reject);
        server.listen(0, '127.0.0.1', done);
    });
    origin = `http://127.0.0.1:${server.address().port}`;
    const options = { headless: true };
    if (process.env.IRIS_SITE_BROWSER_CHANNEL) options.channel = process.env.IRIS_SITE_BROWSER_CHANNEL;
    if (process.env.IRIS_SITE_BROWSER_ARGS) options.args = process.env.IRIS_SITE_BROWSER_ARGS.split(/\s+/).filter(Boolean);
    browser = await playwright.chromium.launch(options);
    const probe = await browser.newPage();
    webgl = await probe.evaluate(() => Boolean(document.createElement('canvas').getContext('webgl2')));
    await probe.close();
}, { timeout: 300000 });

after(async () => {
    try {
        if (browser) await browser.close();
    } finally {
        if (server) {
            server.closeAllConnections();
            await new Promise((done) => server.close(done));
        }
        if (demoOut) rmSync(demoOut, { recursive: true, force: true });
    }
});

/** True (and the test is marked skipped) when the headless browser cannot draw WebGL 2. */
function noWebgl(t) {
    if (webgl) return false;
    t.skip('This headless browser has no WebGL 2; the demo cannot draw.');
    return true;
}

/** A browser context that records everything the page asks for and every problem it reports. */
async function demoContext(t, contextOptions = {}) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, ...contextOptions });
    const seen = { requests: [], external: [], sockets: [], errors: [], workers: 0 };
    context.on('request', (request) => {
        const url = new URL(request.url());
        seen.requests.push({ url: request.url(), method: request.method(), body: request.postDataBuffer()?.length ?? 0 });
        if (url.protocol !== 'blob:' && url.origin !== origin) seen.external.push(request.url());
    });
    await context.route('**/*', (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
    await context.addInitScript(() => {
        window.__cspViolations = [];
        addEventListener('securitypolicyviolation', (event) => {
            window.__cspViolations.push(`${event.violatedDirective} ${event.blockedURI}`);
        });
        localStorage.setItem('irisSite.tourDone', '1');
        sessionStorage.setItem('irisSite.booted', '1');
    });
    const page = await context.newPage();
    // Without a graphics card she is drawn about once a second and a click waits for the page:
    // Playwright's 30 s ran out on GitHub's Windows machine (2026-12-30).
    page.setDefaultTimeout(120000);
    page.on('websocket', (socket) => seen.sockets.push(socket.url()));
    page.on('pageerror', (error) => seen.errors.push(`pageerror: ${error.message}`));
    page.on('console', (message) => { if (message.type() === 'error') seen.errors.push(message.text()); });
    t.after(() => context.close());
    return { context, page, seen };
}

async function openDemo(page) {
    const mark = served.length;
    const response = await page.goto(`${origin}/demo`);
    await page.waitForFunction(() => document.documentElement.dataset.irisReady === 'true', null, { timeout: 180000 });
    return { response, mark };
}

async function assertClean(page, seen) {
    assert.deepEqual(seen.external, [], 'no third-party requests');
    assert.deepEqual(seen.sockets, [], 'no WebSocket');
    assert.deepEqual(seen.errors, [], 'no console errors');
    assert.deepEqual(await page.evaluate(() => window.__cspViolations), [], 'nothing blocked by the CSP');
    for (const request of seen.requests) {
        const url = new URL(request.url);
        assert.equal(request.method, 'GET', request.url);
        assert.equal(request.body, 0, `${request.url} carries no body`);
        if (url.protocol !== 'blob:') assert.match(url.pathname, /^\/demo(\/|$)/, `${request.url} belongs to the demo`);
        assert.doesNotMatch(url.pathname, /^\/(api|ws)\b/);
    }
}

/** Screen point of a touch zone of hers ('top' of the head, or a 'cheek'), found with the page's own picker. */
function touchPoint(page, zone) {
    return page.evaluate((zone) => {
        const touch = window.iris.touchReactions;
        const rect = touch.canvas.getBoundingClientRect();
        const hits = [];
        for (let y = rect.top + 2; y < rect.bottom; y += 6) {
            for (let x = rect.left + 2; x < rect.right; x += 6) {
                const hit = touch.pickAt({ clientX: x, clientY: y });
                if (hit && (hit.zone === zone || (zone === 'cheek' && /^cheek/.test(hit.zone)))) hits.push([x, y]);
            }
        }
        if (!hits.length) return null;
        const cx = hits.reduce((sum, hit) => sum + hit[0], 0) / hits.length;
        const cy = hits.reduce((sum, hit) => sum + hit[1], 0) / hits.length;
        hits.sort((a, b) => Math.hypot(a[0] - cx, a[1] - cy) - Math.hypot(b[0] - cx, b[1] - cy));
        return { x: hits[0][0], y: hits[0][1] };
    }, zone);
}

const touchLevels = (page) => page.evaluate(() => ({
    ...window.iris.touchReactions.levels, pokes: window.iris.touchReactions.pokes.filter(Boolean).length,
    registered: window.iris.touchReactions.mood.pokes.length,
}));

/**
 * Waits, with the finger still on her, until a touch level passes 0.5. Her face moves one step per
 * drawn frame, and GitHub's Windows machine has no graphics card: about one frame a second, so a
 * reading after a fixed time found the poke already fading (0.498, 2026-12-29).
 */
async function untilLevel(page, name, message) {
    try {
        await page.waitForFunction((name) => window.iris.touchReactions.levels[name] > 0.5, name, { timeout: 60000 });
    } catch (error) {
        assert.fail(`${message}: ${JSON.stringify(await touchLevels(page))} (${error.message.split('\n')[0]})`);
    }
}

test('the homepage loads nothing of the demo until the visitor opens «Demo»', { skip: skipReason, timeout: 120000 }, async (t) => {
    const { page, seen } = await demoContext(t);
    const mark = served.length;
    await page.goto(origin, { waitUntil: 'load' });
    await page.waitForLoadState('networkidle');
    assert.deepEqual(served.slice(mark).filter((entry) => entry.path.startsWith('/demo')).map((entry) => entry.path), []);
    const link = page.locator('a[data-demo-link]');
    assert.equal(await link.getAttribute('href'), 'demo/');
    assert.equal((await link.textContent()).trim(), 'Demo');
    assert.equal(await page.locator('link[rel~="preload"][href*="demo"], link[rel~="prefetch"][href*="demo"], link[rel~="modulepreload"]').count(), 0);
    await link.click();
    await page.waitForURL(`${origin}/demo/`);
    assert.deepEqual(seen.external, []);
});

test('desktop: Iris appears under the demo CSP, with no Core, WebSocket or third-party requests', { skip: skipReason, timeout: 600000 }, async (t) => {
    if (noWebgl(t)) return;
    const { page, seen } = await demoContext(t);
    const { response, mark } = await openDemo(page);
    const csp = response.headers()['content-security-policy'];
    assert.match(csp, /script-src 'self' 'wasm-unsafe-eval';/);
    assert.match(csp, /require-trusted-types-for 'script'; trusted-types default/);
    assert.doesNotMatch(csp, /'unsafe-inline'|'unsafe-eval'/);
    assert.equal(response.headers()['x-frame-options'], 'DENY');
    assert.equal(served[mark].method === 'GET' && served[mark].path, '/demo', '/demo redirects to /demo/');

    // First load: the web avatar, one room, two rest clips; about 15.5 MB, all from the demo.
    const first = served.slice(mark);
    const firstBytes = first.reduce((sum, entry) => sum + entry.sentBytes, 0);
    t.diagnostic(`first load: ${first.length} requests, ${(firstBytes / 1048576).toFixed(2)} MB, time to Iris `
        + `${await page.evaluate(() => document.documentElement.dataset.timeToIris)} ms`);
    // 16 MB since her face skin keeps its full 2048 picture (+0.5 MB): at 1024 the close-up
    // showed grey blotches (2026-12-03).
    assert.ok(firstBytes < 16 * 1048576, `first load is ${firstBytes} bytes`);
    assert.equal(first.filter((entry) => /\.vrm$/.test(entry.path)).length, 1);
    assert.ok(first.some((entry) => /\/iris-web-[\w-]{8}\.vrm$/.test(entry.path)));
    assert.equal(first.filter((entry) => /window-city/.test(entry.path)).length, 1, 'one room at start');
    assert.ok(first.filter((entry) => /\.vrma$/.test(entry.path)).length <= 3, 'only the rest clips at start');

    // A pose downloads its clip when asked for; a room only its window.
    let before = served.length;
    await page.locator('button[data-panel="poses"]').click();
    await page.locator('button[data-action="pose"][data-value="wave"]').click();
    await page.waitForFunction(() => !document.querySelector('button[data-value="wave"]').hasAttribute('aria-busy'));
    assert.deepEqual(served.slice(before).map((entry) => entry.path.replace(/-[\w-]{8}\./, '.')), ['/demo/assets/iris_wave.vrma']);

    await page.locator('button[data-panel="emotions"]').click();
    await page.locator('button[data-action="emotion"][data-value="feliz"]').click();
    assert.equal(await page.evaluate(() => window.iris.presentation.emotion), 'feliz');

    before = served.length;
    await page.locator('button[data-panel="rooms"]').click();
    await page.locator('button[data-action="room"][data-value="sakura"]').click();
    await page.waitForFunction(() => performance.getEntriesByType('resource').some((entry) => /sakura-window-city/.test(entry.name)));
    await page.waitForTimeout(500);
    assert.deepEqual(served.slice(before).map((entry) => entry.path.replace(/-[\w-]{8}\./, '.')), ['/demo/assets/sakura-window-city.ktx2']);

    await page.locator('button[data-panel="voice"]').click();
    await page.locator('button[data-action="voice"][data-value="hola"]').click();
    await page.waitForFunction(() => /Hola, soy Iris/.test(document.getElementById('caption').textContent));

    await page.locator('button[data-panel="explore"]').click();
    await page.locator('button[data-action="view"][data-value="isometricView"]').click();
    assert.equal(await page.evaluate(() => window.iris.inspectorMode), true);
    await page.locator('button[data-action="explore-off"]').click();
    assert.equal(await page.evaluate(() => window.iris.inspectorMode), false);

    await page.locator('button[data-action="credits"]').click();
    assert.match(await page.locator('#licence-text').textContent(), /Cristian Betancourt/);
    await page.locator('button[data-action="credits-close"]').click();

    await assertClean(page, seen);
});

test('phone: «Mimos» answers touch on her head and cheeks, with the light preset', { skip: skipReason, timeout: 600000 }, async (t) => {
    if (noWebgl(t)) return;
    const { context, page, seen } = await demoContext(t, {
        viewport: { width: 375, height: 812 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    });
    await openDemo(page);
    const look = await page.evaluate(() => ({
        device: document.documentElement.dataset.device, quality: window.iris.graphicsQuality.quality,
        ratio: window.iris.renderer.getPixelRatio(), bloom: Boolean(window.iris.graphicsQuality.getBloom?.()?.enabled),
    }));
    // «Ahorro» without its 0.75 scale: at a 2x screen she draws at 1.5 (PHONE_PIXEL_RATIO).
    assert.deepEqual(look, { device: 'phone', quality: 'saving', ratio: 1.5, bloom: false });
    const banner = await page.locator('.banner').evaluate((element) => element.getBoundingClientRect().height);
    assert.ok(banner < 64, `the banner keeps to two lines on a phone (${banner}px)`);
    // Every control is on screen (two rows on a phone, no hidden strip).
    for (const box of await page.locator('.dock button').evaluateAll((buttons) => buttons.map((b) => b.getBoundingClientRect().toJSON()))) {
        assert.ok(box.left >= 0 && box.right <= 375 && box.bottom <= 812, JSON.stringify(box));
    }

    await page.locator('button[data-action="mimos"]').tap();
    await page.waitForFunction(() => window.iris.touchReactions.closeUp.blend >= 1);
    await page.waitForTimeout(400);
    const top = await touchPoint(page, 'top');
    const cheek = await touchPoint(page, 'cheek');
    assert.ok(top && cheek, 'her head and a cheek are on screen in the close-up');
    assert.ok(top.y > 70, 'the top of her head is below the banner');

    const cdp = await context.newCDPSession(page);
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: top.x, y: top.y }] });
    for (let i = 0; i < 24; i += 1) {
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: top.x + Math.sin(i / 2) * 16, y: top.y }] });
        await page.waitForTimeout(35);
    }
    await untilLevel(page, 'closed', 'stroking her head closes her eyes');
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await page.waitForTimeout(700);

    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: cheek.x, y: cheek.y }] });
    await untilLevel(page, 'alert', 'a finger on her cheek opens her eyes');
    const pressed = await touchLevels(page);
    assert.ok(pressed.pokes >= 1, `a poke dents her cheek: ${JSON.stringify(pressed)}`);
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await page.waitForFunction(() => window.iris.touchReactions.mood.pokes.length >= 1);
    await assertClean(page, seen);
});

test('own avatar: a local .vrm is shown in the room and never leaves the browser', { skip: skipReason, timeout: 600000 }, async (t) => {
    if (noWebgl(t)) return;
    const { page, seen } = await demoContext(t);
    await openDemo(page);
    const memory = () => page.evaluate(() => ({ ...window.iris.renderer.info.memory }));
    const start = await memory();
    await page.locator('button[data-panel="avatar"]').click();
    assert.match(await page.locator('#avatar-formats').textContent(), /Hasta 150 MB\. En la app completa también puedes usar archivos RAR, 7z y PMX/);

    const mark = served.length;
    const pageMark = seen.requests.length;
    await page.setInputFiles('#avatar-file', WEB_AVATAR);
    await page.waitForFunction(() => /^Listo/.test(document.getElementById('avatar-status').textContent), null, { timeout: 180000 });
    assert.match(await page.locator('#avatar-status').textContent(), /Solo existe en esta pestaña/);
    // The server got no request with a body, and nothing but the demo's own clips.
    for (const entry of served.slice(mark)) {
        assert.equal(entry.method, 'GET');
        assert.equal(entry.bodyBytes, 0);
        assert.match(entry.path, /^\/demo\/assets\/iris_[\w-]+\.vrma$/, `${entry.path} after the file was chosen`);
    }
    // In the page, the file was only read through blob: URLs.
    const size = statSync(WEB_AVATAR).size;
    for (const request of seen.requests.slice(pageMark)) {
        assert.ok(request.url.startsWith('blob:') || request.url.startsWith(`${origin}/demo/assets/iris_`), request.url);
        assert.ok(request.body < size);
    }

    // Back to Iris: the visitor's model is gone from the GPU.
    await page.locator('#back-to-iris').click();
    await page.waitForFunction(() => document.getElementById('back-to-iris').hidden, null, { timeout: 180000 });
    assert.deepEqual(await memory(), start);

    // Clear refusals: another format, a file that is not glTF, a glTF without VRM.
    await page.setInputFiles('#avatar-file', { name: 'mia.pmx', mimeType: 'application/octet-stream', buffer: Buffer.from('PMX ') });
    assert.match(await page.locator('#avatar-status').textContent(), /«mia\.pmx» no es un \.vrm\. .*RAR, 7z y PMX/);
    await page.setInputFiles('#avatar-file', { name: 'roto.vrm', mimeType: 'application/octet-stream', buffer: Buffer.from('hola, no soy un modelo') });
    await page.waitForFunction(() => /no parece un VRM/.test(document.getElementById('avatar-status').textContent));
    const glb = (json) => {
        const text = Buffer.from(JSON.stringify(json));
        const padded = Buffer.concat([text, Buffer.alloc((4 - (text.length % 4)) % 4, 0x20)]);
        const head = Buffer.alloc(20);
        head.write('glTF', 0);
        head.writeUInt32LE(2, 4);
        head.writeUInt32LE(20 + padded.length, 8);
        head.writeUInt32LE(padded.length, 12);
        head.writeUInt32LE(0x4e4f534a, 16);
        return Buffer.concat([head, padded]);
    };
    await page.setInputFiles('#avatar-file', { name: 'modelo.vrm', mimeType: 'model/gltf-binary', buffer: glb({ asset: { version: '2.0' } }) });
    await page.waitForFunction(() => /es un modelo 3D, pero no un avatar VRM/.test(document.getElementById('avatar-status').textContent));
    // Says VRM but holds nothing: the loader fails and Iris stays.
    const empty = glb({ asset: { version: '2.0' }, extensionsUsed: ['VRMC_vrm'], extensions: { VRMC_vrm: {} } });
    await page.setInputFiles('#avatar-file', { name: 'vacio.vrm', mimeType: 'model/gltf-binary', buffer: empty });
    await page.waitForFunction(() => /^No pude/.test(document.getElementById('avatar-status').textContent), null, { timeout: 60000 });
    assert.ok(await page.evaluate(() => Boolean(window.iris.avatarManager.avatar?.vrm)), 'Iris is still there');
    assert.deepEqual(await memory(), start);
    const loaderErrors = seen.errors.splice(0);
    t.diagnostic(`console errors while refusing vacio.vrm: ${JSON.stringify(loaderErrors)}`);

    // Dropping a file on the page goes through the same checks.
    await page.evaluate(() => {
        const data = new DataTransfer();
        data.items.add(new File(['x'], 'arrastrado.fbx'));
        dispatchEvent(new DragEvent('drop', { dataTransfer: data, bubbles: true, cancelable: true }));
    });
    assert.match(await page.locator('#avatar-status').textContent(), /«arrastrado\.fbx» no es un \.vrm/);
    await assertClean(page, seen);
});
