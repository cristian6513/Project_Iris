import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { EngineStatus, engineIsBack, engineNotice, normalizeEngine, restartRefusal } from '../../face/js/engine_status.js';
import { errorText } from '../../face/js/error_text.js';
import { desktopStatus } from '../../face/js/os_desktop_status.js';
import { ENGINE_LOST, normalizeSelectorState, statusView, turnNotice } from '../../face/js/model_selector_state.js';

class Node {
    constructor(tag) { Object.assign(this, { tagName: tag.toUpperCase(), children: [], listeners: {}, attributes: {},
        dataset: {}, textContent: '', className: '', hidden: false, disabled: false, parentNode: null }); }
    append(...nodes) { for (const node of nodes) { node.parentNode = this; this.children.push(node); } }
    insertBefore(node, before) { node.parentNode = this; this.children.splice(this.children.indexOf(before), 0, node); }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    click() { if (!this.disabled) (this.listeners.click || []).forEach(fn => fn({})); }
}
const doc = { createElement: tag => new Node(tag) };
const answer = (status, body) => ({ ok: status < 400, status, json: async () => body });

function scene(options = {}) {
    const timers = [], changes = [], chat = new Node('div'), composer = new Node('div'), home = new Node('div');
    chat.append(composer);
    const status = new EngineStatus({ doc, later: (work, ms) => timers.push({ work, ms }), cancel: () => {},
        onChange: engine => changes.push(engine.state), ...options });
    status.mount(chat, composer);
    status.mount(home);
    return { status, chat, home, composer, timers, changes, notices: status.places };
}

test('nothing is shown while the engine works, is off or Core does not say', () => {
    const { status, chat, composer, notices } = scene();
    assert.equal(chat.children.at(-1), composer);  // the notice goes above the message box
    for (const payload of [undefined, null, {}, { state: 'ready' }, { state: 'off' }, { state: 'inventado', message: 'x' }]) {
        status.update(payload);
        assert.ok(notices.every(({ node }) => node.hidden), JSON.stringify(payload));
    }
    assert.equal(notices[0].node.attributes.role, 'status');
});

test('a restart is told in the chat and on the home, and its return is said for a moment', () => {
    const { status, notices, timers, changes } = scene();
    status.update({ state: 'restarting', message: 'Lo estoy reiniciando (intento 1 de 5)…' });
    for (const { node, text, button } of notices) {
        assert.equal(node.hidden, false);
        assert.equal(text.textContent, 'Lo estoy reiniciando (intento 1 de 5)…');
        assert.equal(button.hidden, true);
    }
    status.update({ state: 'ready' });
    assert.match(notices[0].text.textContent, /ya funciona otra vez/);
    timers.at(-1).work();
    assert.ok(notices.every(({ node }) => node.hidden));
    assert.deepEqual(changes, ['restarting', 'ready']);
});

test('the first start of the day ends without a word', () => {
    const { status, notices } = scene();
    status.update({ state: 'starting', message: 'Arrancando' });
    status.update({ state: 'ready' });
    assert.ok(notices.every(({ node }) => node.hidden));
    assert.equal(engineIsBack({ state: 'setup' }, { state: 'ready' }), true);
});

test('«Reiniciar motor» asks Core once, from either place, and sends nothing else', async () => {
    let asked = 0, release;
    const { status, notices } = scene({ request: () => { asked += 1; return new Promise(done => { release = done; }); } });
    status.update({ state: 'failed', message: 'No pude reiniciar el motor de IA.' });
    assert.equal(notices[0].button.textContent, 'Reiniciar motor');
    notices[0].button.click();
    notices[1].button.click();
    assert.equal(asked, 1);
    assert.ok(notices.every(({ button }) => button.disabled && button.textContent === 'Reiniciando…'));
    release(answer(202, { state: 'restarting', message: 'Estoy reiniciando el motor de IA.' }));
    await new Promise(setImmediate);
    assert.ok(notices.every(({ button, text }) => button.hidden && /Estoy reiniciando/.test(text.textContent)));
});

test('a refused restart says what to do and leaves the button', async () => {
    for (const [request, words] of [
        [async () => answer(403, { detail: 'Local administration required' }), /desde el PC/],
        [async () => answer(503, { message: 'No pude reiniciar el motor de IA.' }), /No pude reiniciar/],
        [async () => answer(500, { detail: 'Traceback…' }), /Vuelve a intentarlo/],
        [async () => { throw new TypeError('Failed to fetch'); }, /No pude conectar con IRIS/],
    ]) {
        const { status, notices } = scene({ request });
        status.update({ state: 'failed', message: 'motivo' });
        await status.restart();
        assert.match(notices[0].text.textContent, words);
        assert.doesNotMatch(notices[0].text.textContent, /Local administration|Traceback|fetch/);
        assert.equal(notices[0].button.hidden, false);
        assert.equal(notices[0].button.disabled, false);
        status.update({ state: 'restarting', message: 'Reiniciando' });  // fresh news replace it
        assert.equal(notices[0].text.textContent, 'Reiniciando');
    }
    assert.match(restartRefusal(500, null ?? undefined), /unos segundos/);
});

test('a message is text, bounded, and every state has words', () => {
    assert.equal(normalizeEngine({ state: 'failed', message: 'x'.repeat(900) }).message.length, 500);
    for (const state of ['starting', 'restarting', 'failed', 'setup', 'unresponsive']) {
        const notice = engineNotice({ state });
        assert.ok(notice.text.length > 10);
        assert.equal(notice.canRestart, ['failed', 'setup', 'unresponsive'].includes(state));
        assert.doesNotMatch(notice.text, /hermes|gateway/i);
        const header = desktopStatus({ runtimeChecked: true, runtimeReady: true, engine: state });
        assert.match(header.text, /motor de IA/);
        assert.equal(header.tone, notice.canRestart ? 'error' : 'checking');
    }
    assert.equal(desktopStatus({ runtimeChecked: true, runtimeReady: true, engine: 'ready' }).text, 'En espera');
    assert.equal(desktopStatus({ runtimeChecked: true, engine: 'failed' }).text, 'Sin conexión local');
});

test('a reply cut by the engine blames neither the model nor the key', () => {
    const outcome = { status: 'failed', error: ENGINE_LOST, model: 'alpha-9' };
    assert.equal(turnNotice(outcome), null);
    const state = normalizeSelectorState({ supported: true, conversation: { state: 'failed', last: outcome } });
    assert.match(statusView(state).text, /motor de IA se cerró\. No es culpa del modelo/);
});

test('raw browser errors and codes become a next step; IRIS\' own sentences stay', () => {
    const warn = console.warn, seen = [];
    console.warn = (...args) => seen.push(args);
    try {
        assert.equal(errorText(new Error('Elige otra carpeta.')), 'Elige otra carpeta.');
        assert.match(errorText(new TypeError('Failed to fetch'), 'No pude guardar.'), /No pude conectar con IRIS/);
        for (const raw of [new SyntaxError('Unexpected token < in JSON'), new TypeError("Cannot read 'x' of undefined"),
            new Error('HTTP 500'), new Error('Avatar: HTTP 502'), new Error('HTTP 500/404'), new Error('HTTP undefined'), new Error('503')]) {
            assert.equal(errorText(raw, 'No pude guardar.'), 'No pude guardar.');
        }
        assert.equal(errorText(null, 'No pude guardar.'), 'No pude guardar.');
        assert.equal(errorText('Ya hay una rutina con ese nombre.'), 'Ya hay una rutina con ese nombre.');
        assert.equal(errorText(new Error('Google respondió 404 al pedir el calendario.')), 'Google respondió 404 al pedir el calendario.');
        assert.equal(seen.length, 8);  // the original is kept in the console
    } finally { console.warn = warn; }
});

test('Core\'s hello and its events reach the notice, in the chat and on the home', () => {
    const app = readFileSync(new URL('../../face/js/app.js', import.meta.url), 'utf8');
    assert.match(app, /case 'engine_state':\s+this\.engineStatus\?\.update\(payload\)/);
    assert.match(app, /engineStatus\?\.update\(payload\.engine\)/);
    assert.match(app, /engineStatus\.mount\(this\.panel\.chatComposer\?\.parentNode, this\.panel\.chatComposer\)/);
    assert.match(app, /engineStatus\.mount\(this\.activityCanvas\.engineNoticeHost\)/);
    assert.match(readFileSync(new URL('../../face/index.html', import.meta.url), 'utf8'), /css\/engine_status\.css\?v=2/);
});

test('the setup wizard uses the same sentences and never prints an exception', () => {
    const read = name => readFileSync(new URL(`../../wizard/ui/${name}`, import.meta.url), 'utf8');
    const wizard = read('wizard.js');
    assert.match(wizard, /import\('\/shared\/error_text\.js\?v=1'\)/);
    assert.equal(/\b(?:e|err|error)\??\.message\b/.test(wizard), false);
    assert.equal(/backend rechazó|con el wizard backend|El stream/.test(wizard), false);
    assert.match(readFileSync(new URL('../../wizard/app.py', import.meta.url), 'utf8'), /"error_text\.js": \("js", "text\/javascript"\)/);
});

// ── No AI is ready: «Configura tu IA», never mixed with a stopped engine ──

test('without an AI the notice offers its setup, also while the engine is down, and leaves once it works', async () => {
    let body = { ready: false, code: 'missing_provider', message: 'Texto del servidor.' }, opened = 0, restarts = 0;
    const { status, notices, timers, changes } = scene({ readiness: async () => answer(200, body),
        onConfigure: () => { opened++; return true; }, request: async () => { restarts++; return answer(200, {}); } });
    status.update({ state: 'failed', message: 'El motor se detuvo.' });
    await status.checkAi();
    for (const { node, title, text, button } of notices) {
        assert.equal(node.hidden, false);
        assert.equal(title.textContent, 'Falta un paso: elige tu IA');
        assert.match(text.textContent, /necesita una IA/);
        assert.equal(button.textContent, 'Configura tu IA');
    }
    notices[0].button.click();
    assert.deepEqual([opened, restarts], [1, 0]);
    assert.equal(changes.at(-1), 'ai');

    body = { ready: true };
    timers.at(-1).work();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(notices[0].button.textContent, 'Reiniciar motor', 'now only the engine is missing');
    status.update({ state: 'ready' });
    assert.equal(status.ai, null);
});

test('a chosen AI that lost its access says which part is missing', () => {
    const key = engineNotice({ state: 'ready' }, { code: 'missing_api_key', message: 'Falta la clave de tu IA.' });
    assert.deepEqual([key.title, key.text, key.configure], ['Tu IA no está conectada', 'Falta la clave de tu IA.', 'Configura tu IA']);
    assert.equal(engineNotice({}, { code: 'gateway_down', message: 'No responde.' }).configure, 'Revisar tu IA');
});

test('a doubt about the AI shows nothing, and a failed setup says what to do', async () => {
    for (const reply of [answer(200, { ready: null }), answer(200, { ready: true }), answer(403, {}), answer(500, {})]) {
        const { status, notices } = scene({ readiness: async () => reply });
        await status.checkAi();
        assert.equal(notices[0].node.hidden, true);
    }
    const { status, notices } = scene({ readiness: async () => answer(200, { ready: false, code: 'missing_oauth' }), onConfigure: () => false });
    await status.checkAi();
    notices[0].button.click();
    assert.match(notices[0].text.textContent, /Cierra IRIS, vuelve a abrirla/);
});

test('an AI service that fails is told while the engine tries again, and leaves when that reply moves on', () => {
    const { status, notices } = scene();
    const shown = () => notices.every(({ node }) => !node.hidden);
    status.retry({ turn: 4, message: 'Tu servicio de IA está fallando. Lo estoy intentando otra vez.' });
    assert.ok(shown());
    assert.equal(notices[0].text.textContent, 'Tu servicio de IA está fallando. Lo estoy intentando otra vez.');
    assert.equal(notices[0].button.hidden, true);  // «Detener» is in the bar of the reply
    status.retryOver(3);  // another reply
    assert.ok(shown());
    status.retryOver(4);
    assert.ok(notices.every(({ node }) => node.hidden));
    status.retry({ turn: 5, message: '' });
    assert.ok(notices.every(({ node }) => node.hidden));
});

test('every new attempt leaves the same words, so a screen reader says them once', () => {
    const { status, notices } = scene();
    const { text } = notices[0];
    let writes = 0, value = '';
    Object.defineProperty(text, 'textContent', { get: () => value, set: (next) => { writes += 1; value = next; } });
    for (let attempt = 0; attempt < 5; attempt += 1) status.retry({ turn: 1, message: 'No consigo conectar con tu servicio de IA.' });
    assert.equal(writes, 1);
});

test('an engine that is down explains more than the reply it cut', () => {
    const { status, notices } = scene();
    status.retry({ turn: 1, message: 'Tu servicio de IA está fallando.' });
    status.update({ state: 'restarting', message: 'Lo estoy reiniciando' });
    assert.equal(notices[0].text.textContent, 'Lo estoy reiniciando');
});
