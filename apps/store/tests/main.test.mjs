// Iris Store (F17). Run with `node --test apps/store/tests/*.test.mjs`. A tiny DOM and a fake Core:
// no real package is installed and nothing leaves the test.
import { test } from 'node:test';
import assert from 'node:assert/strict';

class Node {
    constructor(tag) {
        Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, dataset: {}, textContent: '', className: '', value: '', disabled: false });
        this.classList = { add: (name) => { this.className += ` ${name}`; }, remove: (name) => { this.className = this.className.replace(` ${name}`, ''); } };
    }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    getAttribute(name) { return this.attributes[name] ?? null; }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    async fire(type, event = {}) { for (const fn of this.listeners[type] || []) await fn({ type, target: this, preventDefault() {}, ...event }); }
    click() { if (!this.disabled) return this.fire('click'); }
    focus() { globalThis.document.activeElement = this; }
    all() { return [this, ...this.children.flatMap((child) => child.all())]; }
    find(part) { return this.all().find((node) => node.dataset.part === part); }
    text() { return this.all().map((node) => node.textContent).join(' '); }
    querySelectorAll(selector) { return selector === 'button' ? this.all().filter((node) => node.tag === 'button') : []; }
    querySelector(selector) { const part = /^\[data-part="(.+)"\]$/.exec(selector)?.[1]; return part ? this.find(part) || null : null; }
}
globalThis.document = { activeElement: null, createElement: (tag) => new Node(tag) };

const { createApp, formatSize, folderEntries, toBase64, WARNING, KIND_UI, KIND_PYTHON, WINDOWS_CONFIRM, WINDOWS_CONFIRM_ERASE, MAX_FOLDER_FILES } = await import('../ui/main.js');

const APP = { id: 'demo', name: 'Demo', version: '0.1.0', description: 'App de prueba', icon: 'sparkle', accent: 'magenta',
    widgets: [{ id: 'demo.timer', name: 'Demo' }], size: 2048, files: 6, ignored: ['README.md'], risks: [], current: null };
const INSTALLED = { id: 'demo', version: '0.1.0', installed_at: '2026-10-20T10:00:00+00:00', size: 2048,
    manifest: { id: 'demo', name: 'Demo', icon: 'sparkle', widgets: [{ id: 'demo.timer', name: 'Demo' }] }, entry: '/api/app-packages/files/ins_x/main.js', widgets: {} };

function core(routes = {}) {
    const calls = [];
    let installed = [];
    globalThis.fetch = async (url, init = {}) => {
        const method = init.method || 'GET';
        calls.push({ url, method, init });
        const custom = routes[`${method} ${url}`];
        if (custom) return custom(init);
        const reply = (status, data) => ({ ok: status < 300, status, json: async () => data });
        if (method === 'GET' && url === '/api/app-packages') return reply(200, { apps: installed });
        if (method === 'POST' && url === '/api/app-packages/inspect') return reply(200, { token: 't'.repeat(43), app: APP });
        if (method === 'POST' && url === '/api/app-packages/install') { installed = [INSTALLED]; return reply(200, { installed: INSTALLED }); }
        if (method === 'DELETE' && url === '/api/app-packages/demo') { installed = []; return reply(200, { removed: { id: 'demo', version: '0.1.0' }, desktop_cleaned: true }); }
        return reply(404, { detail: 'No encontrado' });
    };
    return calls;
}

async function mounted(context = {}) {
    const asked = [];
    const app = createApp({ confirm: async (options) => { asked.push(options); return true; }, icon: (name) => `<svg data-icon="${name}"></svg>`, ...context });
    const root = new Node('div');
    app.mount(root);
    await app.refresh({ opening: true });
    return { app, root, asked };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test('SDK 2 review names Python, skill and operations before the Windows dialog is asked for', async () => {
    const extension = { python: 'main.py', skill: 'iris-app-demo', operations: [{ action: 'status', label: 'Consultar estado', effect: 'read' }] };
    const calls = core({ 'POST /api/app-packages/inspect': async () => ({ ok: true, json: async () => ({ token: 't'.repeat(43), app: { ...APP, extension } }) }) });
    const { root, asked } = await mounted();
    await chooseZip(root);
    assert.match(root.find('components').text(), /Python/);
    assert.match(root.find('component-skill').textContent, /para que Iris sepa usar la app/);
    assert.match(root.find('component-actions').textContent, /Consultar estado/);
    await root.find('install').click(); await settle();
    assert.equal(asked.length, 0, 'no dialog of the page: Core asks in Windows (audit H07)');
    assert.equal(calls.filter((call) => call.url.endsWith('/install')).length, 1);
});

test('a Python app says first that it runs with your Windows permissions', async () => {
    const extension = { python: 'main.py', operations: [] };
    core({ 'POST /api/app-packages/inspect': async () => ({ ok: true, json: async () => ({ token: 't'.repeat(43), app: { ...APP, extension } }) }) });
    const { root, asked } = await mounted();
    await chooseZip(root);
    const kind = root.find('kind-python');
    assert.ok(kind, 'the review shows the Python kind');
    assert.equal(kind.getAttribute('role'), 'note');
    assert.equal(root.find('kind-title').textContent, KIND_PYTHON.title);
    assert.match(kind.text(), /permisos de Windows/);
    assert.match(kind.text(), /No hay aislamiento/);
    assert.equal(root.find('kind-ui'), undefined);
    const review = root.find('review').children;
    assert.ok(review.indexOf(kind) < review.indexOf(root.find('review-description')), 'before the description');
    assert.ok(root.find('warning').textContent.includes(WARNING), 'the review carries the warning');
    await root.find('install').click(); await settle();
    assert.equal(asked.length, 0, 'the yes is a click in Windows, which defaults to Cancelar (core/install_confirmation.py)');
});

test('«Solo interfaz» says honestly that it can use everything Iris uses', () => {
    assert.match(KIND_UI.text, /Puede usar todo lo que usa Iris/);
    assert.match(KIND_UI.text, /motor de IA/);
    assert.doesNotMatch(KIND_UI.text, /No instala nada que se ejecute fuera de Iris/);
});

test('while Core waits for the Windows dialog the Store says where to answer, and a «Cancelar» keeps the review', async () => {
    let answer;
    const calls = core({ 'POST /api/app-packages/install': () => new Promise((resolve) => { answer = resolve; }) });
    const { root } = await mounted();
    await chooseZip(root);
    const click = root.find('install').click();
    await settle();
    assert.equal(root.find('status').textContent, WINDOWS_CONFIRM);
    assert.equal(root.find('install').disabled, true, 'one install at a time');
    answer({ ok: false, status: 409, json: async () => ({ error: { code: 'not_confirmed',
        message: 'No se instaló: elegiste Cancelar en la ventana de Windows.' } }) });
    await click; await settle();
    assert.match(root.find('error').textContent, /elegiste Cancelar/);
    assert.ok(root.find('review'), 'the review stays, so «Instalar» can ask again');
    assert.equal(root.find('install').disabled, false);
    assert.equal(root.find('installed-demo'), undefined);
    assert.equal(calls.filter((call) => call.url.endsWith('/install')).length, 1);
});

test('deleting Python app data is opt-in and asks once, in the Windows dialog of Core', async () => {
    const app = { ...INSTALLED, manifest: { ...INSTALLED.manifest, extension: { python: 'main.py' } } };
    const calls = core({ 'GET /api/app-packages': async () => ({ ok: true, json: async () => ({ apps: [app] }) }),
        'DELETE /api/app-packages/demo?keep_data=false': () => new Promise((resolve) => { answer = resolve; }) });
    let answer;
    const { root, asked } = await mounted();
    assert.equal(root.find('remove-data-demo').checked, false);
    root.find('remove-data-demo').checked = true;
    await root.find('remove-data-demo').fire('change');
    let click = root.find('uninstall-demo').click(); await settle();
    assert.equal(asked.length, 0, 'an app could press a dialog of the page (audit 2026-12-20)');
    assert.equal(root.find('status').textContent, WINDOWS_CONFIRM_ERASE);
    // «Cancelar» in Windows: nothing changes and the choice stays marked.
    answer({ ok: false, status: 409, json: async () => ({ error: { code: 'not_confirmed',
        message: 'No se desinstaló: elegiste Cancelar en la ventana de Windows.' } }) });
    await click; await settle();
    assert.match(root.find('error').textContent, /No se desinstaló: elegiste Cancelar/);
    assert.equal(root.find('remove-data-demo').checked, true);
    click = root.find('uninstall-demo').click(); await settle();
    answer({ ok: true, json: async () => ({ desktop_cleaned: true }) });
    await click; await settle();
    assert.deepEqual(calls.filter(call => call.method === 'DELETE').map(call => call.url),
        Array(2).fill('/api/app-packages/demo?keep_data=false'));
});

test('keeping the data asks in the page, says so, and never opens the Windows dialog', async () => {
    const app = { ...INSTALLED, manifest: { ...INSTALLED.manifest, extension: { python: 'main.py' } } };
    const calls = core({ 'GET /api/app-packages': async () => ({ ok: true, json: async () => ({ apps: [app] }) }),
        'DELETE /api/app-packages/demo': async () => ({ ok: true, json: async () => ({ desktop_cleaned: true }) }) });
    const { root, asked } = await mounted();
    await root.find('uninstall-demo').click(); await settle();
    assert.equal(asked.length, 1);
    assert.match(asked[0].message, /Se conservarán sus datos locales/);
    assert.equal(calls.filter(call => call.method === 'DELETE')[0].url, '/api/app-packages/demo');
});

async function chooseZip(root, file = { name: 'demo.zip', size: 10 }) {
    const input = root.find('pick-zip-input');
    input.files = [file];
    await input.fire('change');
    await settle();
}

function folderFile(path, text = 'x') {
    return { webkitRelativePath: path, name: path.split('/').at(-1), size: text.length,
        arrayBuffer: async () => new TextEncoder().encode(text).buffer };
}

function fileEntry(name, text = 'x') {
    return { name, isFile: true, file: (resolve) => resolve(folderFile(name, text)) };
}

function directoryEntry(name, entries, visited = []) {
    return { name, isDirectory: true, createReader() {
        visited.push(name);
        let offset = 0;
        return { readEntries(resolve) {
            const batch = entries.slice(offset, offset + 100);
            offset += batch.length;
            resolve(batch);
        } };
    } };
}

async function dropFolder(root, entry) {
    await root.find('drop').fire('drop', { dataTransfer: { items: [{ kind: 'file', webkitGetAsEntry: () => entry }], files: [] } });
    await settle();
}

test('helpers: sizes in Spanish, folders without hidden or dependency files, base64 of bytes', () => {
    assert.equal(formatSize(900), '900 B');
    assert.equal(formatSize(2048), '2 KB');
    assert.equal(formatSize(3 * 1024 * 1024), '3 MB');
    const files = ['demo/app.json', 'demo/.git/config', 'demo/node_modules/x/y.js', '__MACOSX/demo/._app.json', 'demo/ui/main.js']
        .map((path) => ({ webkitRelativePath: path, name: path.split('/').at(-1) }));
    assert.deepEqual(folderEntries(files).map((entry) => entry.path), ['demo/app.json', 'demo/ui/main.js']);
    assert.equal(toBase64(new Uint8Array([104, 111, 108, 97])), 'aG9sYQ==');
});

test('a .zip is reviewed with the warning, and «Instalar» hands the yes to Core\'s Windows dialog', async () => {
    const calls = core();
    const { root, asked } = await mounted();
    assert.match(root.find('installed-empty').textContent, /Todavía no/);
    await chooseZip(root);
    const inspect = calls.find((call) => call.url.endsWith('/inspect'));
    assert.equal(inspect.init.headers['Content-Type'], 'application/zip');
    assert.equal(root.find('review-title').textContent, 'Demo');
    assert.equal(globalThis.document.activeElement, root.find('review-title'), 'the review takes the focus');
    assert.match(root.find('warning').textContent, /mismo acceso que Iris/);
    assert.equal(root.find('kind-title').textContent, KIND_UI.title, 'an interface-only app says so');
    assert.equal(root.find('kind-python'), undefined);
    assert.match(root.find('risks-none').textContent, /No encontramos/);
    assert.match(root.find('review-widgets').textContent, /un widget: Demo/);
    assert.equal(calls.filter((call) => call.url.endsWith('/install')).length, 0, 'nothing installs by choosing a file');
    await root.find('install').click();
    await settle();
    assert.equal(asked.length, 0, 'no dialog of the page: an app could press it');
    const install = calls.find((call) => call.url.endsWith('/install'));
    assert.deepEqual(JSON.parse(install.init.body), { token: 't'.repeat(43), open: false });
    // This context has no refreshApps (an older shell): the reload button stays as the way in.
    assert.match(root.find('status').textContent, /ya está en Aplicaciones\. Sus widgets .* Recarga el escritorio para aplicar el cambio/);
    assert.ok(root.find('reload'));
    assert.ok(root.find('installed-demo'));
    assert.match(root.find('row-reload').textContent, /Recarga/);
});

test('F17: with a live shell the app is usable at once — no reload button, «Abrir» takes the focus', async () => {
    const calls = core();
    const refreshes = [];
    const installed = new Set();
    const opened = [];
    const { root } = await mounted({ installedApps: { has: (id) => installed.has(id) }, openApp: (id) => opened.push(id),
        refreshApps: async () => { refreshes.push(true); installed.add('demo'); return { ok: true, added: ['demo'], removed: [], updated: [] }; } });
    await chooseZip(root);
    await root.find('install').click();
    await settle();
    assert.equal(refreshes.length, 1);
    assert.match(root.find('status').textContent, /^«Demo» ya está en Aplicaciones\. Sus widgets están en Personalizar → Widgets\.$/);
    assert.equal(root.find('reload'), undefined, 'nothing to reload');
    assert.equal(globalThis.document.activeElement, root.find('open-demo'));
    await root.find('open-demo').click();
    assert.deepEqual(opened, ['demo']);
    assert.equal(calls.filter((call) => call.url === '/api/app-packages').length >= 2, true, 'the list is read again');
});

test('F17: if the desktop cannot take the change, «Reintentar» tries again and reload stays as the last resort', async () => {
    core();
    let attempts = 0;
    const reloads = [];
    const { root } = await mounted({ reload: () => reloads.push(true),
        refreshApps: async () => (++attempts === 1 ? { ok: false, error: 'offline' } : { ok: true, added: ['demo'], removed: [], updated: [] }) });
    await chooseZip(root);
    await root.find('install').click();
    await settle();
    assert.match(root.find('status').textContent, /ya está en Aplicaciones.*Pero el escritorio no se pudo actualizar/);
    assert.equal(globalThis.document.activeElement, root.find('retry-desktop'));
    assert.ok(root.find('reload'), 'the last resort is offered too');
    await root.find('retry-desktop').click();
    await settle();
    assert.equal(attempts, 2);
    assert.equal(root.find('retry-desktop'), undefined);
    assert.match(root.find('status').textContent, /^«Demo» ya está en Aplicaciones/);
    assert.equal(reloads.length, 0);
});

test('F17: updating an app that is open tells Core, whose Windows dialog says it will restart', async () => {
    for (const [inUse, mentioned] of [[true, true], [false, false]]) {
        const calls = core({ 'POST /api/app-packages/inspect': async () => ({ ok: true, status: 200, json: async () => ({ token: 't'.repeat(43), app: { ...APP, current: { version: '0.0.9' } } }) }) });
        const { root } = await mounted({ appInUse: (id) => inUse && id === 'demo',
            refreshApps: async () => ({ ok: true, added: [], removed: [], updated: ['demo'] }) });
        await chooseZip(root);
        await root.find('install').click();
        await settle();
        const install = calls.find((call) => call.url.endsWith('/install'));
        assert.equal(JSON.parse(install.init.body).open, mentioned);
        assert.match(root.find('status').textContent, mentioned ? /se actualizó y se reinició con la nueva versión/ : /^«Demo» se actualizó\.$/);
    }
});

test('a «Cancelar» in Windows, a non-zip file or an error from Core never installs anything', async () => {
    const calls = core({ 'POST /api/app-packages/inspect': async () => ({ ok: false, status: 422,
        json: async () => ({ error: { code: 'reserved_id', message: 'El id «calendar» pertenece a una app incluida con Iris.' } }) }) });
    const { root } = await mounted({ confirm: async () => false });
    await chooseZip(root, { name: 'foto.png', size: 10 });
    assert.match(root.find('error').textContent, /Elige un archivo \.zip/);
    assert.equal(calls.filter((call) => call.url.endsWith('/inspect')).length, 0);
    await chooseZip(root);
    assert.match(root.find('error').textContent, /pertenece a una app incluida/);
    assert.equal(globalThis.document.activeElement, root.find('error'));
    assert.equal(root.find('review'), undefined);
    const later = core({ 'POST /api/app-packages/install': async () => ({ ok: false, status: 409,
        json: async () => ({ error: { code: 'not_confirmed', message: 'No se instaló: elegiste Cancelar en la ventana de Windows.' } }) }) });
    const second = await mounted({ confirm: async () => { throw new Error('the page draws no install dialog'); } });
    await chooseZip(second.root);
    await second.root.find('install').click();
    await settle();
    assert.equal(later.filter((call) => call.url.endsWith('/install')).length, 1);
    assert.match(second.root.find('error').textContent, /elegiste Cancelar/);
    assert.ok(second.root.find('review'), 'declining keeps the review');
    assert.equal(second.root.find('installed-demo'), undefined);
});

test('a review says whether it installs, updates or reinstalls the same version', async () => {
    for (const [current, expected, label] of [[null, /^Versión 0\.1\.0$/, 'Instalar'], [{ version: '0.0.9' }, /reemplaza la 0\.0\.9/, 'Actualizar'],
        [{ version: '0.1.0' }, /ya instalada: se reinstalará/, 'Actualizar']]) {
        core({ 'POST /api/app-packages/inspect': async () => ({ ok: true, status: 200, json: async () => ({ token: 't'.repeat(43), app: { ...APP, current } }) }) });
        const { root } = await mounted();
        await chooseZip(root);
        assert.match(root.find('review-version').textContent, expected);
        assert.equal(root.find('install').textContent, label);
    }
});

test('a folder is sent as its files (base64), without .git or other hidden folders', async () => {
    const calls = core();
    const { root } = await mounted();
    const file = (path, text) => ({ webkitRelativePath: path, name: path.split('/').at(-1), size: text.length,
        arrayBuffer: async () => new TextEncoder().encode(text).buffer });
    const input = root.find('pick-folder-input');
    assert.equal(input.webkitdirectory, true);
    input.files = [file('demo/app.json', '{}'), file('demo/.git/HEAD', 'ref'), file('demo/ui/main.js', 'export function createApp() {}')];
    await input.fire('change');
    await settle();
    const inspect = calls.find((call) => call.url.endsWith('/inspect'));
    assert.equal(inspect.init.headers['Content-Type'], 'application/json');
    const body = JSON.parse(inspect.init.body);
    assert.deepEqual(body.files.map((item) => item.path), ['demo/app.json', 'demo/ui/main.js']);
    assert.equal(atob(body.files[0].data), '{}');
    assert.ok(root.find('review'));
});

for (const ignored of ['.git', '.cache', 'node_modules', '__MACOSX']) {
    test(`dropping a folder skips ${ignored} before reading or counting its files, just like the picker`, async () => {
        const calls = core();
        const { root, app } = await mounted();
        const visited = [];
        const entries = [directoryEntry(ignored, Array.from({ length: MAX_FOLDER_FILES + 1 }, (_, index) => fileEntry(`ignored-${index}`)), visited),
            fileEntry('app.json', '{}'), directoryEntry('ui', [fileEntry('main.js', 'export function createApp() {}')], visited)];
        await dropFolder(root, directoryEntry('demo', entries, visited));
        const dropped = calls.find((call) => call.url.endsWith('/inspect'));
        assert.ok(dropped, root.find('error')?.textContent || 'the dropped folder must reach inspection');
        assert.ok(!visited.includes(ignored), 'an ignored directory must not even be opened');
        const droppedFiles = JSON.parse(dropped.init.body).files;
        assert.deepEqual(droppedFiles.map((item) => item.path), ['demo/app.json', 'demo/ui/main.js']);

        const input = root.find('pick-folder-input');
        input.files = [...Array.from({ length: MAX_FOLDER_FILES + 1 }, (_, index) => folderFile(`demo/${ignored}/ignored-${index}`)),
            folderFile('demo/app.json', '{}'), folderFile('demo/ui/main.js', 'export function createApp() {}')];
        await input.fire('change');
        await settle();
        const inspections = calls.filter((call) => call.url.endsWith('/inspect'));
        assert.equal(inspections.length, 2, 'the picker must submit its own inspection too');
        assert.deepEqual(JSON.parse(inspections.at(-1).init.body).files, droppedFiles);
        app.dispose();
    });
}

test('dropping folders still admits 400 useful files and refuses 401, across reader batches', async () => {
    for (const count of [MAX_FOLDER_FILES, MAX_FOLDER_FILES + 1]) {
        const calls = core();
        const { root, app } = await mounted();
        await dropFolder(root, directoryEntry('demo', Array.from({ length: count }, (_, index) => fileEntry(`file-${index}.js`))));
        const inspected = calls.filter((call) => call.url.endsWith('/inspect'));
        if (count === MAX_FOLDER_FILES) {
            assert.equal(inspected.length, 1);
            assert.equal(JSON.parse(inspected[0].init.body).files.length, MAX_FOLDER_FILES);
        } else {
            assert.equal(inspected.length, 0);
            assert.match(root.find('error').textContent, /más de 400 archivos/);
        }
        app.dispose();
    }
});

test('an older review that answers late never replaces the newer one', async () => {
    let release;
    const calls = core({ 'POST /api/app-packages/inspect': () => new Promise((resolve) => {
        if (!release) release = () => resolve({ ok: true, status: 200, json: async () => ({ token: 'o'.repeat(43), app: { ...APP, name: 'Vieja' } }) });
        else resolve({ ok: true, status: 200, json: async () => ({ token: 'n'.repeat(43), app: { ...APP, name: 'Nueva' } }) });
    }) });
    const { root } = await mounted();
    const first = chooseZip(root);
    await chooseZip(root);
    release(); await first; await settle();
    assert.equal(root.find('review-title').textContent, 'Nueva');
    assert.equal(calls.filter((call) => call.url.endsWith('/inspect')).length, 2);
});

test('uninstalling asks first, then removes the app, its widgets and its shortcut', async () => {
    const calls = core();
    const reloads = [];
    const opened = [];
    const { root, asked } = await mounted({ installedApps: new Map([['demo', { version: '0.1.0' }]]),
        openApp: (id) => opened.push(id), reload: () => reloads.push(true) });
    await chooseZip(root);
    await root.find('install').click();
    await settle();
    await root.find('open-demo').click();
    assert.deepEqual(opened, ['demo'], 'an app this session already loaded opens directly');
    await root.find('uninstall-demo').click();
    await settle();
    assert.match(asked.at(-1).message, /sus widgets y su acceso del inicio/);
    assert.ok(calls.some((call) => call.method === 'DELETE' && call.url === '/api/app-packages/demo'));
    assert.match(root.find('status').textContent, /se desinstaló/);
    assert.match(root.find('installed-empty').textContent, /Todavía no/);
    await root.find('reload').click();
    assert.equal(reloads.length, 1);
});

test('it retires cleanly: a late answer after closing changes nothing', async () => {
    let release;
    core({ 'POST /api/app-packages/inspect': () => new Promise((resolve) => { release = () => resolve({ ok: true, status: 200, json: async () => ({ token: 't'.repeat(43), app: APP }) }); }) });
    const { app, root } = await mounted();
    const pending = chooseZip(root);
    app.dispose();
    release(); await pending; await settle();
    assert.equal(root.children.length, 0);
});

// ── «Plugins del motor de IA» (core/engine_plugins.py, 2026-12-09) ──

const { PLUGIN_WINDOWS_CONFIRM, PLUGIN_WARNING, listText } = await import('../ui/main.js');

const PIN = '0123456789abcdef0123456789abcdef01234567';
function pluginCard(name, extra = {}) {
    return { name, title: `Plugin ${name}`, description: `Adds ${name} tools.`, tier: 'official', tier_label: 'Oficial',
        category: 'tools', category_label: 'Herramientas', version: '1.2.0', sha: PIN, short_sha: PIN.slice(0, 8),
        repo: `https://github.com/example/${name}`, docs_url: '', requires_engine: '>=1.0.0', compatible: true,
        provides: { tools: [`${name}_search`], hooks: [], middleware: [], env: [], mcp: false }, known_issues: [],
        available: true, reason_code: '', reason: '', installed: false, allowed: false, installed_version: '',
        update_pin: false, outside: false, env_missing: [], ...extra };
}

function pluginCore({ plugins, git = true, install, jobStates = ['done'], job = null } = {}) {
    const calls = core();
    let cards = plugins || [pluginCard('demo', { provides: { tools: ['demo_search'], hooks: ['pre_tool_call'], middleware: [],
        env: ['DEMO_REGION'], mcp: true } }),
    pluginCard('chat', { category_label: 'Mensajería', available: false, reason_code: 'platform',
        reason: 'Es un canal de mensajería que se configura en la terminal del motor de IA: no disponible desde IRIS todavía.' })];
    const states = [...jobStates];
    const base = globalThis.fetch;
    const reply = (status, data) => ({ ok: status < 300, status, json: async () => data });
    globalThis.fetch = async (url, init = {}) => {
        const method = init.method || 'GET';
        if (!url.startsWith('/api/engine-plugins')) return base(url, init);
        calls.push({ url, method, init });
        if (method === 'GET' && url === '/api/engine-plugins') return reply(200, { engine_version: '1.0.0', source: 'index', git, plugins: cards, job });
        if (method === 'POST' && url === '/api/engine-plugins/install') {
            if (install) return install(init);
            return reply(200, { job: { id: 'job-0001', state: 'running', phase_text: 'Preparando…' } });
        }
        if (url.startsWith('/api/engine-plugins/jobs/')) {
            const state = states.shift() || 'done';
            if (state === 'done') cards = cards.map((card) => (card.name === 'demo' ? { ...card, installed: true } : card));
            return reply(200, { job: { id: 'job-0001', state, phase_text: 'Descargando…', ...(job || {}), state,
                message: state === 'done' ? 'Instalado y desactivado. Actívalo en Permisos › Plugins del motor de IA cuando quieras usarlo.' : '' } });
        }
        if (method === 'POST' && url === '/api/engine-plugins/demo/env') return reply(200, { saved: ['DEMO_REGION'], env_missing: [] });
        if (method === 'DELETE' && url === '/api/engine-plugins/demo') return reply(200, { job: { id: 'job-0001', state: 'running' } });
        return reply(404, { error: { code: 'not_found', message: 'No encontrado' } });
    };
    return calls;
}

async function pluginsTab(context = {}) {
    const opened = await mounted({ pluginPollMs: 0, ...context });
    await opened.root.find('tab-plugins').click();
    await settle();
    return opened;
}

const until = async (check) => { for (let i = 0; i < 50 && !check(); i++) await settle(); };

test('plugins: the tab lists reviewed plugins with what they bring, and says why others are not offered', async () => {
    pluginCore();
    const { root } = await pluginsTab();
    assert.equal(root.find('tab-plugins').getAttribute('aria-selected'), 'true');
    assert.equal(root.find('plugins-warning').textContent, PLUGIN_WARNING);
    assert.match(PLUGIN_WARNING, /no sus ganchos \(hooks\) ni su middleware/);
    const demo = root.find('plugin-demo');
    assert.match(demo.find('plugin-meta').textContent, /Oficial · Herramientas · v1\.2\.0 · pin 01234567/);
    assert.match(demo.find('plugin-tools').textContent, /Herramientas: demo_search/);
    assert.match(demo.find('plugin-hooks').textContent, /pre_tool_call/);
    assert.ok(demo.find('plugin-mcp'));
    assert.match(demo.find('plugin-env').textContent, /DEMO_REGION/);
    assert.match(demo.find('plugin-hooks-note').textContent, /Permisos no puede limitarlos/);
    assert.match(demo.find('plugin-compatible').textContent, /Compatible con el motor de IA 1\.0\.0/);
    assert.ok(demo.find('install-plugin-demo'));
    const other = root.find('plugins-other');
    assert.match(other.find('plugins-other-summary').textContent, /No disponibles desde IRIS todavía \(1\)/);
    assert.match(other.find('plugin-reason-chat').textContent, /no disponible desde IRIS todavía/);
    assert.equal(other.find('install-plugin-chat'), undefined);
    assert.doesNotMatch(root.text(), /Hermes/);
});

test('plugins: a card explains itself in Spanish and keeps the catalog text folded; without a summary it shows that text', async () => {
    pluginCore({ plugins: [pluginCard('demo', { summary: 'Busca cosas en internet.' }), pluginCard('plain', { summary: '' })] });
    const { root } = await pluginsTab();
    const demo = root.find('plugin-demo');
    assert.equal(demo.find('plugin-description').textContent, 'Busca cosas en internet.');
    assert.equal(demo.find('plugin-original-summary').textContent, 'Descripción original, en inglés');
    assert.equal(demo.find('plugin-original-text').textContent, 'Adds demo tools.');
    const plain = root.find('plugin-plain');
    assert.equal(plain.find('plugin-description').textContent, 'Adds plain tools.');
    assert.equal(plain.find('plugin-original'), undefined);
});

test('plugins: «Instalar» sends the reviewed pin, says where to answer, and follows Core\'s job', async () => {
    let answer;
    const calls = pluginCore({ install: () => new Promise((resolve) => { answer = resolve; }), jobStates: ['running', 'done'] });
    const { root, asked } = await pluginsTab();
    root.find('install-plugin-demo').click();
    await settle();
    assert.equal(root.find('plugins-status').textContent, PLUGIN_WINDOWS_CONFIRM);
    assert.equal(root.find('install-plugin-demo').disabled, true, 'one operation at a time');
    assert.equal(root.find('tab-apps').disabled, false);
    const install = calls.find((call) => call.url === '/api/engine-plugins/install');
    assert.deepEqual(JSON.parse(install.init.body), { name: 'demo', sha: PIN });
    assert.equal(asked.length, 0, 'the yes is a click in Windows, not in the page (audit H07)');
    answer({ ok: true, status: 200, json: async () => ({ job: { id: 'job-0001', state: 'running', phase_text: 'Preparando…' } }) });
    await until(() => /Instalado y desactivado/.test(root.find('plugins-status')?.textContent || ''));
    assert.match(root.find('plugins-status').textContent, /Permisos › Plugins del motor de IA/);
    assert.match(root.find('plugin-state-demo').textContent, /desactivado: actívalo en Permisos/);
    assert.ok(root.find('remove-plugin-demo'));
});

test('plugins: «Cancelar» in Windows installs nothing and the card can ask again', async () => {
    const calls = pluginCore({ install: async () => ({ ok: false, status: 409, json: async () => ({ error: { code: 'not_confirmed',
        message: 'No se hizo nada: elegiste Cancelar en la ventana de Windows.' } }) }) });
    const { root } = await pluginsTab();
    await root.find('install-plugin-demo').click();
    await settle();
    assert.match(root.find('plugins-error').textContent, /elegiste Cancelar/);
    assert.equal(root.find('install-plugin-demo').disabled, false);
    assert.equal(calls.filter((call) => call.url.includes('/jobs/')).length, 0);
});

test('plugins: keys go to Core once and are never shown back', async () => {
    const card = pluginCard('demo', { installed: true, provides: { tools: [], hooks: [], middleware: [], env: ['DEMO_REGION'], mcp: false },
        env_missing: ['DEMO_REGION'] });
    const calls = pluginCore({ plugins: [card] });
    const { root } = await pluginsTab();
    const input = root.find('env-demo-DEMO_REGION');
    assert.equal(input.type, 'password');
    assert.equal(input.value, '');
    assert.match(root.find('env-name').textContent, /DEMO_REGION · falta/);
    input.value = 'eu-west';
    await input.fire('input');
    await root.find('save-env-demo').click();
    await settle();
    const save = calls.find((call) => call.url === '/api/engine-plugins/demo/env');
    assert.deepEqual(JSON.parse(save.init.body), { values: { DEMO_REGION: 'eu-west' } });
    assert.equal(root.find('env-demo-DEMO_REGION').value, '', 'the typed value is gone after «Guardar»');
    assert.match(root.find('plugins-status').textContent, /Guardado/);
});

test('plugins: an empty key form sends nothing; «Quitar» asks first', async () => {
    const card = pluginCard('demo', { installed: true, provides: { tools: [], hooks: [], middleware: [], env: ['DEMO_REGION'], mcp: false } });
    const calls = pluginCore({ plugins: [card] });
    const { root, asked } = await pluginsTab();
    await root.find('save-env-demo').click();
    assert.match(root.find('plugins-error').textContent, /Escribe al menos un valor/);
    assert.equal(calls.filter((call) => call.url.endsWith('/env')).length, 0);
    await root.find('remove-plugin-demo').click();
    await settle();
    assert.match(asked[0].title, /Quitar «Plugin demo»/);
    assert.equal(calls.filter((call) => call.method === 'DELETE')[0].url, '/api/engine-plugins/demo');
});

test('plugins: without Git the install button is ready and nothing asks for Git', async () => {
    pluginCore({ git: false });
    const { root } = await pluginsTab();
    assert.equal(root.find('install-plugin-demo').disabled, false);
    assert.equal(root.find('plugins-git'), undefined);
    assert.doesNotMatch(root.text(), /\bGit\b|git-scm/);
});

test('plugins: the card shows the download and a bar while Core works on it', async () => {
    const running = { id: 'job-0001', op: 'install', name: 'demo', state: 'running',
        phase_text: 'Descargando el código desde GitHub… 1,0 MB de 4,0 MB', progress: { done: 1048576, total: 4194304 } };
    pluginCore({ job: running, jobStates: ['running'] });
    const { app, root } = await pluginsTab({ pluginPollMs: 60_000 });
    const box = root.find('plugin-demo').find('plugin-progress-demo');
    assert.ok(box, 'the progress sits in the plugin\'s own card');
    assert.equal(box.find('plugin-progress-text-demo').textContent, running.phase_text);
    const bar = box.find('plugin-progress-bar-demo');
    assert.equal(bar.tag, 'progress');
    assert.equal(bar.max, 4194304);
    assert.equal(bar.value, 1048576);
    assert.equal(root.find('install-plugin-demo').disabled, true, 'one job at a time');
    assert.equal(root.find('plugin-chat').find('plugin-progress-chat'), undefined);
    app.dispose();
});

test('plugins: the bar reads like «Actualizaciones del sistema»: step, percent, sizes', async () => {
    const running = { id: 'job-0001', op: 'install', name: 'demo', state: 'running', phase: 'fetching',
        phase_text: 'Descargando el código desde GitHub… 1,0 MB de 4,0 MB', phase_title: 'Descargando el código desde GitHub…',
        detail: '1,0 MB de 4,0 MB', progress: { done: 1048576, total: 4194304 } };
    pluginCore({ job: running, jobStates: ['running'] });
    const { app, root } = await pluginsTab({ pluginPollMs: 60_000 });
    const box = root.find('plugin-progress-demo');
    assert.equal(box.find('plugin-progress-text-demo').textContent, 'Descargando el código desde GitHub…');
    assert.equal(box.find('plugin-progress-percent-demo').textContent, '25 %');
    assert.equal(box.find('plugin-progress-detail-demo').textContent, '1,0 MB de 4,0 MB');
    app.dispose();
});

test('plugins: without a size the megabytes still grow under a moving bar', async () => {
    const running = { id: 'job-0001', op: 'install', name: 'demo', state: 'running', phase: 'fetching',
        phase_text: 'Descargando el código desde GitHub… 3,3 MB', phase_title: 'Descargando el código desde GitHub…',
        detail: '3,3 MB descargados', progress: { done: 3460300, total: 0 } };
    pluginCore({ job: running, jobStates: ['running'] });
    const { app, root } = await pluginsTab({ pluginPollMs: 60_000 });
    const box = root.find('plugin-progress-demo');
    assert.equal(box.find('plugin-progress-bar-demo').value, '', 'indeterminate: striped, moving');
    assert.equal(box.find('plugin-progress-percent-demo'), undefined, 'no percent without a size');
    assert.equal(box.find('plugin-progress-detail-demo').textContent, '3,3 MB descargados');
    app.dispose();
});

test('plugins: before the size is known the bar has no value', async () => {
    const running = { id: 'job-0001', op: 'install', name: 'demo', state: 'running',
        phase_text: 'Comprobando que es la versión revisada y sacando solo la carpeta del plugin…', progress: null };
    pluginCore({ job: running, jobStates: ['running'] });
    const { app, root } = await pluginsTab({ pluginPollMs: 60_000 });
    const bar = root.find('plugin-progress-bar-demo');
    assert.equal(bar.value, '', 'indeterminate');
    assert.match(root.find('plugin-progress-text-demo').textContent, /solo la carpeta del plugin/);
    app.dispose();
});

test('plugins: long lists are cut at eight names', () => {
    const names = Array.from({ length: 10 }, (_, i) => `t${i}`);
    assert.equal(listText('Herramientas', names), 'Herramientas: t0, t1, t2, t3, t4, t5, t6, t7… (10)');
    assert.equal(listText('Herramientas', ['a']), 'Herramientas: a');
});

test('what Core has to say about an install (a guide it replaced) is shown with the result', async () => {
    const warning = 'La guía de esta app había cambiado; IRIS puso la nueva y guardó la que había en la carpeta «x».';
    core({ 'POST /api/app-packages/install': async () => ({ ok: true, json: async () => ({ installed: INSTALLED, warnings: [warning] }) }) });
    const { root } = await mounted({ refreshApps: async () => ({ ok: true, added: [], removed: [], updated: ['demo'] }) });
    await chooseZip(root);
    await root.find('install').click(); await settle();
    assert.match(root.text(), /ya está en Aplicaciones\./);
    assert.ok(root.text().includes(warning));
});

const CHESS = { id: 'iris-chess', name: 'Iris Chess', version: '0.4.1', description: 'Ajedrez 3D', icon: 'sparkle', accent: 'cyan' };

test('a game of IRIS the person removed comes back with one button and the Windows dialog', async () => {
    let state = 'removed';
    const reply = (status, data) => ({ ok: status < 300, status, json: async () => data });
    const installed = { ...INSTALLED, id: CHESS.id, version: CHESS.version, included: true, manifest: { ...CHESS, widgets: [] } };
    const answers = [reply(409, { error: { message: 'No se instaló.' } }), reply(200, { installed })];
    const calls = core({
        'GET /api/app-packages': () => reply(200, { apps: state === 'installed' ? [installed] : [], included: { working: false, games: [{ ...CHESS, state }] } }),
        'POST /api/app-packages/inspect/iris-chess': () => reply(200, { token: 'g'.repeat(43), app: { ...APP, ...CHESS, widgets: [] } }),
        'POST /api/app-packages/install': () => { const answer = answers.shift(); if (answer.ok) state = 'installed'; return answer; },
    });
    const { root } = await mounted({ refreshApps: async () => ({ ok: true }) });
    assert.equal(root.find('recover-iris-chess').textContent, 'Recuperar');
    await root.find('recover-iris-chess').click(); await settle();
    assert.equal(root.find('error').textContent, 'No se instaló.');
    assert.equal(root.find('review'), undefined, 'no review to read: it came with IRIS');
    await root.find('recover-iris-chess').click(); await settle(); await settle();
    assert.equal(JSON.parse(calls.filter((call) => call.url.endsWith('/install')).at(-1).init.body).token, 'g'.repeat(43));
    assert.match(root.find('status').textContent, /«Iris Chess» ya está en Aplicaciones/);
    assert.equal(root.find('games'), undefined, 'nothing left to recover');
    assert.match(root.find('row-meta').textContent, /^Viene con IRIS · versión 0\.4\.1/);
});

test('games being prepared, or that could not be installed, say so', async () => {
    const included = (state) => core({ 'GET /api/app-packages': () => ({ ok: true, json: async () => ({ apps: [], included: { games: [{ ...CHESS, state }] } }) }) });
    included('coming');
    let { root } = await mounted();
    assert.match(root.find('games-note').textContent, /preparando/);
    assert.equal(root.find('recover-iris-chess'), undefined);
    included('missing');
    ({ root } = await mounted());
    assert.equal(root.find('recover-iris-chess').textContent, 'Instalar');
    included('installed');
    ({ root } = await mounted());
    assert.equal(root.find('games'), undefined);
});
