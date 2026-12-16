// Tests of Conexiones · «Cuenta de Nous (conectores en la nube)» against a scripted API: run with
// `node --test apps/conexiones/tests/*.test.mjs`. No network, no account: every answer is synthetic.
import { test } from 'node:test';
import assert from 'node:assert/strict';

class Node {
    constructor(tag) {
        Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, dataset: {}, textContent: '', className: '',
            disabled: false, checked: false });
    }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    fire(type) { for (const fn of this.listeners[type] || []) fn({ type, target: this }); }
    focus() { globalThis.document.activeElement = this; }
    all() { return [this, ...this.children.flatMap((child) => child.all())]; }
    find(part) { return this.all().find((node) => node.dataset.part === part); }
    findAll(part) { return this.all().filter((node) => node.dataset.part === part); }
    text() { return this.all().map((node) => node.textContent).join(' '); }
}
globalThis.document = { activeElement: null, createElement: (tag) => new Node(tag) };

const { createApp } = await import('../ui/main.js');

const PORTAL = 'https://portal.nousresearch.com/connectors';
const LINK = 'https://connect.example.test/link/sintetico';
const GOOGLE = { schema: 'iris.google-connections/v1', available: true, accounts: [], session: null };
const service = (name, connector, fields = {}) => ({ name, connector, connected: null, linked_accounts: [], auto: false,
    accounts: [], sync: { state: 'never' }, ...fields });
const nous = (fields = {}) => ({
    schema: 'iris.nous-connectors/v1', permission: { capability: 'connectors.cloud', allowed: true }, signed_in: true,
    checked_at: null, state: 'unchecked', error: null, portal_url: PORTAL, pending: null, reading: false,
    services: { 'calendar.read': service('Google Calendar', 'googlecalendar'), 'gmail.read': service('Gmail', 'gmail') },
    ...fields,
});
const linked = (fields = {}) => nous({ state: 'ready', checked_at: new Date().toISOString(), services: {
    'calendar.read': service('Google Calendar', 'googlecalendar', { connected: true, auto: true,
        accounts: [{ id: 'nacc_' + 'c'.repeat(32), email: 'ana@example.com', label: null, alias: null, duplicate: true }],
        sync: { state: 'idle', last_success_at: new Date(Date.now() - 2 * 60000).toISOString(), error: null, records: 3, complete: true } }),
    'gmail.read': service('Gmail', 'gmail', { connected: false }),
}, ...fields });

/** Scripted Google and Nous APIs; records every Nous call (Google has its own tests). */
function api(routes) {
    const calls = [];
    const fetchImpl = async (url, init = {}) => {
        if (url.startsWith('/api/connections/google')) return { ok: true, status: 200, json: async () => GOOGLE };
        const method = init.method || 'GET';
        const path = url.replace('/api/connections/nous', '') || '/';
        calls.push({ method, path, body: init.body ? JSON.parse(init.body) : undefined });
        const route = routes[`${method} ${path}`];
        const [status, body] = typeof route === 'function' ? route(calls.at(-1)) : (route || [404, {}]);
        return { ok: status < 400, status, json: async () => body };
    };
    return { calls, fetchImpl };
}

const settle = async () => { for (let i = 0; i < 6; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

function open(routes, extra = {}) {
    const server = api(routes);
    const confirms = [];
    const opened = [];
    const app = createApp({ id: 'conexiones', openApp: (id) => opened.push(id),
                            confirm: async (options) => { confirms.push(options); return extra.answer ?? false; } },
                          { fetchImpl: server.fetchImpl, requestId: () => 'peticion-0001' });
    const root = new Node('div');
    app.mount(root);
    return { app, root, server, confirms, opened };
}

/** Timers that run only when the test says so. */
function fakeTimers() {
    const realSet = globalThis.setTimeout, realClear = globalThis.clearTimeout;
    const timers = new Map();
    let next = 0;
    globalThis.setTimeout = (fn, ms) => { timers.set(++next, { fn, ms }); return next; };
    globalThis.clearTimeout = (id) => timers.delete(id);
    return {
        timers,
        async run() {
            const [id, entry] = timers.entries().next().value || [];
            assert.ok(entry, 'a poll is scheduled');
            timers.delete(id);
            entry.fn();
            await settle();
            return entry.ms;
        },
        restore() { globalThis.setTimeout = realSet; globalThis.clearTimeout = realClear; },
    };
}

test('Google (en este PC) comes first and stays the default; Nous comes second', async () => {
    const { app, root } = open({ 'GET /': [200, nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null })] });
    await app.refresh({ opening: true });
    const titles = root.findAll('source-title').map((node) => node.textContent);
    assert.deepEqual(titles, ['Google (en este PC)', 'Cuenta de Nous (conectores en la nube)']);
    assert.ok(root.find('google').find('connect'), 'connecting Google is offered as before');
    app.dispose();
});

test('blocked by Permisos: it explains how to allow it, opens Permisos, and offers nothing else', async () => {
    const { app, root, server, opened } = open({ 'GET /': [200, nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null })] });
    await app.refresh({ opening: true });
    app.setVisibility({ visible: true });
    const section = root.find('nous');
    assert.match(section.find('nous-blocked-text').textContent, /Permisos bloquea «Conectores en la nube».*Permitir/);
    for (const part of ['nous-sign-in', 'nous-connect', 'nous-check', 'nous-sync', 'nous-stop']) assert.equal(section.find(part), undefined, part);
    section.find('nous-permissions').fire('click');
    assert.deepEqual(opened, ['permissions']);
    assert.deepEqual(server.calls.map((call) => `${call.method} ${call.path}`), ['GET /'], 'opening reaches nothing');
    app.dispose();
});

test('signing in to Nous shows the code and an https page, polls only while visible, then checks', async () => {
    const clock = fakeTimers();
    try {
        let polls = 0;
        let signedIn = false;
        const { app, root, server } = open({
            'GET /': () => [200, nous({ signed_in: signedIn })],
            'POST /sign-in': [200, { id: 'sesion-1', status: 'pending', url: 'https://portal.nousresearch.com/device', user_code: 'ABCD-1234' }],
            'GET /sign-in/sesion-1': () => (++polls < 2 ? [200, { id: 'sesion-1', status: 'pending', url: 'https://portal.nousresearch.com/device', user_code: 'ABCD-1234' }]
                : (signedIn = true, [200, { id: 'sesion-1', status: 'approved' }])),
            'POST /check': () => [200, linked()],
        });
        await app.refresh({ opening: true });
        assert.match(root.find('nous-sign-in-text').textContent, /proveedor de IA del chat no cambia/);
        root.find('nous-sign-in').fire('click');
        root.find('nous-sign-in').fire('click'); // a double click
        await settle();
        assert.equal(server.calls.filter((call) => call.path === '/sign-in').length, 1, 'one sign-in');
        assert.equal(root.find('nous-code').textContent, 'ABCD-1234');
        assert.equal(root.find('nous-sign-in-link').href, 'https://portal.nousresearch.com/device');
        assert.equal(clock.timers.size, 0, 'hidden: no polling');
        app.setVisibility({ visible: true });
        assert.equal(await clock.run(), 2000);
        assert.equal(await clock.run(), 2000);
        assert.ok(server.calls.some((call) => call.method === 'POST' && call.path === '/check'), 'signed in: Nous is checked');
        assert.match(root.find('nous').text(), /Sesión de Nous iniciada/);
        assert.ok(root.find('nous-sync'), 'a linked app can be read');
        app.dispose();
    } finally { clock.restore(); }
});

test('only an https page becomes a link', async () => {
    const { app, root } = open({ 'GET /': [200, nous({ signed_in: false })],
        'POST /sign-in': [200, { id: 'sesion-2', status: 'pending', url: 'http://inseguro.example.test/', user_code: 'X' }] });
    await app.refresh({ opening: true });
    root.find('nous-sign-in').fire('click');
    await settle();
    assert.equal(root.find('nous-sign-in-link'), undefined);
    assert.match(root.find('nous-sign-in-text').textContent, /Preparando/);
    app.dispose();
});

test('«Comprobar» and linking an app happen only on a click; the link is checked only while visible', async () => {
    const clock = fakeTimers();
    try {
        let state = nous();
        const { app, root, server } = open({
            'GET /': () => [200, state],
            'POST /check': () => [200, state = state.pending ? linked() : linked({ services: { ...linked().services,
                'calendar.read': service('Google Calendar', 'googlecalendar', { connected: false }) } })],
            'POST /connect': (call) => [200, state = { ...state, pending: { service: call.body.service, url: LINK, expires_at: new Date(Date.now() + 600000).toISOString() } }],
        });
        await app.refresh({ opening: true });
        assert.match(root.find('nous').text(), /Pulsa «Comprobar»/);
        assert.deepEqual(server.calls.map((call) => call.method), ['GET'], 'opening does not reach Nous');
        root.find('nous-check').fire('click');
        await settle();
        const connect = root.findAll('nous-connect').find((node) => node.dataset.key === 'nous-connect:gmail.read');
        assert.equal(connect.textContent, 'Vincular Gmail');
        connect.fire('click');
        await settle();
        assert.deepEqual(server.calls.at(-1), { method: 'POST', path: '/connect', body: { service: 'gmail.read' } });
        assert.equal(root.find('nous-link-open').href, LINK);
        assert.match(root.find('nous-link-title').textContent, /Gmail/);
        assert.equal(clock.timers.size, 0, 'hidden: no checking');
        app.setVisibility({ visible: true });
        assert.equal(await clock.run(), 8000);
        assert.equal(root.find('nous-link'), undefined, 'linked: the wait ends');
        app.setVisibility({ visible: false });
        assert.equal(clock.timers.size, 0);
        app.dispose();
    } finally { clock.restore(); }
});

test('a linked app shows its accounts, the «same account on this PC» note, and reads only on a click', async () => {
    let state = linked();
    const { app, root, server } = open({
        'GET /': () => [200, state],
        'PATCH /services': (call) => [200, state = linked({ services: { ...linked().services,
            'calendar.read': { ...linked().services['calendar.read'], auto: call.body.services.includes('calendar.read') } } })],
        'POST /sync': () => [202, state],
    });
    await app.refresh({ opening: true });
    const calendar = root.findAll('nous-service').find((node) => node.dataset.service === 'calendar.read');
    assert.equal(calendar.find('nous-linked').textContent, 'Vinculada en Nous');
    assert.equal(calendar.find('nous-account').textContent, 'ana@example.com');
    assert.match(calendar.find('nous-duplicate').textContent, /usan la de este PC/);
    assert.match(calendar.find('reading').textContent, /Última lectura hace 2 min · 3 eventos/);
    const auto = calendar.find('periodic-input');
    assert.equal(auto.checked, true);
    auto.checked = false;
    auto.fire('change');
    await settle();
    assert.deepEqual(server.calls.at(-1), { method: 'PATCH', path: '/services', body: { services: [] } });
    root.findAll('nous-sync').find((node) => node.dataset.key === 'nous-sync:calendar.read').fire('click');
    await settle();
    assert.deepEqual(server.calls.at(-1), { method: 'POST', path: '/sync', body: { services: ['calendar.read'] } });
    assert.equal(root.find('nous-portal').href, PORTAL);
    app.dispose();
});

test('«Dejar de usar en IRIS» asks in IRIS\' dialog first; «no» changes nothing', async () => {
    for (const answer of [false, true]) {
        const { app, root, server, confirms } = open({ 'GET /': [200, linked()], 'POST /stop': [200, nous({ state: 'unchecked' })] }, { answer });
        await app.refresh({ opening: true });
        root.find('nous-stop').fire('click');
        await settle();
        assert.equal(confirms.length, 1);
        assert.match(confirms[0].message, /siguen vinculadas en Nous/);
        assert.equal(server.calls.some((call) => call.path === '/stop'), answer, answer ? 'stopped after «sí»' : 'nothing after «no»');
        app.dispose();
    }
});

test('a block from Permisos while acting is said and the state is read again', async () => {
    let allowed = true;
    const { app, root, server } = open({
        'GET /': () => [200, allowed ? linked() : nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null })],
        'POST /sync': () => { allowed = false; return [403, { error: { code: 'permission_blocked', message: 'Permisos bloquea «Conectores en la nube».' } }]; },
    });
    await app.refresh({ opening: true });
    root.findAll('nous-sync')[0].fire('click');
    await settle();
    assert.match(root.find('nous').text(), /Permisos bloquea/);
    assert.ok(root.find('nous-permissions'));
    assert.equal(server.calls.filter((call) => call.method === 'GET').length, 2);
    app.dispose();
});

test('the section never names the engine', async () => {
    for (const state of [nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null }),
        nous({ signed_in: false }), nous(), linked(), linked({ pending: { service: 'gmail.read', url: LINK, expires_at: null },
            error: { code: 'not_enabled', message: 'Tu cuenta de Nous todavía no tiene los conectores activados.' } })]) {
        const { app, root } = open({ 'GET /': [200, state] });
        await app.refresh({ opening: true });
        assert.doesNotMatch(root.find('nous').text(), /hermes/i);
        app.dispose();
    }
});

test('an unreadable state is said and «Reintentar» reads it again', async () => {
    let first = true;
    const { app, root, server } = open({ 'GET /': () => (first ? (first = false, [503, {}]) : [200, nous()]) });
    await app.refresh({ opening: true });
    assert.match(root.find('nous-status').textContent, /no están disponibles/);
    root.find('nous-retry').fire('click');
    await settle();
    assert.equal(server.calls.length, 2);
    assert.ok(root.find('nous-check'));
    app.dispose();
});
