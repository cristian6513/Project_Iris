/*
 * The web demo of IRIS (pagina-iris/demo → /demo/ on the site), without a browser: its small
 * modules, its content, the site build that adds it and the nginx/preview headers that serve it.
 * The browser checks (Core calls, uploads, CSP, touch) are in pagina_iris_demo_browser.test.mjs.
 *
 * node --test tests/js/pagina_iris_demo.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

import { build } from '../../pagina-iris/scripts/build.mjs';
import { buildDemo, demoManifest, demoPrerequisites } from '../../pagina-iris/scripts/build-demo.mjs';
import { closeUpWiden, isPhone, maxPixelRatioFor, qualityFor } from '../../pagina-iris/demo/src/device.js';
import {
    FULL_APP_FORMATS, LocalAvatarError, MAX_AVATAR_MB, assertVrmFile, loadFailureMessage, rejectReason,
} from '../../pagina-iris/demo/src/local_avatar.js';
import { PoseLibrary, demoSnapshot } from '../../pagina-iris/demo/src/poses.js';
import { allowScriptURL } from '../../pagina-iris/demo/src/trusted_types.js';
import { VoiceLines } from '../../pagina-iris/demo/src/voice.js';
import { EMOTION_NAMES } from '../../face/js/emotions.js';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const SITE = join(ROOT, 'pagina-iris');
const DEMO = join(SITE, 'demo');
const read = (path) => readFileSync(path, 'utf8');
const readJson = (path) => JSON.parse(read(path));
const walk = (dir) => readdirSync(dir, { withFileTypes: true })
    .flatMap((entry) => (entry.isDirectory() ? walk(join(dir, entry.name)) : [join(dir, entry.name)]));
const MB = 1024 * 1024;
const demoMissing = demoPrerequisites();
const skipBuild = demoMissing.length ? `Demo prerequisites missing: ${demoMissing.join('; ')}` : false;

// ── Own avatar: local only, .vrm only ───────────────────────────────────────

test('own avatar: only .vrm files up to 150 MB, with plain Spanish reasons', () => {
    assert.equal(MAX_AVATAR_MB, 150);
    assert.equal(rejectReason({ name: 'mia.vrm', size: 12 * MB }), '');
    assert.equal(rejectReason({ name: 'MIA.VRM', size: 1 }), '');
    for (const name of ['mia.pmx', 'mia.zip', 'mia.rar', 'mia.7z', 'mia.glb', 'mia.vrm.exe', 'vrm']) {
        const reason = rejectReason({ name, size: MB });
        assert.match(reason, /no es un \.vrm/, name);
        assert.ok(reason.includes(FULL_APP_FORMATS), `${name}: says what the full app opens`);
    }
    assert.match(FULL_APP_FORMATS, /RAR, 7z y PMX/);
    assert.match(rejectReason({ name: 'vacia.vrm', size: 0 }), /está vacío/);
    assert.match(rejectReason({ name: 'enorme.vrm', size: 151 * MB }), /pesa 151 MB\. En la demo el máximo es 150 MB\./);
    assert.match(rejectReason(null), /Elige un archivo \.vrm/);
});

/** A binary glTF holding only this JSON. */
function glb(json) {
    const text = Buffer.from(JSON.stringify(json));
    const padded = Buffer.concat([text, Buffer.alloc((4 - (text.length % 4)) % 4, 0x20)]);
    const head = Buffer.alloc(20);
    head.write('glTF', 0);
    head.writeUInt32LE(2, 4);
    head.writeUInt32LE(20 + padded.length, 8);
    head.writeUInt32LE(padded.length, 12);
    head.writeUInt32LE(0x4e4f534a, 16);
    return Buffer.concat([head, padded]);
}

test('own avatar: only a binary glTF with VRM data is tried, and load errors read plainly', async () => {
    const asset = { version: '2.0' };
    await assert.doesNotReject(assertVrmFile(new File([glb({ asset, extensionsUsed: ['VRMC_vrm'] })], 'v1.vrm')));
    await assert.doesNotReject(assertVrmFile(new File([glb({ asset, extensions: { VRM: {} } })], 'v0.vrm')));
    await assert.doesNotReject(assertVrmFile(new File([readFileSync(join(DEMO, 'assets', 'iris-web.vrm'))], 'iris.vrm')));
    const refused = async (bytes, pattern) => assert.rejects(assertVrmFile(new File([bytes], 'x.vrm')),
        (error) => error instanceof LocalAvatarError && pattern.test(error.message));
    await refused('hola, no soy un modelo', /no parece un VRM/);
    await refused(glb({ asset }), /es un modelo 3D, pero no un avatar VRM/);
    await refused(glb({ asset }).subarray(0, 24), /parece dañado/);
    await refused(Buffer.from('glTF'), /parece dañado/);
    const file = { name: 'mia.vrm' };
    assert.match(loadFailureMessage(file, new Error('VRM humanoid is missing')), /esqueleto VRM/);
    assert.match(loadFailureMessage(file, new Error('out of memory')), /No pude abrir «mia\.vrm»/);
    assert.equal(loadFailureMessage(file, new LocalAvatarError('propio')), 'propio');
});

test('own avatar: the page reads the file through a blob: URL and never sends it', () => {
    const main = read(join(DEMO, 'src', 'main.js'));
    assert.match(main, /URL\.createObjectURL\(file\)/);
    assert.match(main, /URL\.revokeObjectURL/);
    // The only network read in the page is the IRIS avatar download (a same-origin asset URL).
    assert.deepEqual([...main.matchAll(/\bfetch\(([^)]*)\)/g)].map((match) => match[1]), ['AVATAR.url']);
    for (const source of walk(join(DEMO, 'src'))) {
        const text = read(source);
        assert.doesNotMatch(text, /XMLHttpRequest|sendBeacon|FormData|method:\s*['"]POST|new WebSocket|EventSource/,
            `${relative(ROOT, source)} must not send anything`);
    }
    const html = read(join(DEMO, 'index.html'));
    assert.match(html, /<input type="file" id="avatar-file" accept="\.vrm" hidden>/);
    assert.match(html, /no se sube a ningún sitio/);
});

// ── Poses, voice, Trusted Types, device ────────────────────────────────────

test('poses: the idle system only ever sees the clips already asked for', async () => {
    const manifest = { clips: { idle: 'iris_idle.vrma', wave: 'iris_wave.vrma', dance: 'iris_dance.vrma' }, idle_pool: ['idle'] };
    const urls = { idle: '/a/idle.vrma', wave: '/a/wave.vrma', dance: '/a/dance.vrma' };
    const snapshot = demoSnapshot(new Set(['wave', 'idle', 'nope']), { manifest, urls });
    assert.deepEqual(Object.keys(snapshot.manifest.clips), ['idle', 'wave']);
    assert.equal(snapshot.resources.wave.url, '/a/wave.vrma');
    assert.equal(snapshot.revision, 'demo:idle,wave');
    assert.deepEqual(snapshot.manifest.idle_pool, ['idle']);

    const applied = [];
    const played = [];
    const idle = {
        applyManifest: async (snap) => { applied.push(Object.keys(snap.manifest.clips)); return { failed: [] }; },
        _vrmaPlayer: { hasAnimation: (name) => applied.at(-1)?.includes(name) },
        trigger: (name) => { played.push(name); return true; },
    };
    const poses = new PoseLibrary({ getIdle: () => idle, startClips: ['idle'], urls, manifest });
    await poses.apply();
    assert.equal(await poses.play('dance'), true);
    assert.equal(await poses.play('missing'), false);
    assert.deepEqual(applied, [['idle'], ['dance', 'idle']]);
    assert.deepEqual(played, ['dance']);
});

test('voice: a line plays with its caption and emotion, and a second press stops it', async () => {
    const events = [];
    globalThis.window ??= new EventTarget();
    const listen = (type) => window.addEventListener(type, () => events.push(type));
    listen('IRIS:speech-start');
    listen('IRIS:speech-end');
    const audios = [];
    const audioFactory = (url) => {
        const audio = { url, paused: true, play() { this.paused = false; queueMicrotask(() => this.onplaying?.()); return Promise.resolve(); },
            pause() { this.paused = true; } };
        audios.push(audio);
        return audio;
    };
    const captions = [];
    const presentation = { calls: [], start(opts) { this.calls.push(['start', opts.emotion]); }, end() { this.calls.push(['end']); } };
    const lipSync = { calls: [], startAudioReactive(_a, opts) { this.calls.push(opts.text); }, stopAudioReactive() { this.calls.push('stop'); } };
    const voice = new VoiceLines({
        lines: [{ id: 'hola', url: '/v/hola.mp3', text: 'Hola.', emotion: 'feliz' }],
        getLipSync: () => lipSync, presentation, onCaption: (text) => captions.push(text), audioFactory,
    });
    assert.equal(voice.play('hola'), true);
    await new Promise((done) => setTimeout(done, 0));
    assert.deepEqual(captions, ['Hola.']);
    assert.deepEqual(presentation.calls, [['start', 'feliz']]);
    assert.deepEqual(lipSync.calls, ['Hola.']);
    assert.equal(voice.play('hola'), false, 'pressing the playing line stops it');
    assert.equal(audios[0].paused, true);
    assert.deepEqual(captions, ['Hola.', '']);
    assert.deepEqual(events, ['IRIS:speech-start', 'IRIS:speech-end']);
    assert.equal(voice.play('otra'), false);
});

test('Trusted Types: only Workers from this page\'s own blob: URLs', () => {
    // In Node there is no location: the policy then accepts nothing at all.
    assert.equal(allowScriptURL('blob:undefined/x', 'Worker constructor'), 'blob:undefined/x');
    assert.equal(allowScriptURL('blob:https://iris-os.cloud/x', 'Worker constructor'), null);
    const source = read(join(DEMO, 'src', 'trusted_types.js'));
    assert.match(source, /createPolicy\('default', \{\s*createScriptURL:/);
    assert.doesNotMatch(source, /createHTML|createScript\b/);
});

test('phones get the light preset and a wider Mimos close-up on tall screens', () => {
    assert.equal(qualityFor({ phone: true }), 'saving');
    assert.equal(qualityFor({ phone: false }), 'balanced');
    assert.equal(maxPixelRatioFor({ phone: true }), 1.5);
    assert.equal(maxPixelRatioFor({ phone: false }), 0);
    const media = (coarse) => () => ({ matches: coarse });
    assert.equal(isPhone({ matchMedia: media(true), width: 1280, height: 800 }), true);
    assert.equal(isPhone({ matchMedia: media(false), width: 375, height: 812 }), true);
    assert.equal(isPhone({ matchMedia: media(false), width: 1280, height: 800 }), false);
    assert.equal(closeUpWiden(1280 / 800), 1);
    assert.equal(closeUpWiden(0.9), 1);
    assert.equal(closeUpWiden(375 / 812), 1.5);
    assert.ok(closeUpWiden(0.75) > 1 && closeUpWiden(0.75) < 1.5);
    assert.equal(closeUpWiden(0), 1);
});

// ── Content, wording, licences ──────────────────────────────────────────────

test('content: every pose and clip exists in the app, and the page wording is plain', () => {
    const content = readJson(join(DEMO, 'content.json'));
    const manifest = readJson(join(ROOT, 'face', 'animations', 'manifest.json'));
    for (const name of [...content.start_clips, ...content.poses.map((pose) => pose.name)]) {
        assert.ok(manifest.clips[name], `${name} is in face/animations/manifest.json`);
        assert.ok(existsSync(join(ROOT, 'face', 'animations', manifest.clips[name])), `${name} clip file exists`);
    }
    assert.equal(content.poses.length, 15, 'about fifteen poses');
    // Every emotion of the app, each once (the demo had 8 of 12, 2026-12-04).
    assert.deepEqual(content.emotions.map((emotion) => emotion.name).sort(), [...EMOTION_NAMES].sort());
    assert.deepEqual(content.rooms.map((room) => room.name), ['cyber', 'sakura', 'hacker', 'classic']);
    const subset = demoManifest(manifest, ['idle', 'wave']);
    assert.deepEqual(Object.keys(subset.clips), ['idle', 'wave']);
    assert.throws(() => demoManifest(manifest, ['no-such-pose']), /no está en face\/animations\/manifest\.json/);

    const texts = [read(join(DEMO, 'index.html')), JSON.stringify(content), read(join(DEMO, 'src', 'main.js')),
        read(join(DEMO, 'src', 'local_avatar.js')), read(join(DEMO, 'assets', 'voice', 'voice-lines.json'))];
    for (const text of texts) {
        assert.doesNotMatch(text, /Hermes/i, 'the page says IRIS, never Hermes');
        assert.doesNotMatch(text, /\btoca[rs]?\b|\btoque|cachete/i, 'clear words: acaricia su cabeza, pícale la mejilla');
    }
    const html = texts[0];
    assert.match(html, /Demo en el navegador, sin IA\. La app completa habla contigo, recuerda y hace tareas\./);
    // The banner's button goes back to the homepage (it said «Descargar», 2026-12-04).
    assert.match(html, /<a class="btn primary banner-home" href="\.\.\/"><span class="banner-long">Ir a la página principal<\/span><span class="banner-short">Página principal<\/span><\/a>/);
    assert.match(html, /Acaricia su cabeza, pícale la mejilla/);
    assert.match(html, /Iris — Cristian Betancourt/);
});

test('web avatar: reproducible copy of iris.vrm with its VRM metadata and credit', () => {
    const report = readJson(join(DEMO, 'assets', 'iris-web.json'));
    const vrm = readFileSync(join(DEMO, 'assets', 'iris-web.vrm'));
    assert.equal(report.output.bytes, vrm.length);
    assert.equal(report.output.sha256, createHash('sha256').update(vrm).digest('hex'));
    assert.ok(vrm.length < 10 * MB, `web avatar is ${vrm.length} bytes`);
    assert.deepEqual(report.vrm_meta.authors, ['Cristian Betancourt']);
    // The original is never touched: its hash is the one the copy was made from.
    const original = join(ROOT, 'face', 'animations', 'iris.vrm');
    if (existsSync(original)) {
        assert.equal(createHash('sha256').update(readFileSync(original)).digest('hex'), report.source.sha256);
    }
    const json = JSON.parse(vrm.subarray(20, 20 + vrm.readUInt32LE(12)).toString('utf8'));
    const meta = json.extensions.VRMC_vrm.meta;
    assert.deepEqual(meta.authors, ['Cristian Betancourt']);
    assert.ok(meta.licenseUrl, 'licence URL kept');
    assert.ok(json.extensionsUsed.includes('EXT_meshopt_compression'));
    assert.ok(json.extensionsUsed.includes('KHR_texture_basisu'));
    assert.ok(json.extensionsUsed.includes('VRMC_springBone'));
    assert.ok(json.extensionsUsed.includes('VRMC_materials_mtoon'));
});

test('voice lines: four short mono MP3s cut from existing takes, nothing synthesized', () => {
    const report = readJson(join(DEMO, 'assets', 'voice', 'voice-lines.json'));
    assert.equal(report.lines.length, 4);
    for (const line of report.lines) {
        const file = readFileSync(join(DEMO, 'assets', 'voice', line.file));
        assert.equal(createHash('sha256').update(file).digest('hex'), line.sha256, line.file);
        assert.ok(line.seconds <= 8 && file.length < 64 * 1024, `${line.file} is short and small`);
        assert.match(line.take, /\.mp3$/);
    }
    assert.deepEqual(report.settings.slice(0, 4), ['-ac', '1', '-ar', '24000']);
});

// ── Server rules: CSP, cache, MIME ──────────────────────────────────────────

test('the demo CSP allows wasm and blob: workers only, no inline code, no eval, no third parties', () => {
    const snippet = read(join(SITE, 'deploy', 'nginx', 'iris-os-demo-security-headers.conf'));
    const csp = snippet.match(/add_header Content-Security-Policy "([^"]+)" always;/)[1];
    const directives = Object.fromEntries(csp.split(';').map((part) => part.trim().split(/\s+/)).map(([key, ...values]) => [key, values]));
    assert.deepEqual(directives['default-src'], ["'none'"]);
    assert.deepEqual(directives['script-src'], ["'self'", "'wasm-unsafe-eval'"]);
    assert.deepEqual(directives['worker-src'], ['blob:']);
    assert.deepEqual(directives['connect-src'], ["'self'", 'blob:']);
    assert.deepEqual(directives['style-src'], ["'self'"]);
    assert.deepEqual(directives['frame-ancestors'], ["'none'"]);
    assert.deepEqual(directives['require-trusted-types-for'], ["'script'"]);
    assert.deepEqual(directives['trusted-types'], ['default']);
    assert.doesNotMatch(csp, /'unsafe-inline'|'unsafe-eval'|https?:|\*/);
    // Same other headers as the rest of the site.
    const site = read(join(SITE, 'deploy', 'nginx', 'iris-os-security-headers.conf'));
    const names = (text) => [...text.matchAll(/^add_header\s+(\S+)/gm)].map((match) => match[1]);
    assert.deepEqual(names(snippet), names(site));

    const template = read(join(SITE, 'deploy', 'nginx', 'iris-os.conf.template'));
    assert.match(template, /location = \/demo \{\s*return 301 \/demo\/;/);
    const assets = template.slice(template.indexOf('location ~ ^/demo/(assets|vendor)/'));
    assert.match(assets, /model\/gltf-binary glb vrm vrma;/);
    assert.match(assets, /application\/wasm wasm;/);
    assert.match(assets, /iris-os-demo-security-headers\.conf;\s*add_header Cache-Control "public, max-age=31536000, immutable" always;/);
    assert.match(template, /location \/demo\/ \{[\s\S]*?iris-os-demo-security-headers\.conf;\s*add_header Cache-Control "no-cache" always;/);
    assert.match(read(join(SITE, 'scripts', 'deploy.mjs')), /'iris-os-demo-security-headers\.conf'/);
});

// ── The site build with the demo ────────────────────────────────────────────

test('site build: /demo/ is built, precompressed and checked; the homepage stays as light as before', { skip: skipBuild, timeout: 600000 }, (t) => {
    const outWith = mkdtempSync(join(tmpdir(), 'iris-site-demo-'));
    const outWithout = mkdtempSync(join(tmpdir(), 'iris-site-nodemo-'));
    t.after(() => {
        rmSync(outWith, { recursive: true, force: true });
        rmSync(outWithout, { recursive: true, force: true });
    });
    const withDemo = build({ siteUrl: 'https://iris.example.test', out: outWith, quiet: true });
    const without = build({ siteUrl: 'https://iris.example.test', out: outWithout, quiet: true, demo: false });
    const site = withDemo.siteOut;

    const page = read(join(site, 'demo', 'index.html'));
    assert.match(page, /<script type="module" crossorigin src="\.\/assets\/index-[\w-]+\.js"><\/script>/);
    assert.doesNotMatch(page, /<script>|<script type="module">|\sstyle="|\son[a-z]+="/);
    assert.ok(withDemo.info.demo.files > 40 && withDemo.info.demo.bytes < 20 * MB, JSON.stringify(withDemo.info.demo));
    const demoFiles = walk(join(site, 'demo')).map((file) => relative(join(site, 'demo'), file).split(sep).join('/'));
    assert.ok(demoFiles.some((file) => /^assets\/iris-web-[\w-]+\.vrm$/.test(file)));
    assert.ok(demoFiles.some((file) => /^assets\/iris-web-[\w-]+\.vrm\.gz$/.test(file)), 'models are precompressed');
    assert.ok(demoFiles.some((file) => /^vendor\/basis-[0-9a-f]{10}\/basis_transcoder\.wasm\.br$/.test(file)));
    assert.ok(!demoFiles.some((file) => /\.(ktx2|mp3|woff2)\.(gz|br)$/.test(file)), 'already compressed files are not');
    assert.ok(demoFiles.includes('licencias.txt'));
    const licences = read(join(site, 'demo', 'licencias.txt'));
    for (const name of ['Cristian Betancourt', 'three.js', 'three-vrm', 'meshoptimizer', 'Basis Universal', 'SIL Open Font License']) {
        assert.ok(licences.includes(name), `licencias.txt names ${name}`);
    }
    // Every bundled file is the demo's own: no fan models, no PMX, no other avatars.
    assert.deepEqual(demoFiles.filter((file) => /\.(vrm|pmx|fbx|bvh)$/i.test(file)).map((file) => file.replace(/-[\w-]{8}(?=\.vrm$)/, '')),
        ['assets/iris-web.vrm']);
    // Nothing in the bundle talks to IRIS' core.
    for (const file of walk(join(site, 'demo')).filter((path) => extname(path) === '.js')) {
        assert.doesNotMatch(read(file), /WebSocket|\/api\/|wss?:\/\//, `${relative(site, file)} has no Core calls`);
    }

    // Homepage: the same files load before and after; the button is a plain link to demo/.
    const index = read(join(site, 'index.html'));
    const plain = read(join(without.siteOut, 'index.html'));
    assert.match(index, /<a class="btn" href="demo\/" data-demo-link>Demo<\/a>/);
    assert.doesNotMatch(plain, /data-demo-link|href="demo\//, 'no demo, no button');
    assert.equal(index.replace(/\n[ \t]*<a class="btn" href="demo\/" data-demo-link>Demo<\/a>/, ''), plain);
    assert.equal(index.match(/demo\//g).length, 1, 'nothing of the demo is preloaded from the homepage');
    assert.match(read(join(site, 'sitemap.xml')), /<loc>https:\/\/iris\.example\.test\/demo\/<\/loc>/);

    const nginx = join(withDemo.outDir, 'nginx');
    assert.ok(existsSync(join(nginx, 'iris-os-demo-security-headers.conf')));
    assert.match(read(join(nginx, 'iris-os.conf')), /include \/etc\/nginx\/snippets\/iris-os-demo-security-headers\.conf;/);
    assert.ok(statSync(join(site, 'index.html')).size - statSync(join(without.siteOut, 'index.html')).size < 100);
});

test('site build: the demo builds the same bytes twice', { skip: skipBuild, timeout: 600000 }, async (t) => {
    const first = mkdtempSync(join(tmpdir(), 'iris-demo-a-'));
    const second = mkdtempSync(join(tmpdir(), 'iris-demo-b-'));
    t.after(() => {
        rmSync(first, { recursive: true, force: true });
        rmSync(second, { recursive: true, force: true });
    });
    const a = await buildDemo({ out: first, quiet: true });
    const b = await buildDemo({ out: second, quiet: true });
    const digest = (out, files) => files.map((file) => `${file.path} ${createHash('sha256').update(readFileSync(join(out, file.path))).digest('hex')}`);
    assert.deepEqual(digest(second, b.files), digest(first, a.files));
});
