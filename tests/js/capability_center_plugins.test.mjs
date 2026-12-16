// Permisos › «Plugins del motor de IA» (core/engine_plugins.py, 2026-12-09). A fake Core, no DOM:
// the panel is read from the HTML it renders, and clicks reach it the way the page delivers them.
import test from 'node:test';
import assert from 'node:assert/strict';

const { CapabilityCenterApp, PLUGIN_NOTE, PLUGIN_ENABLE_WAIT } = await import('../../face/js/capability_center.js');

function card(name, extra = {}) {
    return { name, title: `Plugin ${name}`, installed: true, allowed: false, outside: false, env_missing: [],
        provides: { tools: ['a', 'b'], hooks: ['pre_tool_call'], middleware: [], env: [], mcp: false }, ...extra };
}

function fakeCore({ plugins, enable } = {}) {
    const calls = [];
    globalThis.fetch = async (url, init = {}) => {
        const method = init.method || 'GET';
        calls.push({ url, method });
        const reply = (status, data) => ({ ok: status < 300, status, json: async () => data });
        if (url.startsWith('/api/capability-center')) return reply(200, {});
        if (url === '/api/engine-plugins') return reply(200, { plugins: plugins || [], job: null });
        if (url === '/api/engine-plugins/demo/enable') return enable ? enable() : reply(200, { job: null, message: 'Ya está activado.' });
        if (url === '/api/engine-plugins/demo/disable') return reply(200, { job: null, message: 'Sin cambios.' });
        return reply(404, {});
    };
    return calls;
}

function fakeRoot() {
    const listeners = {};
    return {
        innerHTML: '', parentElement: null, scrollTop: 0, scrollLeft: 0,
        addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
        querySelectorAll() { return []; },
        contains() { return false; },
        async click(dataset) {
            const target = { closest: (selector) => (selector === '[data-engine-plugin]' ? { dataset, disabled: false } : null) };
            for (const fn of listeners.click || []) await fn({ target });
        },
    };
}

async function opened(plugins, options = {}) {
    const calls = fakeCore({ plugins, ...options });
    const root = fakeRoot();
    const app = new CapabilityCenterApp({ root });
    await app.load(true);
    return { app, root, calls };
}

test('Permisos lists the installed plugins with the full-access note and what it cannot limit', async () => {
    const { root } = await opened([card('demo'), card('libre', { allowed: true }), card('fuera', { outside: true }),
        card('nuevo', { installed: false })]);
    assert.match(root.innerHTML, /Plugins del motor de IA/);
    assert.ok(root.innerHTML.includes(PLUGIN_NOTE));
    assert.match(PLUGIN_NOTE, /ganchos \(hooks\) y su middleware no se pueden limitar/);
    assert.match(root.innerHTML, /<strong>1\/3<\/strong>/, 'only installed plugins, one allowed');
    assert.match(root.innerHTML, /Plugin demo<\/strong><small>Bloqueado · 2 herramientas · 1 gancho o middleware que Permisos no limita/);
    assert.match(root.innerHTML, /Plugin fuera<\/strong><small>Activo fuera de IRIS/);
    assert.match(root.innerHTML, /Plugin libre<\/strong><small>Permitido · 2 herramientas/);
    assert.doesNotMatch(root.innerHTML, /Plugin nuevo/);
    assert.match(root.innerHTML, /data-engine-plugin="demo" data-plugin-action="enable"/);
    assert.doesNotMatch(root.innerHTML, /Hermes/);
});

test('without plugins Permisos points to Iris Store', async () => {
    const { root } = await opened([]);
    assert.match(root.innerHTML, /No hay plugins instalados\. Están en Iris Store › Plugins del motor de IA\./);
});

test('«Permitir» asks Core, which asks in Windows; the panel says where to answer and shows a «Cancelar»', async () => {
    let answer;
    const { app, root, calls } = await opened([card('demo')], {
        enable: () => new Promise((resolve) => { answer = resolve; }),
    });
    const click = root.click({ enginePlugin: 'demo', pluginAction: 'enable' });
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.ok(root.innerHTML.includes(PLUGIN_ENABLE_WAIT));
    assert.match(root.innerHTML, /data-plugin-action="enable"[^>]*disabled/, 'buttons wait meanwhile');
    answer({ ok: false, status: 409, json: async () => ({ error: { code: 'not_confirmed',
        message: 'No se hizo nada: elegiste Cancelar en la ventana de Windows.' } }) });
    await click;
    assert.match(root.innerHTML, /elegiste Cancelar en la ventana de Windows/);
    assert.equal(app.busy, '');
    assert.equal(calls.filter((call) => call.url === '/api/engine-plugins/demo/enable' && call.method === 'POST').length, 1);
});

test('a click on the state a plugin already has sends nothing', async () => {
    const { root, calls } = await opened([card('demo')]);
    await root.click({ enginePlugin: 'demo', pluginAction: 'disable' });
    await root.click({ enginePlugin: 'otro', pluginAction: 'enable' });
    assert.equal(calls.filter((call) => call.method === 'POST').length, 0);
});
