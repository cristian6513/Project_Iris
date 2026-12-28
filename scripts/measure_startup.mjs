/**
 * How long IRIS takes to appear, on a compiled web build and the PC's real graphics card.
 *
 *   node scripts/build_web.mjs --output C:/temp/web
 *   node scripts/measure_startup.mjs --web C:/temp/web --output C:/temp/medicion.json [--runs 3]
 *
 * It serves the build with synthetic APIs (no Core, no engine, no profile, nothing outside
 * 127.0.0.1), opens it in a headless Edge of its own with a throwaway profile, and repeats. A
 * headless window renders at full rate; a hidden pane does not, so never measure in one.
 *
 * Each run opens her twice: `first`, with nothing cached, as the first time after installing or
 * after a driver update; and `daily`, again in the same browser, with the graphics card's compiled
 * shaders at hand. Run it with nothing else working on the PC.
 *
 * What each number is:
 *  - firstImage: the loading screen goes away over a frame with the avatar in it.
 *  - usable: that, plus the connection, the microphone button and the clips to rest, greet,
 *    listen, think and talk, with one of them playing.
 *  - allClips: every clip of the library is loaded.
 *  - MB: what the page had downloaded by then (this PC's disk: no network time in it).
 *  - blocked: long tasks, over 50 ms, summed as their excess until she is usable.
 *  - worstFrame / slowFrames: after the first image, the longest gap between two frames and how
 *    many passed 50 ms, until `settle` seconds later.
 *  - gpuMB: dedicated memory Windows gives the browser's GPU process. textureMB: the pictures of
 *    the scene, counted from their sizes and formats.
 */
import { createHash } from 'node:crypto';
import { execFile, spawn } from 'node:child_process';
import { createReadStream, existsSync, readFileSync, statSync } from 'node:fs';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import http from 'node:http';
import { tmpdir } from 'node:os';
import { extname, join, resolve, sep } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const TYPES = {
    '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
    '.wasm': 'application/wasm', '.png': 'image/png', '.woff2': 'font/woff2', '.vrm': 'model/gltf-binary',
    '.vrma': 'model/gltf-binary', '.glb': 'model/gltf-binary',
};
export const BASIC_CLIPS = Object.freeze(['idle', 'wave', 'listen', 'think', 'talk']);
const EDGE = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'];

/** The library's answer, as core/animation_library.py gives it. */
export function animationSnapshot(face) {
    const manifest = JSON.parse(readFileSync(join(face, 'animations/manifest.json'), 'utf8'));
    const resources = Object.fromEntries(Object.entries(manifest.clips).map(([name, filename]) => {
        const revision = createHash('sha256').update(readFileSync(join(face, 'animations', filename))).digest('hex');
        return [name, { filename, format: filename.split('.').pop().toLowerCase(), revision, source: 'factory',
            url: `/face/animations/${encodeURIComponent(filename)}?v=${revision}` }];
    }));
    const snapshot = { manifest, resources };
    return { ...snapshot, revision: createHash('sha256').update(JSON.stringify(snapshot)).digest('hex') };
}

/** Serves `web`, with `overrides` (url path → file) in front of it. */
export async function serve(web, { config = {}, overrides = {} } = {}) {
    const root = resolve(web);
    const snapshot = animationSnapshot(join(root, 'face'));
    const answers = {
        '/api/config': { avatar_vrm_path: '', room_enabled: true, room_theme: 'cyber', visual_theme: 'iris', visual_theme_selected: true,
            assistant_name: 'IRIS', iris_version: 'medición', render_quality: 'balanced', render_fps_limit: 60, ...config },
        '/api/animation-manifest': snapshot,
    };
    const sockets = new Set();
    const server = http.createServer((request, response) => {
        const path = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
        if (path.startsWith('/api/')) {
            if (path === '/api/animation-manifest') {
                const etag = `"${snapshot.revision}"`;
                if (request.headers['if-none-match'] === etag) return response.writeHead(304, { ETag: etag }).end();
                response.setHeader('ETag', etag);
            }
            response.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-cache' });
            return response.end(JSON.stringify(answers[path] ?? {}));
        }
        let file = overrides[path] ? resolve(overrides[path]) : resolve(root, '.' + path);
        if (!overrides[path] && file !== root && !file.startsWith(root + sep)) return response.writeHead(403).end();
        if (existsSync(file) && statSync(file).isDirectory()) file = join(file, 'index.html');
        if (!existsSync(file)) return response.writeHead(404).end();
        response.writeHead(200, { 'Content-Type': TYPES[extname(file).toLowerCase()] || 'application/octet-stream',
            'Content-Length': statSync(file).size, 'Cache-Control': 'no-cache' });
        createReadStream(file).pipe(response);
    });
    server.on('upgrade', (request, socket) => {
        const accept = createHash('sha1').update(request.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
        const protocol = request.headers['sec-websocket-protocol'];
        socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
            + (protocol ? `Sec-WebSocket-Protocol: ${protocol.split(',')[0].trim()}\r\n` : '') + `Sec-WebSocket-Accept: ${accept}\r\n\r\n`);
        sockets.add(socket);
        socket.on('close', () => sockets.delete(socket));
        socket.on('error', () => sockets.delete(socket));
        socket.on('data', () => {});
    });
    await new Promise(done => server.listen(0, '127.0.0.1', done));
    return { origin: `http://127.0.0.1:${server.address().port}`, clips: Object.keys(snapshot.resources).length,
        close: () => { for (const socket of sockets) socket.destroy(); server.closeAllConnections(); return new Promise(done => server.close(done)); } };
}

/** An Edge of its own, spoken to over the DevTools protocol: nothing to install. */
export async function openBrowser({ executable = EDGE.find(existsSync), size = [1440, 900], args = [] } = {}) {
    if (!executable) throw new Error('Microsoft Edge is needed for this measurement.');
    const profile = await mkdtemp(join(tmpdir(), 'iris-medicion-'));
    const child = spawn(executable, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
        `--window-size=${size.join(',')}`, '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-sync',
        '--disable-background-networking', '--disable-component-update', '--mute-audio', '--enable-precise-memory-info',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', ...args, 'about:blank'], { stdio: 'ignore' });
    const portFile = join(profile, 'DevToolsActivePort');
    for (let i = 0; i < 200 && !existsSync(portFile); i++) await sleep(50);
    await sleep(100);
    const [port, path] = readFileSync(portFile, 'utf8').trim().split('\n');
    const socket = new WebSocket(`ws://127.0.0.1:${port}${path}`);
    await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
    let last = 0;
    const waiting = new Map(), listeners = new Set();
    socket.onmessage = ({ data }) => {
        const message = JSON.parse(data);
        if (message.id) {
            const { done, fail } = waiting.get(message.id);
            waiting.delete(message.id);
            if (message.error) fail(new Error(message.error.message)); else done(message.result);
        } else for (const listener of listeners) listener(message);
    };
    const send = (method, params = {}, sessionId) => new Promise((done, fail) => {
        waiting.set(++last, { done, fail });
        socket.send(JSON.stringify({ id: last, method, params, sessionId }));
    });
    return {
        send, listeners,
        async page(script = '') {
            const { targetId } = await send('Target.createTarget', { url: 'about:blank', newWindow: true, width: size[0], height: size[1] });
            const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
            const call = (method, params) => send(method, params, sessionId);
            await call('Page.enable');
            await call('Runtime.enable');
            const messages = [];
            listeners.add(({ sessionId: from, method, params }) => {
                if (from !== sessionId) return;
                if (method === 'Runtime.exceptionThrown') messages.push(params.exceptionDetails.exception?.description || params.exceptionDetails.text);
                if (method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(params.type)) {
                    messages.push(`${params.type}: ${params.args.map(arg => arg.value ?? arg.description ?? '').join(' ')}`);
                }
            });
            if (script) await call('Page.addScriptToEvaluateOnNewDocument', { source: script });
            return {
                call, messages,
                goto: url => call('Page.navigate', { url }),
                async evaluate(expression) {
                    const { result, exceptionDetails } = await call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
                    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
                    return result.value;
                },
                async until(expression, { timeout = 60_000, every = 50 } = {}) {
                    const end = Date.now() + timeout;
                    while (Date.now() < end) {
                        const value = await this.evaluate(expression).catch(() => null);
                        if (value) return value;
                        await sleep(every);
                    }
                    throw new Error(`Timed out: ${expression}\n${messages.slice(-8).join('\n')}`);
                },
                async screenshot(file, clip = null) {
                    const { data } = await call('Page.captureScreenshot', { format: 'png', ...(clip ? { clip: { scale: 1, ...clip } } : {}) });
                    await writeFile(file, Buffer.from(data, 'base64'));
                },
                close: () => send('Target.closeTarget', { targetId }),
            };
        },
        async close() {
            await send('Browser.close').catch(() => {});
            await new Promise(done => { child.once('exit', done); setTimeout(done, 3000); });
            socket.close();
            // Edge's helpers let go of the profile a moment after it ends.
            await rm(profile, { recursive: true, force: true, maxRetries: 20, retryDelay: 150 }).catch(() => {});
        },
    };
}

/** Runs in the page from its first instant; reads what the app itself exposes. */
function watchStartup(basicClips) {
    if (globalThis.__startup || window.top !== window) return;
    performance.setResourceTimingBufferSize?.(3000);
    const marks = {}, frames = [], tasks = [];
    globalThis.__startup = { marks, frames, tasks };
    const mark = name => { marks[name] ??= performance.now(); };
    try { new PerformanceObserver(list => { for (const { startTime, duration } of list.getEntries()) tasks.push([startTime, duration]); }).observe({ type: 'longtask', buffered: true }); } catch { /* not supported */ }
    let before = 0;
    const look = () => {
        requestAnimationFrame(look);
        const now = performance.now();  // the frame's own time is the one it was asked for at
        if (marks.firstImage && before) frames.push([now, now - before]);
        before = now;
        const app = window.iris;
        if (app?.renderer) mark('engine');
        if (app?.room) mark('room');
        if (app?.avatarManager?.avatar?.vrm) mark('avatar');
        const loading = document.getElementById('loading-screen');
        if (app?.avatarManager?.avatar?.vrm && loading?.classList.contains('hidden')) mark('firstImage');
        const player = app?.idle?._vrmaPlayer;
        const loaded = name => player.actions.has(name);   // `hasAnimation` counts those on their way too
        if (player?.currentName && loaded(player.currentName)) mark('moving');
        if (marks.firstImage && app.ws?.connected && app.manualVoice && marks.moving
            && basicClips.every(loaded)) mark('usable');
        if (player?.clips.size >= globalThis.__clipCount) mark('allClips');
    };
    requestAnimationFrame(look);
}

/** Bytes of a texture on the card, with its mip levels. */
function textureBytes() {
    const seen = new Set();
    let bytes = 0, compressed = 0;
    const add = texture => {
        if (!texture?.isTexture || seen.has(texture.source)) return;
        seen.add(texture.source);
        if (texture.isCompressedTexture) {
            for (const level of texture.mipmaps) { bytes += level.data?.byteLength ?? 0; compressed += level.data?.byteLength ?? 0; }
            return;
        }
        const image = texture.image;
        if (image?.width) bytes += image.width * image.height * 4 * (texture.generateMipmaps ? 4 / 3 : 1);
    };
    window.iris.scene.traverse(object => {
        for (const material of [object.material].flat()) {
            if (!material) continue;
            for (const value of Object.values(material)) add(value);
            for (const uniform of Object.values(material.uniforms || {})) add(uniform?.value);
        }
    });
    return { textureMB: bytes / 2 ** 20, compressedMB: compressed / 2 ** 20, pictures: seen.size };
}

const execute = promisify(execFile);
/** What Windows counts for this browser: dedicated GPU memory and the page's private memory. */
async function windowsMemory(browser) {
    if (process.platform !== 'win32') return {};
    const { processInfo } = await browser.send('SystemInfo.getProcessInfo');
    const gpu = processInfo.find(item => item.type === 'GPU')?.id;
    const pages = processInfo.filter(item => item.type === 'renderer').map(item => item.id);
    const script = `$g=(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -ErrorAction SilentlyContinue | Where-Object Name -like 'pid_${gpu}_*' | Measure-Object DedicatedUsage -Sum).Sum;`
        + `$p=(Get-Process -Id ${pages.join(',')} -ErrorAction SilentlyContinue | Measure-Object PrivateMemorySize64 -Maximum).Maximum; "$g $p"`;
    try {
        const { stdout } = await execute('powershell', ['-NoProfile', '-NonInteractive', '-Command', script], { timeout: 30_000 });
        const [g, p] = stdout.trim().split(/\s+/).map(Number);
        return { gpuMB: g ? g / 2 ** 20 : null, pageMB: p ? p / 2 ** 20 : null };
    } catch { return {}; }
}

async function readStartup(page) {
    const data = await page.evaluate(`(() => {
        const { marks, frames, tasks } = __startup;
        const files = performance.getEntriesByType('resource');
        const mb = until => files.reduce((sum, file) => sum + (file.responseEnd && file.responseEnd <= until ? file.encodedBodySize : 0), 0) / 2 ** 20;
        const gl = iris.renderer.getContext(), info = gl.getExtension('WEBGL_debug_renderer_info');
        return { ...marks,
            mbFirst: mb(marks.firstImage), mbUsable: mb(marks.usable), mbEnd: mb(Infinity), files: files.length,
            filesFirst: files.filter(file => file.responseEnd <= marks.firstImage).length,
            blocked: tasks.reduce((sum, [at, time]) => sum + (at < marks.usable ? time - 50 : 0), 0),
            longestBlock: Math.max(0, ...tasks.map(task => task[1])),
            worstFrame: Math.max(0, ...frames.map(frame => frame[1])), slowFrames: frames.filter(frame => frame[1] > 50).length,
            clipsLoaded: iris.idle._vrmaPlayer.clips.size, webglTextures: iris.renderer.info.memory.textures,
            ...(${textureBytes})(), renderer: gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER) };
    })()`);
    await page.call('HeapProfiler.enable');
    await page.call('HeapProfiler.collectGarbage');
    data.jsMB = await page.evaluate('performance.memory.usedJSHeapSize / 2 ** 20');
    return data;
}

export async function measureOnce({ origin, clips, settle = 4, executable, screenshot = null }) {
    const browser = await openBrowser({ executable });
    try {
        const page = await browser.page(`globalThis.__clipCount=${clips};(${watchStartup})(${JSON.stringify(BASIC_CLIPS)});`);
        const open = async () => {
            await page.goto(origin + '/face/');
            await page.until('globalThis.__startup?.marks.usable');
            await sleep(settle * 1000);
            return readStartup(page);
        };
        const first = await open();
        if (screenshot) await page.screenshot(screenshot);
        Object.assign(first, await windowsMemory(browser));
        const daily = await open();
        return { first, daily, messages: page.messages.slice(0, 20) };
    } finally {
        await browser.close();
    }
}

/** Middle value and spread of each number across runs. */
export function summarize(runs) {
    const summary = {};
    for (const key of Object.keys(runs[0] ?? {})) {
        const values = runs.map(run => run[key]).filter(value => typeof value === 'number' && Number.isFinite(value)).sort((a, b) => a - b);
        if (values.length) summary[key] = { median: (values[(values.length - 1) >> 1] + values[values.length >> 1]) / 2, min: values[0], max: values.at(-1), runs: values.length };
    }
    return summary;
}

const TABLE = [
    ['firstImage', 'Primera imagen con el avatar', 's'], ['usable', 'Se puede usar', 's'], ['allClips', 'Todas las animaciones', 's'],
    ['mbFirst', 'Descargado a la primera imagen', 'MB'], ['mbUsable', 'Descargado al poder usarla', 'MB'], ['mbEnd', 'Descargado al final', 'MB'],
    ['blocked', 'Página bloqueada hasta poder usarla', 's'], ['longestBlock', 'Bloqueo más largo', 's'], ['worstFrame', 'Peor tirón después de aparecer', 'ms'], ['slowFrames', 'Fotogramas de más de 50 ms', ''],
    ['jsMB', 'Memoria JS', 'MB'], ['pageMB', 'Memoria del proceso de la página', 'MB'], ['gpuMB', 'Memoria de vídeo del navegador', 'MB'],
    ['textureMB', 'Texturas de la escena', 'MB'], ['webglTextures', 'Número de texturas', ''],
];
export function table(summary) {
    return TABLE.filter(([key]) => summary[key]).map(([key, label, unit]) => {
        const show = value => unit === 's' ? (value / 1000).toFixed(2) : unit === 'MB' ? value.toFixed(1) : String(Math.round(value));
        const { median, min, max } = summary[key];
        return `${label.padEnd(38)}${show(median).padStart(8)} ${unit.padEnd(3)} (${show(min)}–${show(max)})`;
    }).join('\n');
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
    const option = (name, fallback) => { const at = process.argv.indexOf(`--${name}`); return at < 0 ? fallback : process.argv[at + 1]; };
    const web = option('web');
    if (!web) throw new Error('Usage: node scripts/measure_startup.mjs --web BUILD [--output FILE.json] [--runs 3] [--settle 4] [--avatar FILE.vrm] [--screenshot FILE.png]');
    const avatar = option('avatar');
    const server = await serve(web, { overrides: avatar ? { '/face/animations/iris.vrm': avatar } : {} });
    const runs = [];
    const started = Date.now();
    try {
        for (let i = 0; i < Number(option('runs', 3)); i++) {
            runs.push(await measureOnce({ ...server, settle: Number(option('settle', 4)), executable: option('browser'),
                screenshot: i === 0 ? option('screenshot', null) : null }));
        }
    } finally { await server.close(); }
    const summary = { first: summarize(runs.map(run => run.first)), daily: summarize(runs.map(run => run.daily)) };
    console.log(`${runs.length} arranques en ${((Date.now() - started) / 1000).toFixed(0)} s · ${runs[0].first.renderer} · ${runs[0].first.clipsLoaded}/${server.clips} animaciones`);
    console.log(`\nPRIMERA VEZ (nada en caché)\n${table(summary.first)}\n\nCADA DÍA (con la caché de la gráfica)\n${table(summary.daily)}`);
    const odd = [...new Set(runs.flatMap(run => run.messages))];
    if (odd.length) console.log('\nAvisos de la página:\n' + odd.map(line => '  ' + line.slice(0, 180)).join('\n'));
    if (option('output')) await writeFile(option('output'), JSON.stringify({ web: resolve(web), avatar: avatar ?? null, date: new Date().toISOString(), summary, runs }, null, 1) + '\n');
}
