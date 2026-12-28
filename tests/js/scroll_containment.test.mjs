// Audit 2026-12-23, N01: turning the wheel over the chat emptied the whole Centro de control. Each message
// carries its author in a hidden label (`.sr-only`, position: absolute). The box that scrolls the messages
// was not positioned, so those labels belonged to the panel instead: a long chat made the panel itself
// taller than the window, and the wheel took everything out of sight. A box that scrolls and holds hidden
// labels must be `position: relative`. N09 and N10: the chat keeps a useful height, the writing box stays in
// view with the largest text, and «Tus aplicaciones» fits under the header.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readdirSync, readFileSync, existsSync } from 'node:fs';
import { extname } from 'node:path';

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require(process.env.IRIS_SITE_PLAYWRIGHT || 'playwright'); } catch {}

const ROOT = new URL('../../', import.meta.url);
const read = (path) => readFileSync(new URL(path, ROOT), 'utf8');
const rule = (css, selector) => {
    const found = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)]
        .filter(match => match[1].split(',').some(one => one.trim() === selector));
    assert.ok(found.length, `${selector} exists`);
    return found.map(match => match[2]).join(';');
};

// Who writes hidden labels, and the box that scrolls them (none: the label is not inside one).
const HIDDEN_LABELS = {
    'face/js/panel.js': ['face/css/command_center.css', '.chat-messages'],
    'face/companion/companion.js': ['face/companion/companion.css', '.chat-log'],
    'face/companion/index.html': null,  // the label of the writing box
};

test('every box that scrolls hidden labels is their containing block', () => {
    const files = [];
    const walk = (folder) => {
        for (const entry of readdirSync(new URL(folder, ROOT), { withFileTypes: true })) {
            if (['node_modules', 'vendor', 'tests', 'animations', 'fonts'].includes(entry.name)) continue;
            if (entry.isDirectory()) walk(`${folder}${entry.name}/`);
            else if (/\.(js|mjs|html)$/.test(entry.name)) files.push(`${folder}${entry.name}`);
        }
    };
    for (const folder of ['face/', 'wizard/ui/', 'apps/']) walk(folder);
    const users = files.filter(path => /["'\s](sr-only|visually-hidden)["'\s]/.test(read(path)));
    assert.deepEqual(users.sort(), Object.keys(HIDDEN_LABELS).sort(),
        'a new file writes hidden labels: give `position: relative` to the box that scrolls them and add it here');
    for (const [css, selector] of Object.values(HIDDEN_LABELS).filter(Boolean)) {
        assert.match(rule(read(css), selector), /position:\s*relative/, `${selector} in ${css}`);
    }
});

test('N10: «Tus aplicaciones» is never taller than the room over the dock', () => {
    const own = rule(read('face/css/os_desktop_home.css'), '.hermes-workbench .os-home-launcher');
    assert.match(own, /max-height:\s*calc\(100% - var\(--launcher-bottom\) - \d+px\)/);
    for (const css of ['face/css/styles.css', 'face/css/iris_os_responsive.css', 'face/css/os_desktop_home.css']) {
        for (const [, body] of read(css).matchAll(/\.os-home-launcher\s*\{([^}]*)\}/g)) {
            for (const [, value] of body.matchAll(/(?<![-\w])bottom:\s*([^;]+)/g)) assert.equal(value, 'var(--launcher-bottom)', css);
        }
    }
});

// ── In a real browser: the real panel, its real styles, no Core ──

const TYPES = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.woff2': 'font/woff2', '.svg': 'image/svg+xml' };

async function withPage(run) {
    const browser = await playwright.chromium.launch({ headless: true, ...(process.env.IRIS_SITE_BROWSER_CHANNEL ? { channel: process.env.IRIS_SITE_BROWSER_CHANNEL } : {}) });
    try {
        const page = await browser.newPage();
        await page.route('**/*', async (route) => {
            const { pathname } = new URL(route.request().url());
            const file = new URL(`.${decodeURIComponent(pathname)}${pathname.endsWith('/') ? 'index.html' : ''}`, ROOT);
            if (!/^\/face\//.test(pathname) || !existsSync(file)) return route.fulfill({ status: 404, contentType: 'application/json', body: '{}' });
            const type = extname(file.pathname);
            // The page without its own scripts: the test starts only what it measures.
            if (type === '.html') return route.fulfill({ contentType: 'text/html', body: readFileSync(file, 'utf8').replace(/<script type="module"[^>]*><\/script>/g, '') });
            return route.fulfill({ contentType: TYPES[type] || 'application/octet-stream', body: readFileSync(file) });
        });
        await run(page);
    } finally { await browser.close(); }
}

const SCALES = { normal: 1, large: 1.2, xlarge: 1.4 };
async function openPanel(page) {
    await page.goto('http://iris.test/face/');
    const version = read('face/js/app.js').match(/\.\/panel\.js\?v=\d+/)[0].slice(2);
    await page.evaluate(async (path) => {
        document.getElementById('loading-screen')?.remove();
        const { SidePanel } = await import(`/face/js/${path}`);
        const panel = new SidePanel({});
        if (!panel.isOpen) panel.toggle();
        for (const id of ['panel-shortcuts', 'panel-chat']) document.getElementById(id).classList.remove('collapsed');
        for (let i = 0; i < 24; i++) panel.addMessage(i % 2 ? 'IRIS' : 'user', `Mensaje ${i + 1}. ${'Una frase de relleno. '.repeat(6)}`);
    }, version);
}
async function measure(page, width, height, size) {
    await page.setViewportSize({ width, height });
    return page.evaluate(async ([size, scale]) => {
        const root = document.documentElement;
        if (size === 'normal') { delete root.dataset.textSize; root.style.removeProperty('--iris-text-scale'); }
        else { root.dataset.textSize = size; root.style.setProperty('--iris-text-scale', String(scale)); }
        await new Promise(resolve => setTimeout(resolve, 350));
        const panel = document.getElementById('side-panel'), chat = document.getElementById('chat-messages');
        panel.scrollTop = 99999;
        await new Promise(resolve => requestAnimationFrame(resolve));
        const box = (node) => node.getBoundingClientRect();
        return { moved: panel.scrollTop, spare: panel.scrollHeight - panel.clientHeight, chat: Math.round(box(chat).height),
            chatScrolls: chat.scrollHeight > chat.clientHeight, input: Math.round(box(document.getElementById('chat-input')).bottom), window: innerHeight };
    }, [size, SCALES[size]]);
}

test('N01 and N09: a long chat scrolls alone, with room to read and the writing box in view', { skip: !playwright }, async () => {
    await withPage(async (page) => {
        await openPanel(page);
        // The factory window (1280×840), a full screen and the smallest one, less the 48 px of the desktop bar.
        const least = { '1280x792': [300, 230, 180], '1920x1032': [440, 440, 400], '800x552': [100, 100, 100] };
        for (const [window, heights] of Object.entries(least)) {
            const [width, height] = window.split('x').map(Number);
            for (const [index, size] of Object.keys(SCALES).entries()) {
                const seen = await measure(page, width, height, size), where = `${window} ${size}: ${JSON.stringify(seen)}`;
                assert.equal(seen.moved, 0, `the panel does not scroll away; ${where}`);
                assert.ok(seen.chatScrolls, `the messages scroll in their own box; ${where}`);
                assert.ok(seen.chat >= heights[index], `room to read; ${where}`);
                assert.ok(seen.input <= seen.window, `the writing box is in view; ${where}`);
            }
        }
    });
});

test('N01 in Companion: its long chat stays in its own box too', { skip: !playwright }, async () => {
    await withPage(async (page) => {
        await page.goto('http://iris.test/face/companion/');
        const seen = await page.evaluate(() => {
            const log = document.querySelector('.chat-log');
            for (let box = log; box; box = box.parentElement) { box.hidden = false; box.classList.remove('hidden', 'collapsed'); }
            for (let i = 0; i < 60; i++) {
                const row = document.createElement('div'); row.className = 'chat-row';
                const author = document.createElement('span'); author.className = 'sr-only'; author.textContent = 'Iris: ';
                row.append(author, 'Una frase de relleno para el chat.'); log.append(row);
            }
            const label = log.querySelector('.sr-only');
            return { owner: label.offsetParent === log || log.contains(label.offsetParent), spare: document.documentElement.scrollHeight - innerHeight };
        });
        assert.ok(seen.owner, 'the labels belong to the chat, not to the page');
    });
});
