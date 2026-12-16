#!/usr/bin/env node
/*
 * Vista previa local que se comporta como el nginx de producción.
 *
 *   node pagina-iris/scripts/preview.mjs             sirve build/site (haz antes el build)
 *   node pagina-iris/scripts/preview.mjs --source    sirve el código fuente sin caché (desarrollo)
 *   node pagina-iris/scripts/preview.mjs --port 4174
 *
 * Aplica las cabeceras de deploy/nginx/iris-os-security-headers.conf (y en /demo/ las de
 * iris-os-demo-security-headers.conf), la misma caché por rutas, los .br/.gz precomprimidos,
 * la redirección de carpeta a carpeta/ y la página 404. Como corre en http, omite HSTS y
 * upgrade-insecure-requests (solo tienen sentido con https).
 *
 * Con --source, /demo/ sirve pagina-iris/demo/dist (node pagina-iris/scripts/build-demo.mjs).
 */
import { existsSync, readFileSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const SITE_DIR = fileURLToPath(new URL('..', import.meta.url));

const MIME = {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.webmanifest': 'application/manifest+json; charset=utf-8',
    '.xml': 'application/xml; charset=utf-8',
    '.txt': 'text/plain; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.webp': 'image/webp',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.ico': 'image/x-icon',
    '.woff2': 'font/woff2',
    '.glb': 'model/gltf-binary',
    '.vrm': 'model/gltf-binary',
    '.vrma': 'model/gltf-binary',
    '.ktx2': 'image/ktx2',
    '.wasm': 'application/wasm',
    '.mp3': 'audio/mpeg',
};

function parseArgs(argv) {
    const args = { port: 4174, source: false };
    for (let i = 0; i < argv.length; i += 1) {
        if (argv[i] === '--port') args.port = Number(argv[++i]);
        else if (argv[i] === '--source') args.source = true;
        else throw new Error(`Opción desconocida: ${argv[i]}`);
    }
    return args;
}

// Lee las líneas add_header "Nombre" "valor" de un snippet de nginx.
function securityHeaders(name) {
    const snippet = readFileSync(join(SITE_DIR, 'deploy', 'nginx', name), 'utf8');
    const headers = {};
    for (const match of snippet.matchAll(/^add_header\s+(\S+)\s+"([^"]*)"\s+always;/gm)) {
        headers[match[1]] = match[2];
    }
    delete headers['Strict-Transport-Security'];
    if (headers['Content-Security-Policy']) {
        headers['Content-Security-Policy'] = headers['Content-Security-Policy']
            .replace(/\s*upgrade-insecure-requests;?/, '');
    }
    return headers;
}

const isDemo = (path) => path === '/demo' || path.startsWith('/demo/');

function cacheControl(path, source) {
    if (source) return 'no-store';
    if (/^\/(assets|css|js|fonts)\//.test(path)) return 'public, max-age=31536000, immutable';
    if (/^\/demo\/(assets|vendor)\//.test(path)) return 'public, max-age=31536000, immutable';
    if (/^\/(favicon\.ico|favicon\.svg|apple-touch-icon\.png|site\.webmanifest|robots\.txt|sitemap\.xml)$/.test(path)) {
        return 'public, max-age=86400';
    }
    return 'no-cache';
}

const args = parseArgs(process.argv.slice(2));
const root = args.source ? SITE_DIR : join(SITE_DIR, 'build', 'site');
if (!existsSync(join(root, 'index.html'))) {
    console.error('No hay build. Ejecuta antes: node pagina-iris/scripts/build.mjs');
    process.exit(1);
}
const siteHeaders = securityHeaders('iris-os-security-headers.conf');
const demoHeaders = securityHeaders('iris-os-demo-security-headers.conf');
// En --source, la demo es el resultado de build-demo.mjs (su código fuente necesita Vite).
const demoRoot = join(SITE_DIR, 'demo', 'dist');

// → { file, directory } o null si la ruta sale de la carpeta servida.
function resolveFile(urlPath) {
    let base = root;
    let path = urlPath;
    if (args.source && isDemo(urlPath)) {
        base = demoRoot;
        path = urlPath.slice('/demo'.length);
    }
    const clean = normalize(decodeURIComponent(path)).replace(/^([/\\])+/, '');
    const file = join(base, clean);
    if (!file.startsWith(base)) return null;
    if (existsSync(file) && statSync(file).isDirectory()) return { file: join(file, 'index.html'), directory: true };
    return { file, directory: false };
}

const server = createServer((request, response) => {
    const url = new URL(request.url, 'http://localhost');
    const headers = isDemo(url.pathname) ? demoHeaders : siteHeaders;
    const send = (status, file, extraHeaders = {}) => {
        const ext = extname(file);
        let body = readFileSync(file);
        const out = {
            ...headers,
            'Content-Type': MIME[ext] || 'application/octet-stream',
            'Cache-Control': cacheControl(url.pathname, args.source),
            ...extraHeaders,
        };
        // Igual que gzip_static/brotli_static: si existe la versión comprimida, se usa.
        const accepts = String(request.headers['accept-encoding'] || '');
        if (!args.source && /\bbr\b/.test(accepts) && existsSync(`${file}.br`)) {
            body = readFileSync(`${file}.br`);
            out['Content-Encoding'] = 'br';
            out.Vary = 'Accept-Encoding';
        } else if (!args.source && /\bgzip\b/.test(accepts) && existsSync(`${file}.gz`)) {
            body = readFileSync(`${file}.gz`);
            out['Content-Encoding'] = 'gzip';
            out.Vary = 'Accept-Encoding';
        }
        response.writeHead(status, out);
        response.end(request.method === 'HEAD' ? undefined : body);
    };

    if (request.method !== 'GET' && request.method !== 'HEAD') {
        response.writeHead(405, { ...headers, Allow: 'GET, HEAD' }).end();
        return;
    }
    const segments = url.pathname.split('/');
    const hidden = segments.some((part) => part.startsWith('.') && part !== '.well-known');
    const target = hidden ? null : resolveFile(url.pathname);
    // Como nginx: una carpeta sin barra final redirige a carpeta/ (las rutas relativas lo necesitan).
    if (target?.directory && !url.pathname.endsWith('/') && existsSync(target.file)) {
        response.writeHead(301, { ...headers, Location: `${url.pathname}/${url.search}`, 'Cache-Control': 'no-cache' }).end();
        return;
    }
    const file = target?.file;
    if (file && existsSync(file) && statSync(file).isFile() && !/\.(gz|br)$/.test(file)) {
        send(200, file);
    } else {
        send(404, join(root, '404.html'), { 'Cache-Control': 'no-cache' });
    }
});

server.listen(args.port, '127.0.0.1', () => {
    const mode = args.source ? 'código fuente, sin caché' : 'build de producción';
    console.log(`Vista previa (${mode}) en http://127.0.0.1:${args.port}/`);
    console.log(`Cabeceras: ${Object.keys(siteHeaders).join(', ')}`);
    if (args.source && !existsSync(join(demoRoot, 'index.html'))) {
        console.log('Demo (/demo/): falta compilarla con node pagina-iris/scripts/build-demo.mjs');
    }
});

process.on('SIGINT', () => server.close(() => process.exit(0)));
process.on('SIGTERM', () => server.close(() => process.exit(0)));
