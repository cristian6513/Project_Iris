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
const { NOUS_CONSENT, NOUS_LINK_REMINDER } = await import('../ui/nous.js');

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

test('the easiest way comes first: Nous, then Google on this PC, called advanced', async () => {
    const { app, root } = open({ 'GET /': [200, nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null })] });
    await app.refresh({ opening: true });
    const titles = root.findAll('source-title').map((node) => node.textContent);
    assert.deepEqual(titles, ['Cuenta de Nous (conectores en la nube) · lo más fácil', 'Google (en este PC) · avanzado']);
    assert.match(root.find('google').find('source-text').textContent, /Google Cloud/, 'it says what the advanced way needs');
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
        if (answer) assert.deepEqual(server.calls.at(-1), { method: 'POST', path: '/stop', body: { confirm: true } }, 'the dialog\'s yes is sent');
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

// ── Owner's decision of 2026-12-17: no per-app switch; the person is told what signing in accepts ──

const consentText = (root) => root.find('nous-consent').text();
const childIndex = (parent, part) => parent.children.findIndex((node) => node.all().some((inner) => inner.dataset.part === part));
const apps = (...rows) => ({ state: 'ready', apps: rows.map(([connector, name, state]) => ({ connector, name, state,
    linked: state === 'linked' || state === 'off' })) });

test('signing in shows a short notice above «Iniciar sesión en Nous»: what the AI engine may do and how to stop it', async () => {
    const { app, root, server } = open({ 'GET /': [200, nous({ signed_in: false })],
        'POST /sign-in': [200, { id: 'sesion-3', status: 'pending', url: 'https://portal.nousresearch.com/device', user_code: 'WXYZ-0001' }] });
    await app.refresh({ opening: true });
    const panel = root.find('nous-login');
    assert.ok(childIndex(panel, 'nous-consent') >= 0 && childIndex(panel, 'nous-consent') < childIndex(panel, 'nous-sign-in'),
        'the notice comes before the button');
    const text = consentText(root);
    assert.match(text, /Si inicias sesión y vinculas apps en Nous, aceptas que el motor de IA las use por ti/);
    assert.match(text, /leer, y también enviar, cambiar o borrar, sin preguntarte cada vez/);
    assert.match(text, /podría intentar engañarlo/);
    assert.match(text, /desvincular una app en el portal de Nous/);
    assert.match(text, /o pulsar «Dejar de usar en IRIS» para que el motor de IA deje de usarlas todas/);
    assert.doesNotMatch(text, /hermes/i);
    assert.equal(root.findAll('nous-consent-item').length, 3, 'three short lines');
    assert.ok(NOUS_CONSENT.join(' ').length < 450, 'short: no wall of text');
    assert.equal(root.find('nous-sign-in').textContent, 'Iniciar sesión en Nous');
    assert.equal(root.find('nous-login').find('periodic-input'), undefined, 'the click is the acceptance: no checkbox');
    root.find('nous-sign-in').fire('click');
    await settle();
    assert.equal(server.calls.filter((call) => call.path === '/sign-in').length, 1);
    assert.ok(root.find('nous-consent'), 'still said while the code is shown');
    assert.equal(root.find('nous-code').textContent, 'WXYZ-0001');
    app.dispose();
});

test('the window no longer says nothing reaches the AI: the Nous section says what the AI engine may use', async () => {
    const { app, root } = open({ 'GET /': [200, linked()] });
    await app.refresh({ opening: true });
    const intro = root.find('intro').textContent;
    assert.match(intro, /las apps que vincules en tu cuenta de Nous/);
    assert.doesNotMatch(intro, /nada se envía a la IA/);
    app.dispose();
});

test('the intro says the Nous account links many apps and the AI engine may use them all', async () => {
    for (const state of [nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null }), nous({ signed_in: false }), linked()]) {
        const { app, root } = open({ 'GET /': [200, state] });
        await app.refresh({ opening: true });
        const intro = root.find('nous').find('source-text').textContent;
        assert.match(intro, /vincular Gmail, Google Calendar y muchas otras apps \(Notion, Slack, Google Drive, Canva…\)/);
        assert.match(intro, /Correo y Calendario muestran Gmail y Google Calendar/);
        assert.match(intro, /el motor de IA puede usar todas las apps que vincules/);
        assert.match(intro, /pasan por los servidores de Nous/);
        assert.doesNotMatch(intro, /solo para mostrarlas/);
        app.dispose();
    }
});

test('every other app linked in the Nous account is listed with its state; Gmail and Calendar keep their rows', async () => {
    const state = linked({ linked_apps: apps(['gmail', 'Gmail', 'linked'], ['googlecalendar', 'Google Calendar', 'linked'],
        ['canva_mcp', 'Canva', 'pending'], ['googledrive', 'Google Drive', 'linked'], ['notion', 'Notion', 'linked'],
        ['slack', 'Slack', 'lapsed'], ['stripe_mcp', 'Stripe', 'off'], ['raro', 'Raro', 'desconocido']) });
    const { app, root, server } = open({ 'GET /': [200, state] });
    await app.refresh({ opening: true });
    const box = root.find('nous-apps');
    assert.equal(box.find('nous-apps-title').textContent, 'Otras apps vinculadas en tu cuenta de Nous');
    const rows = box.findAll('nous-app').map((row) => [row.dataset.connector, row.find('nous-app-name').textContent, row.find('nous-app-state').textContent]);
    assert.deepEqual(rows, [
        ['canva_mcp', 'Canva', 'No vinculada: falta terminar en Nous'],
        ['googledrive', 'Google Drive', 'Vinculada'],
        ['notion', 'Notion', 'Vinculada'],
        ['slack', 'Slack', 'No vinculada: la vinculación venció'],
        ['stripe_mcp', 'Stripe', 'Vinculada, pero tu cuenta de Nous no la deja usar'],
    ]);
    assert.equal(root.findAll('nous-service').length, 2, 'Gmail and Google Calendar keep their own rows');
    assert.ok(root.find('nous-sync'), 'with «Actualizar datos»');
    const other = box.find('nous-link-other');
    assert.equal(other.textContent, 'Vincular otra app en Nous');
    assert.equal(other.href, PORTAL);
    assert.equal(other.target, '_blank');
    assert.equal(other.rel, 'noopener noreferrer');
    assert.equal(box.find('nous-link-reminder').textContent, NOUS_LINK_REMINDER);
    assert.match(NOUS_LINK_REMINDER, /enviar, cambiar o borrar, sin preguntarte cada vez/);
    assert.deepEqual(server.calls.map((call) => call.method), ['GET'], 'showing the list reaches nothing');
    app.dispose();
});

test('an empty list says how to link more apps', async () => {
    const { app, root } = open({ 'GET /': [200, linked({ linked_apps: apps(['googlecalendar', 'Google Calendar', 'linked']) })] });
    await app.refresh({ opening: true });
    assert.equal(root.findAll('nous-app').length, 0);
    assert.match(root.find('nous-apps-empty').textContent, /Todavía no hay otras apps vinculadas.*Notion, Google Drive, Slack, Canva/);
    assert.equal(root.find('nous-link-other').href, PORTAL);
    app.dispose();
});

test('a list that could not be read is said in one line and Gmail and Calendar show as before', async () => {
    for (const state of [linked({ linked_apps: { state: 'unavailable', apps: [] } }), linked(),
        nous({ state: 'unreachable', error: { code: 'unreachable', message: 'No se pudo hablar con Nous.' }, linked_apps: { state: 'unavailable', apps: [] } })]) {
        const { app, root } = open({ 'GET /': [200, state] });
        await app.refresh({ opening: true });
        assert.match(root.find('nous-apps-note').textContent, /No se pudo leer la lista de apps vinculadas/);
        assert.equal(root.findAll('nous-app').length, 0);
        assert.equal(root.findAll('nous-service').length, 2);
        assert.ok(root.find('nous-check') && root.find('nous-stop'), 'the rest of the section stays');
        assert.equal(root.find('nous-link-other').href, PORTAL);
        app.dispose();
    }
});

test('before «Comprobar» the list adds no note of its own', async () => {
    const { app, root } = open({ 'GET /': [200, nous({ linked_apps: { state: 'unchecked', apps: [] } })] });
    await app.refresh({ opening: true });
    assert.match(root.find('nous').text(), /Pulsa «Comprobar» para ver qué apps tienes vinculadas en Nous/);
    assert.equal(root.find('nous-apps-note'), undefined);
    assert.equal(root.find('nous-apps-empty'), undefined);
    assert.ok(root.find('nous-link-reminder'));
    app.dispose();
});

test('only an https portal becomes «Vincular otra app en Nous»', async () => {
    for (const portal of ['http://portal.example.test/connectors', 'javascript:alert(1)', '', null, 'https://' + 'a'.repeat(2000)]) {
        const { app, root } = open({ 'GET /': [200, linked({ portal_url: portal, linked_apps: apps(['notion', 'Notion', 'linked']) })] });
        await app.refresh({ opening: true });
        assert.equal(root.find('nous-link-other'), undefined, String(portal));
        assert.equal(root.find('nous-portal'), undefined, String(portal));
        assert.ok(root.find('nous-app'), 'the list itself still shows');
        app.dispose();
    }
});

test('waiting for a link reminds what linking allows', async () => {
    const { app, root } = open({ 'GET /': [200, linked({ pending: { service: 'gmail.read', url: LINK, expires_at: null } })] });
    await app.refresh({ opening: true });
    assert.equal(root.find('nous-link').find('nous-link-reminder').textContent, NOUS_LINK_REMINDER);
    app.dispose();
});

const blockedNow = (stopped) => nous({ permission: { capability: 'connectors.cloud', allowed: false }, signed_in: null, stopped });

test('«Dejar de usar en IRIS» says first that it also sets Permisos to «Bloquear» for the AI engine', async () => {
    const { app, root, confirms } = open({ 'GET /': [200, linked()] });
    await app.refresh({ opening: true });
    root.find('nous-stop').fire('click');
    await settle();
    const { message } = confirms[0];
    assert.match(message, /^El motor de IA dejará de usar todas las apps de tu cuenta de Nous/);
    assert.match(message, /Permisos pasará a «Bloquear» en «Conectores en la nube»/);
    assert.match(message, /Correo y Calendario dejarán de leerlas, e IRIS olvidará lo que leyó/);
    assert.match(message, /puedes desvincularlas en el portal de Nous/);
    assert.doesNotMatch(message, /puede seguir usándolas|hermes/i);
    assert.equal(confirms[0].tone, 'danger');
    app.dispose();
});

test('after «Dejar de usar en IRIS» the section is blocked and says what happened, with Permisos\' own engine message', async () => {
    for (const [engine, said] of [
        ['Aplicado en el motor de IA.', /Aplicado en el motor de IA\.$/],
        ['Tu chat usa un motor de IA de otro equipo: allí no se puede aplicar.', /otro equipo: allí no se puede aplicar\.$/],
        [null, /ya no leen tus cuentas de Nous\.$/],
    ]) {
        const { app, root, server } = open({ 'GET /': [200, linked()], 'POST /stop': [200, blockedNow({ blocked: true, engine })] }, { answer: true });
        await app.refresh({ opening: true });
        root.find('nous-stop').fire('click');
        await settle();
        const notice = root.find('nous').findAll('nous-status').at(-1).textContent;
        assert.match(notice, /^Listo: Permisos bloquea «Conectores en la nube» y Correo y Calendario ya no leen tus cuentas de Nous\./);
        assert.match(notice, said);
        assert.ok(root.find('nous-blocked-text'), 'the section now shows Permisos blocked');
        for (const part of ['nous-stop', 'nous-check', 'nous-apps']) assert.equal(root.find(part), undefined, part);
        assert.ok(root.find('nous-permissions'), '«Abrir Permisos» to allow it again');
        assert.deepEqual(server.calls.map((call) => `${call.method} ${call.path}`), ['GET /', 'POST /stop']);
        app.dispose();
    }
});

test('if Permisos could not be blocked, the notice says so and how to do it', async () => {
    for (const stopped of [{ blocked: false, engine: null }, undefined]) {
        const { app, root } = open({ 'GET /': [200, linked()], 'POST /stop': [200, nous({ state: 'unchecked', stopped })] }, { answer: true });
        await app.refresh({ opening: true });
        root.find('nous-stop').fire('click');
        await settle();
        const notice = root.find('nous').findAll('nous-status').at(-1).textContent;
        assert.match(notice, /no se pudo bloquear «Conectores en la nube»\. Elige «Bloquear» en Permisos/);
        assert.doesNotMatch(notice, /^Listo/);
        app.dispose();
    }
});

test('a refused «Dejar de usar» (no confirmation reached Core) is said and changes nothing here', async () => {
    const { app, root } = open({ 'GET /': [200, linked()],
        'POST /stop': [409, { error: { code: 'confirm_required', message: 'Confirma «Dejar de usar en IRIS» en el diálogo de IRIS.' } }] }, { answer: true });
    await app.refresh({ opening: true });
    root.find('nous-stop').fire('click');
    await settle();
    assert.match(root.find('nous').findAll('nous-status').at(-1).textContent, /Confirma «Dejar de usar en IRIS»/);
    assert.ok(root.find('nous-stop'), 'still allowed: the section stays');
    app.dispose();
});

test('the linked apps never name the engine either', async () => {
    const { app, root } = open({ 'GET /': [200, linked({ linked_apps: apps(['notion', 'Notion', 'linked'], ['slack', 'Slack', 'lapsed']) })] });
    await app.refresh({ opening: true });
    assert.doesNotMatch(root.find('nous').text(), /hermes/i);
    app.dispose();
});
