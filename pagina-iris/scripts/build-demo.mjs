#!/usr/bin/env node
/*
 * Build de la demo web de IRIS (pagina-iris/demo/ → /demo/ del sitio).
 *
 *   node pagina-iris/scripts/build-demo.mjs --out DIR
 *
 * build.mjs lo ejecuta y copia el resultado en build/site/demo/. Usa el Vite y las dependencias
 * de companion/ (npm ci en companion/), las mismas versiones que la app.
 *
 * Qué hace:
 *   1. Empaqueta pagina-iris/demo/ con los módulos de la habitación y del avatar de face/js,
 *      sin tocarlos: cambia ktx2_support.js por la versión de la demo (transcodificador en su
 *      carpeta, decodificador meshopt), apunta las imágenes de la habitación a las copias web
 *      (demo/assets/room) y deja fuera los lectores PMX, BVH, FBX y GLB.
 *   2. Solo entran las poses de demo/content.json y las frases de demo/assets/voice.
 *   3. Copia el transcodificador Basis en vendor/basis-<hash>/ y escribe licencias.txt.
 * Todo lo que genera lleva un hash en el nombre, salvo index.html y licencias.txt.
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { BASIS_FILES, prepareBasisTranscoder } from '../../scripts/basis_assets.mjs';

const SITE_DIR = fileURLToPath(new URL('..', import.meta.url));
const PROJECT_ROOT = resolve(SITE_DIR, '..');
const DEMO_DIR = join(SITE_DIR, 'demo');
const FACE_JS = join(PROJECT_ROOT, 'face', 'js');
const MODULES = join(PROJECT_ROOT, 'companion', 'node_modules');
const THREE_VERSION = '0.170.0';

export class DemoBuildError extends Error {}

const posix = (path) => path.split(sep).join('/');
const read = (path) => readFileSync(path, 'utf8');
const readJson = (path) => JSON.parse(read(path));

/** What the demo build needs; a missing piece is reported in plain Spanish. */
export function demoPrerequisites(projectRoot = PROJECT_ROOT) {
    const missing = [];
    const modules = join(projectRoot, 'companion', 'node_modules');
    for (const pkg of ['vite', 'three', '@pixiv/three-vrm', '@pixiv/three-vrm-animation']) {
        if (!existsSync(join(modules, pkg, 'package.json'))) missing.push(`companion/node_modules/${pkg} (npm ci en companion/)`);
    }
    const demo = join(projectRoot, 'pagina-iris', 'demo', 'assets');
    for (const [file, tool] of [
        ['iris-web.vrm', 'build_web_avatar.py'], ['iris-web.json', 'build_web_avatar.py'],
        ['room/room-web.json', 'build_room_textures.py'], ['voice/voice-lines.json', 'build_voice_lines.py'],
    ]) {
        if (!existsSync(join(demo, file))) missing.push(`pagina-iris/demo/assets/${file} (pagina-iris/demo/tools/${tool})`);
    }
    return missing;
}

// face/public/assets/room/<file> → the demo's copy (null: the room never loads it).
const ROOM_PICTURES = Object.freeze({
    'cyber-floor-panels-v1.ktx2': 'cyber-floor-panels.ktx2',
    'cyber-circular-rug-muted-v2.png': 'cyber-circular-rug.ktx2',
    'cyber-wall-complete-v1.ktx2': 'cyber-wall-complete.ktx2',
    'cyber-window-city-v2.ktx2': 'cyber-window-city.ktx2',
    'sakura-window-city-v1.ktx2': 'sakura-window-city.ktx2',
    'hacker-window-city-v1.ktx2': 'hacker-window-city.ktx2',
    'classic-window-city-v1.ktx2': 'classic-window-city.ktx2',
    'cyber-lounge-rug-v1.png': null,
    'cyber-wall-panels-d-v1.png': null,
    'cyber-wall-hex-v1.png': null,
});
const ROOM_SOURCES = new Set(['room.js', 'room_window_backdrop.js']);
// Readers the demo leaves out: it opens .vrm avatars and .vrma clips only.
const STUBS = Object.freeze({
    'pmx_avatar.js': 'loadPmxAvatar',
    'bvh_retargeter.js': 'loadAndRetargetBVH',
    'fbx_retargeter.js': 'loadAndRetargetFBX',
    'glb_retargeter.js': 'loadAndRetargetGLB',
});

const exportNames = (code) => [...code.matchAll(/^export\s+(?:const|let|function|class)\s+([A-Za-z_$][\w$]*)/gm)]
    .map((match) => match[1]).sort();

/** The demo's manifest: only its clips and the keys IdleSystem reads for them. */
export function demoManifest(full, names) {
    const keep = new Set(names);
    const clips = {};
    for (const name of names) {
        if (!full.clips?.[name]) throw new DemoBuildError(`La pose «${name}» de demo/content.json no está en face/animations/manifest.json.`);
        clips[name] = full.clips[name];
    }
    const only = (list) => (list || []).filter((name) => keep.has(name));
    const entries = (map, test) => Object.fromEntries(Object.entries(map || {}).filter(([, value]) => test(value)));
    return {
        clips,
        idle_pool: only(full.idle_pool),
        return_idle_pool: only(full.return_idle_pool),
        ambient_poses: only(full.ambient_poses),
        menu_poses: only(full.menu_poses),
        pose_map: entries(full.pose_map, (clip) => keep.has(clip)),
        body_only_clips: only(full.body_only_clips),
        facial_profiles: Object.fromEntries(names.filter((name) => full.facial_profiles?.[name])
            .map((name) => [name, full.facial_profiles[name]])),
    };
}

function irisDemoPlugin() {
    const content = readJson(join(DEMO_DIR, 'content.json'));
    const animations = join(PROJECT_ROOT, 'face', 'animations');
    const roomDir = join(PROJECT_ROOT, 'face', 'public', 'assets', 'room');
    const demoRoom = join(DEMO_DIR, 'assets', 'room');
    const urlImport = (name, file) => `import ${name} from ${JSON.stringify(`${posix(file)}?url`)};`;
    const standIn = join(DEMO_DIR, 'src', 'ktx2_support_demo.js');
    const sameExports = exportNames(read(join(FACE_JS, 'ktx2_support.js'))).join() === exportNames(read(standIn)).join();
    const clean = (id) => id.split('?')[0];

    const virtual = {
        clips() {
            const full = readJson(join(animations, 'manifest.json'));
            const names = [...new Set([...content.start_clips, ...content.poses.map((pose) => pose.name)])];
            const manifest = demoManifest(full, names);
            const lines = names.map((name, i) => urlImport(`clip${i}`, join(animations, manifest.clips[name])));
            const urls = names.map((name, i) => `${JSON.stringify(name)}: clip${i}`).join(', ');
            return `${lines.join('\n')}\nexport const CLIP_URLS = Object.freeze({ ${urls} });\n`
                + `export const DEMO_MANIFEST = ${JSON.stringify(manifest)};\n`;
        },
        voice() {
            const report = readJson(join(DEMO_DIR, 'assets', 'voice', 'voice-lines.json'));
            const lines = report.lines.map((line, i) => urlImport(`line${i}`, join(DEMO_DIR, 'assets', 'voice', line.file)));
            const items = report.lines.map((line, i) => `{ id: ${JSON.stringify(line.id)}, label: ${JSON.stringify(line.label)}, `
                + `emotion: ${JSON.stringify(line.emotion)}, text: ${JSON.stringify(line.text)}, url: line${i} }`);
            return `${lines.join('\n')}\nexport const VOICE_LINES = Object.freeze([${items.join(', ')}]);\n`;
        },
        avatar() {
            const report = readJson(join(DEMO_DIR, 'assets', 'iris-web.json'));
            const meta = report.vrm_meta || {};
            const info = { bytes: report.output.bytes, name: meta.name, authors: meta.authors, licenseUrl: meta.licenseUrl };
            return `${urlImport('url', join(DEMO_DIR, 'assets', 'iris-web.vrm'))}\n`
                + `export const AVATAR = Object.freeze({ url, ...${JSON.stringify(info)} });\n`;
        },
    };

    return {
        name: 'iris-demo',
        enforce: 'pre',
        buildStart() {
            if (!sameExports) {
                this.error('face/js/ktx2_support.js cambió sus exports: actualiza pagina-iris/demo/src/ktx2_support_demo.js.');
            }
        },
        resolveId(source, importer) {
            if (source.startsWith('virtual:iris-demo/')) {
                const name = source.slice('virtual:iris-demo/'.length);
                if (!virtual[name]) return null;
                return `\0iris-demo:${name}`;
            }
            if (!importer || !source.startsWith('.')) return null;
            const from = clean(importer);
            if (!resolve(from).startsWith(FACE_JS + sep) || !/\.js(\?|$)/.test(source)) return null;
            // One instance per face module: the app versions its imports with ?v=N, the demo does not.
            const file = resolve(dirname(from), clean(source));
            if (dirname(file) === FACE_JS) {
                if (basename(file) === 'ktx2_support.js') return posix(standIn);
                if (STUBS[basename(file)]) return `\0iris-demo-stub:${basename(file)}`;
            }
            return posix(file);
        },
        load(id) {
            if (id.startsWith('\0iris-demo:')) return virtual[id.slice('\0iris-demo:'.length)]();
            if (id.startsWith('\0iris-demo-stub:')) {
                const name = STUBS[id.slice('\0iris-demo-stub:'.length)];
                return `export async function ${name}() { throw new Error('La demo web solo abre avatares .vrm y animaciones .vrma.'); }\n`;
            }
            return null;
        },
        transform(code, id) {
            const file = clean(id);
            if (!ROOM_SOURCES.has(basename(file)) || dirname(resolve(file)) !== FACE_JS) return null;
            const imports = [];
            const out = code.replace(/^﻿/, '').replace(/(['"])\/face\/public\/assets\/room\/([A-Za-z0-9._-]+)\1/g, (_, quote, name) => {
                let target;
                if (/\.glb$/.test(name)) target = join(roomDir, name);
                else if (Object.hasOwn(ROOM_PICTURES, name)) target = ROOM_PICTURES[name] && join(demoRoom, ROOM_PICTURES[name]);
                else this.error(`${basename(file)} usa una imagen de la habitación sin copia web: ${name}. Añádela a build_room_textures.py y a ROOM_PICTURES.`);
                if (!target) return "''";
                if (!existsSync(target)) this.error(`Falta ${posix(relative(PROJECT_ROOT, target))}.`);
                const variable = `__irisRoom${imports.length}`;
                imports.push(urlImport(variable, target));
                return variable;
            });
            if (!imports.length) this.error(`${basename(file)} ya no tiene rutas de la habitación: revisa build-demo.mjs.`);
            return { code: `${imports.join('\n')}\n${out}`, map: null };
        },
    };
}

/** The licences of everything the demo serves, in one text file next to its page. */
function licences() {
    const meshopt = read(join(MODULES, 'three', 'examples', 'jsm', 'libs', 'meshopt_decoder.module.js'))
        .split('\n').slice(0, 2).join('\n').replace(/^\/\/ ?/gm, '');
    const parts = [
        ['IRIS — avatar VRM (copia web de iris.vrm)', read(join(PROJECT_ROOT, 'face', 'animations', 'LICENSE-IRIS-VRM.txt'))],
        ['IRIS OS (código)', read(join(PROJECT_ROOT, 'LICENSE'))],
        ['three.js', read(join(MODULES, 'three', 'LICENSE'))],
        ['@pixiv/three-vrm', read(join(MODULES, '@pixiv', 'three-vrm', 'LICENSE'))],
        ['@pixiv/three-vrm-animation', read(join(MODULES, '@pixiv', 'three-vrm-animation', 'LICENSE'))],
        ['meshoptimizer (decodificador meshopt incluido en three.js)', `${meshopt}\nLicencia MIT; texto igual al de three.js arriba, con el copyright indicado.`],
        ['Basis Universal (transcodificador KTX2)', read(join(PROJECT_ROOT, 'companion', 'third-party', 'BasisUniversal-Apache-2.0.txt'))],
        ['Syne (tipografía)', read(join(SITE_DIR, 'fonts', 'LICENSE-Syne.txt'))],
        ['Outfit (tipografía)', read(join(SITE_DIR, 'fonts', 'LICENSE-Outfit.txt'))],
    ];
    const rule = '='.repeat(78);
    return `Licencias de la demo web de IRIS\n\n${parts.map(([title, text]) => `${rule}\n${title}\n${rule}\n\n${text.trim()}\n`).join('\n')}`;
}

function walk(dir) {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const full = join(dir, entry.name);
        return entry.isDirectory() ? walk(full) : [full];
    });
}

/** Builds the demo into `out` (emptied first). Returns the files and their sizes. */
export async function buildDemo({ out, quiet = false } = {}) {
    if (!out) throw new DemoBuildError('Falta --out: la carpeta donde dejar la demo.');
    const missing = demoPrerequisites();
    if (missing.length) throw new DemoBuildError(`Faltan piezas para la demo web:\n  - ${missing.join('\n  - ')}`);
    const three = readJson(join(MODULES, 'three', 'package.json'));
    if (three.version !== THREE_VERSION) throw new DemoBuildError(`La demo espera three ${THREE_VERSION} y hay ${three.version}.`);

    const basisDir = `basis-${createHash('sha256').update(BASIS_FILES.map((file) => file.sha256).join(',')).digest('hex').slice(0, 10)}`;
    const vite = await import(pathToFileURL(join(MODULES, 'vite', 'dist', 'node', 'index.js')).href);
    await vite.build({
        configFile: false,
        root: DEMO_DIR,
        base: './',
        logLevel: quiet ? 'error' : 'warn',
        clearScreen: false,
        publicDir: false,
        plugins: [irisDemoPlugin()],
        define: { __IRIS_DEMO_BASIS__: JSON.stringify(`../vendor/${basisDir}/`) },
        resolve: {
            alias: [
                { find: '@pixiv/three-vrm-animation', replacement: join(MODULES, '@pixiv', 'three-vrm-animation') },
                { find: '@pixiv/three-vrm-springbone', replacement: join(MODULES, '@pixiv', 'three-vrm-springbone') },
                { find: '@pixiv/three-vrm', replacement: join(MODULES, '@pixiv', 'three-vrm') },
                { find: 'three/addons', replacement: join(MODULES, 'three', 'examples', 'jsm') },
                { find: /^three$/, replacement: join(MODULES, 'three', 'build', 'three.module.js') },
            ],
        },
        build: {
            outDir: out,
            emptyOutDir: true,
            assetsDir: 'assets',
            // Never inline an asset as data: (the CSP allows images, fonts and fetches from the
            // site itself, and blob: only for the visitor's own file).
            assetsInlineLimit: 0,
            modulePreload: { polyfill: false },
            target: ['es2022', 'chrome105', 'safari15'],
            sourcemap: false,
            reportCompressedSize: false,
            chunkSizeWarningLimit: 2000,
        },
    });

    await prepareBasisTranscoder({ projectRoot: PROJECT_ROOT, target: join(out, 'vendor', basisDir) });
    writeFileSync(join(out, 'licencias.txt'), licences());
    const files = walk(out).map((file) => ({ path: posix(relative(out, file)), bytes: statSync(file).size }));
    if (!quiet) {
        const total = files.reduce((sum, file) => sum + file.bytes, 0);
        console.log(`Demo web: ${files.length} archivos, ${(total / 1048576).toFixed(2)} MB en ${out}`);
    }
    return { out, files, basisDir };
}

const samePath = (a, b) => (process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b);
if (process.argv[1] && samePath(fileURLToPath(import.meta.url), resolve(process.argv[1]))) {
    const args = process.argv.slice(2);
    const at = args.indexOf('--out');
    const out = at >= 0 ? resolve(args[at + 1] || '') : join(DEMO_DIR, 'dist');
    buildDemo({ out, quiet: args.includes('--quiet') }).catch((error) => {
        console.error(`\nError: ${error.message}`);
        process.exit(1);
    });
}
