import test from 'node:test';
import assert from 'node:assert/strict';

import { ContinuityCenterApp } from '../../face/js/continuity_center.js';

test('shows a neutral loading diagnosis before the first Hermes snapshot', () => {
    const app = new ContinuityCenterApp({ root: null, fetchImpl: null });

    app.loading = true;
    app._loaded = false;
    assert.match(app._modeMarkup(), /Consultando perfiles/);
    assert.doesNotMatch(app._modeMarkup(), /desconectado/i);

    app._loaded = true;
    app.snapshot.mode = 'native';
    assert.match(app._modeMarkup(), /Motor de IA conectado/);
});

// 2026-12-01: «Perfiles y sesiones» asks with IRIS OS' dialogs, not the browser's
// confirm/prompt («Una página incrustada en 127.0.0.1:8765 dice…» in the desktop app).
const { normalizeContinuitySnapshot } = await import('../../face/js/continuity_state.js');

const SNAPSHOT = {
    mode: 'native',
    gateway_profile: 'default',
    profiles: [{ name: 'default', active: true }, { name: 'trabajo' }],
    sessions: [
        { id: 'actual', title: 'Hoy', is_current: true },
        { id: 's-1', title: 'Viaje a Lima' },
    ],
    supports: {
        profiles: true, profile_activation: true, sessions: true, session_update: true,
        session_create: true, session_fork: true, resume_in_iris: true,
    },
};

function setup(answers = {}) {
    const asked = [];
    const requests = [];
    const answer = (kind, options) => {
        asked.push({ kind, ...options });
        const value = answers[kind];
        return Promise.resolve(typeof value === 'function' ? value(options) : value);
    };
    const app = new ContinuityCenterApp({
        root: null,
        fetchImpl: async (path, options = {}) => {
            requests.push({ path, method: options.method || 'GET', body: options.body ? JSON.parse(options.body) : null });
            return { ok: true, json: async () => (path.startsWith('/api/hermes/continuity?') ? SNAPSHOT : { session_id: 'nueva' }) };
        },
        dialogs: { confirm: (options) => answer('confirm', options), form: (options) => answer('form', options) },
    });
    app._loaded = true;
    app.snapshot = normalizeContinuitySnapshot(SNAPSHOT);
    app.selectedSessionId = 's-1';
    const writes = () => requests.filter(({ method }) => method !== 'GET');
    return { app, asked, writes };
}

test('the panel uses IRIS OS dialogs by default, never the browser ones', () => {
    const app = new ContinuityCenterApp({ root: null, fetchImpl: null });
    // The module imports iris_dialog.js with its cache version, so compare by name.
    assert.equal(app.dialogs.confirm.name, 'irisConfirm');
    assert.equal(app.dialogs.form.name, 'irisForm');
});

test('cancelling any dialog changes nothing, as the browser dialogs did', async () => {
    const { app, asked, writes } = setup({ confirm: false, form: null });
    await app._activateProfile('trabajo');
    await app._resumeSession();
    await app._createSession();
    await app._forkSession();
    await app._updateSession('rename');
    assert.deepEqual(asked.map(({ kind }) => kind), ['confirm', 'confirm', 'form', 'form', 'form']);
    assert.deepEqual(writes(), []);
    assert.equal(app.busyAction, '');
});

test('switching profile and continuing a session ask first, in plain words', async () => {
    const { app, asked, writes } = setup({ confirm: true });
    await app._activateProfile('trabajo');
    await app._resumeSession();
    assert.equal(asked[0].title, 'Cambiar de perfil');
    assert.match(asked[0].message, /motor de IA usará «trabajo» cuando se reinicie/);
    assert.equal(asked[0].confirmLabel, 'Usar al reiniciar');
    assert.equal(asked[1].title, 'Continuar conversación');
    assert.match(asked[1].message, /«Viaje a Lima».*queda guardada en el motor de IA/);
    for (const options of asked) assert.doesNotMatch(JSON.stringify(options), /Hermes|Gateway/);
    assert.deepEqual(writes().map(({ path, body }) => [path, body]), [
        ['/api/hermes/continuity/profiles/activate', { name: 'trabajo', confirm: true }],
        ['/api/hermes/continuity/sessions/s-1/resume', { confirm: true }],
    ]);
});

test('a new conversation and a branch take an optional name from one IRIS form', async () => {
    const { app, asked, writes } = setup({ form: ({ title }) => (title === 'Crear rama' ? { title: '' } : { title: 'Ideas' }) });
    await app._createSession();
    app.selectedSessionId = 's-1';  // creating it selected the new conversation
    await app._forkSession();
    assert.equal(asked[0].title, 'Nueva conversación');
    assert.deepEqual(asked[0].fields.map(({ name, required }) => [name, required === true]), [['title', false]]);
    // The branch used two browser dialogs (name, then confirm); one IRIS dialog says both.
    assert.equal(asked[1].title, 'Crear rama');
    assert.match(asked[1].message, /copiará esta conversación a una rama nueva y la abrirá\. La original se conserva\./);
    assert.equal(asked[1].confirmLabel, 'Crear y abrir');
    for (const options of asked) assert.doesNotMatch(JSON.stringify(options), /Hermes|Gateway|transcript/);
    assert.deepEqual(writes().map(({ path, body }) => [path, body]), [
        ['/api/hermes/continuity/sessions', { title: 'Ideas', confirm: true }],
        ['/api/hermes/continuity/sessions/s-1/fork', { title: '', confirm: true }],
    ]);
});

test('renaming starts from the current title and skips an empty or unchanged one', async () => {
    let next = { title: 'Viaje a Lima' };
    const { app, asked, writes } = setup({ form: () => next });
    await app._updateSession('rename');
    next = { title: '   ' };
    await app._updateSession('rename');
    next = { title: '  Viaje a Cusco ' };
    await app._updateSession('rename');
    assert.equal(asked[0].title, 'Renombrar sesión');
    assert.deepEqual(asked[0].fields, [{ name: 'title', label: 'Nuevo título', value: 'Viaje a Lima', required: true }]);
    assert.deepEqual(writes().map(({ path, method, body }) => [path, method, body]), [
        ['/api/hermes/continuity/sessions/s-1', 'PATCH', { title: 'Viaje a Cusco' }],
    ]);
});

test('a second click while a dialog is open does not start a second action', async () => {
    let accept;
    const { app, writes } = setup({ confirm: () => new Promise((resolve) => { accept = resolve; }) });
    const first = app._resumeSession();
    app.busyAction = 'create';  // another action started while the question was open
    accept(true);
    await first;
    assert.deepEqual(writes(), []);
});
