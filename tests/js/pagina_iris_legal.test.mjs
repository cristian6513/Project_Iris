/*
 * /privacidad/ and /terminos/: published, linked, with the public contact from one place.
 *
 * node --test tests/js/pagina_iris_legal.test.mjs
 */
import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { build, BuildError } from '../../pagina-iris/scripts/build.mjs';

const siteRoot = fileURLToPath(new URL('../../pagina-iris/', import.meta.url));
const source = (path) => readFileSync(join(siteRoot, path), 'utf8').replace(/\r\n/g, '\n');
const config = JSON.parse(source('site.config.json'));
const PAGES = ['privacidad', 'terminos'];
const EMAIL = 'contacto@iris.example.test';

const decode = (text) => text.replace(/&#(\d+);/g, (_, code) => String.fromCodePoint(Number(code)));
const ids = (html) => new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((match) => match[1]));

function walk(dir, skip = () => false) {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        if (skip(entry.name)) return [];
        const full = join(dir, entry.name);
        return entry.isDirectory() ? walk(full, skip) : [full];
    });
}

let out;
let result;
const built = (path) => readFileSync(join(result.siteOut, path), 'utf8');

before(() => {
    out = mkdtempSync(join(tmpdir(), 'iris-site-legal-'));
    result = build({ siteUrl: 'https://iris.example.test', out, quiet: true, demo: false, contact: { email: EMAIL } });
});
after(() => rmSync(out, { recursive: true, force: true }));

test('both pages are published with their own canonical, hashed resources and no script', () => {
    for (const page of PAGES) {
        const html = built(`${page}/index.html`);
        assert.ok(html.includes(`<link rel="canonical" href="https://iris.example.test/${page}/">`));
        assert.ok(html.includes(`<meta property="og:url" content="https://iris.example.test/${page}/">`));
        assert.match(html, /<meta property="og:image" content="https:\/\/iris\.example\.test\/assets\/og-image\.[0-9a-f]{10}\.jpg">/);
        assert.match(html, /<link rel="stylesheet" href="\.\.\/css\/iris-site\.[0-9a-f]{10}\.css">/);
        assert.doesNotMatch(html, /<script|\sstyle="|\son[a-z]+="/);
        assert.match(html, /<html lang="es"/);
        assert.equal(html.match(/<h1\b/g).length, 1);
    }
});

test('they are in the sitemap, on the home page, in the 404 and in each other', () => {
    const sitemap = built('sitemap.xml');
    for (const page of PAGES) {
        assert.ok(sitemap.includes(`<loc>https://iris.example.test/${page}/</loc>`));
        for (const from of ['index.html', '404.html']) {
            assert.ok(built(from).includes(`href="${page}/"`), `${from} links ${page}`);
        }
        for (const from of PAGES) {
            const href = from === page ? './' : `../${page}/`;
            assert.ok(built(`${from}/index.html`).includes(`href="${href}"`), `${from} links ${page}`);
        }
    }
    const index = built('index.html');
    for (const block of [/<nav class="legal-links" aria-label="Páginas legales">[\s\S]*?<\/nav>/, /<footer class="home-foot">[\s\S]*?<\/footer>/, /<footer class="site-foot">[\s\S]*?<\/footer>/]) {
        const html = index.match(block)?.[0] || '';
        for (const href of ['privacidad/', 'terminos/', 'privacidad/#contacto']) assert.ok(html.includes(`href="${href}"`), `${block} → ${href}`);
    }
});

test('every anchor between the pages exists', () => {
    const anchors = {
        '': ids(built('index.html')),
        privacidad: ids(built('privacidad/index.html')),
        terminos: ids(built('terminos/index.html')),
    };
    let checked = 0;
    for (const from of ['', ...PAGES]) {
        const html = built(from ? `${from}/index.html` : 'index.html');
        for (const [, href] of html.matchAll(/<a\b[^>]*\shref="([^"&]*#[^"&]+)"/g)) {
            const url = new URL(href, `https://iris.example.test/${from ? `${from}/` : ''}`);
            if (url.origin !== 'https://iris.example.test') continue;
            const page = url.pathname.replace(/^\/|\/$/g, '');
            assert.ok(anchors[page]?.has(decodeURIComponent(url.hash.slice(1))), `${from || 'index'}: ${href}`);
            checked += 1;
        }
    }
    assert.ok(checked > 20, `only ${checked} anchors checked`);
});

test('the contact is a real mailto link that never appears as plain text', () => {
    for (const page of PAGES) {
        const links = [...built(`${page}/index.html`).matchAll(/<a class="contact-link" href="([^"]+)">([^<]+)<\/a>/g)];
        assert.equal(links.length, 1, page);
        assert.equal(decode(links[0][1]), `mailto:${EMAIL}`);
        assert.equal(decode(links[0][2]), EMAIL, 'a screen reader and a copy get the whole address');
        assert.match(built(`${page}/index.html`), /No envíes contraseñas, claves ni conversaciones privadas/);
    }
    for (const file of walk(result.siteOut)) {
        if (!['.html', '.js', '.css', '.txt', '.xml', '.webmanifest'].includes(extname(file))) continue;
        const text = readFileSync(file, 'utf8');
        assert.ok(!text.includes(EMAIL) && !/mailto:/i.test(text), `${relative(result.siteOut, file)} shows the address in plain text`);
    }
    assert.match(built('.well-known/security.txt'), /^Contact: https:\/\/iris\.example\.test\/privacidad\/#contacto$/m);
});

test('the build fails without a usable contact and leaves the previous build alone', () => {
    const attempt = (contact) => () => build({ siteUrl: 'https://iris.example.test', out, quiet: true, demo: false, contact });
    for (const contact of [{}, { email: '' }, { email: '   ' }, { email: null }]) {
        assert.throws(attempt(contact), (error) => error instanceof BuildError && /Falta el correo de contacto/.test(error.message));
    }
    for (const email of ['iris', 'iris@', '@iris.test', 'a b@iris.test', 'mailto:a@iris.test', 'a@iris', 'a@iris.test?subject=x', '"><script>@iris.test', 'a@iris.test, b@iris.test']) {
        assert.throws(attempt({ email }), (error) => error instanceof BuildError && /no es una dirección/.test(error.message), email);
    }
    assert.throws(attempt({ email: EMAIL, phone: '1' }), /Claves desconocidas/);
    assert.ok(built('privacidad/index.html').includes('contact-link'), 'the refused builds did not touch the output');
});

test('the address lives only in site.config.json', () => {
    const { email } = config.contact;
    assert.match(email, /^[^\s@]+@[^\s@]+\.[a-z]+$/i);
    assert.ok(!('securityContact' in config), 'one contact, not two');
    const text = new Set(['.html', '.js', '.mjs', '.css', '.md', '.json', '.txt', '.svg', '.xml', '.conf', '.template', '.webmanifest']);
    // Outputs and the owner's private local files (*.local.*) are not part of the site: never read them.
    const skip = (name) => ['build', 'dist', 'node_modules', '.git'].includes(name) || name.includes('.local.');
    const holders = walk(siteRoot, skip)
        .filter((file) => text.has(extname(file)) && readFileSync(file, 'utf8').toLowerCase().includes(email.toLowerCase()))
        .map((file) => relative(siteRoot, file));
    assert.deepEqual(holders, ['site.config.json']);
});

test('drafts are announced until the owner approves them, and noindex reaches both pages', (t) => {
    const marked = PAGES.filter((page) => /\sdata-draft\b/.test(source(`${page}/index.html`)));
    const warning = result.warnings.find((text) => text.includes('borrador')) || '';
    for (const page of PAGES) assert.equal(warning.includes(`/${page}/`), marked.includes(page), page);

    const folder = mkdtempSync(join(tmpdir(), 'iris-site-legal-'));
    t.after(() => rmSync(folder, { recursive: true, force: true }));
    assert.doesNotMatch(built('privacidad/index.html'), /noindex/);
    assert.doesNotMatch(built('terminos/index.html'), /data-demo-licenses|licencias\.txt/, 'without the demo there is no link to its notices');
});

test('MIT is announced for the code only, and the avatar keeps its own licence', () => {
    const index = source('index.html');
    assert.doesNotMatch(index, /<li><b>MIT<\/b><\/li>/);
    assert.match(index, /<li><b>Código<\/b> MIT<\/li>\s*<li><b>Avatar<\/b> con licencia propia<\/li>/);
    assert.match(built('index.html'), /"license": "https:\/\/iris\.example\.test\/terminos\/#licencias"/);
    const terms = source('terminos/index.html');
    assert.match(terms, /El avatar de IRIS<\/th><td><strong>No es MIT\.<\/strong>/);
    // Its face still derives from a third-party head (audit 2026-12-20): no page may call it original.
    for (const html of [index, terms, source('privacidad/index.html')]) {
        assert.doesNotMatch(html, /(?:avatar|modelo|habitación|personaje)[^.<]{0,60}\b(?:original|creado desde cero|hecho desde cero|diseño propio)\b/i);
    }
});

test('the requirements are marked as estimates and warn about space and the unsigned installer', () => {
    const install = source('index.html').match(/<article class="app" id="instalar"[\s\S]*?<\/article>/)[0];
    for (const text of ['8 GB', '12 GB', 'DirectX 11', 'Son estimaciones.', '378,9 MB', '1,26 GB', '2,3 GB', 'no está firmado']) {
        assert.ok(install.includes(text), text);
    }
    assert.match(install, /<button class="btn" type="button" disabled aria-disabled="true">Desde el 1 de enero<\/button>/);
});
