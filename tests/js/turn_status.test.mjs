// «Pensando…» with «Detener» in the chat, and each question once in every window.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { TurnStatusBar, clockText, keepLastInView, stoppedNotice, toolStep } from '../../face/js/turn_status.js';
import { SeenMessages, newMessageId } from '../../face/js/shared_questions.js';
import { withAttachments } from '../../face/js/chat_attachments.js';
import { miniDocument } from './mini_dom.mjs';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');

let doc, host, input, clock, timers, stopped, bar;
const advance = (ms) => {
    const until = clock + ms;
    for (;;) {
        const next = timers.filter((t) => t.at <= until).sort((a, b) => a.at - b.at)[0];
        if (!next) break;
        clock = next.at; timers = timers.filter((t) => t !== next); next.fn();
    }
    clock = until;
};
const make = (options = {}) => new TurnStatusBar({
    host, before: input, doc, name: () => 'Luna', now: () => clock, onStop: (turn) => { stopped.push(turn); return true; },
    onFocusLost: () => input.focus(),
    setTimer: (fn, ms) => { const t = { fn, at: clock + ms }; timers.push(t); return t; },
    clearTimer: (id) => { timers = timers.filter((t) => t !== id); }, ...options,
});
const shown = () => (bar.node ? [bar.title.textContent.replaceAll('\u00a0', ' '), bar.hint.textContent] : null);
beforeEach(() => {
    doc = miniDocument(); input = doc.el('input'); host = doc.el('section', {}, input); doc.body.append(host);
    clock = 1000; timers = []; stopped = []; bar = make();
});

test('it shows while she thinks, right above the chat box, and leaves when the turn ends', () => {
    assert.equal(shown(), null);
    bar.started(7);
    assert.deepEqual(shown(), ['Pensando…', 'Lo que escribas ahora esperará a que termine.']);
    assert.deepEqual(host.children, [bar.node, input]);
    assert.equal(bar.ended({ turn: 7 }), null, 'a turn that ends by itself needs no notice');
    assert.equal(shown(), null);
    assert.deepEqual(host.children, [input]);
    assert.deepEqual(timers, [], 'no clock keeps running');
});

test('a long reply says that she is still at it, what she is doing and for how long', () => {
    bar.started(7);
    advance(17000);
    assert.equal(shown()[0], 'Pensando…');
    advance(2000);
    assert.equal(shown()[0], 'Luna sigue trabajando · 0:19');
    assert.equal(bar.tool({ turn: 7, tool: 'terminal', status: 'running', detail: 'type C:/privado.txt' }), 'Usando la consola');
    advance(61000);
    assert.equal(shown()[0], 'Luna sigue trabajando · Usando la consola · 1:20');
    assert.doesNotMatch(host.textContent, /privado/, 'the command may hold private text');
    bar.tool({ turn: 7, tool: 'terminal', status: 'completed' });
    assert.equal(shown()[0], 'Luna sigue trabajando · 1:20');
    bar.replied(7);
    assert.equal(shown()[0], 'Luna está hablando');
});

test('a tool shows at once, with words the person knows', () => {
    bar.started(7);
    bar.tool({ turn: 7, tool: 'web_search', status: 'tool.started' });
    assert.equal(shown()[0], 'Buscando en la web…');
    assert.equal(toolStep('browser_click'), 'Usando el navegador');
    assert.equal(toolStep('mcp_algo_raro'), 'Usando una herramienta');
    assert.equal(toolStep('_thinking'), '');
    assert.equal(bar.tool({ turn: 3, tool: 'terminal', status: 'running' }), '', 'a late event of an ended turn');
    assert.deepEqual([0, 59999, 80000, 725000, 3723000].map(clockText), ['0:00', '0:59', '1:20', '12:05', '1:02:03']);
});

test('Detener stops the turn she is on, once, and says so in the chat', () => {
    bar.started(7);
    bar.button.focus();
    bar.button.click(); bar.button.click();
    assert.deepEqual(stopped, [7]);
    assert.equal(shown()[0], 'Deteniendo…');
    assert.equal(bar.button.getAttribute('aria-disabled'), 'true');
    assert.equal(bar.button.disabled, undefined, 'a disabled button would throw the focus away');
    assert.deepEqual(bar.ended({ turn: 7, stopped: true, replied: false, acted: false }),
        { text: 'Detuviste esta respuesta. Tu mensaje sigue en el chat.', mine: true });
    assert.equal(doc.activeElement, input, 'the focus goes back to the chat box');
    assert.equal(stoppedNotice({ acted: true }, 'Luna'),
        'Detuviste esta respuesta. Tu mensaje sigue en el chat; lo que Luna ya hizo no se deshace.');
    assert.match(stoppedNotice({ replied: true }), /^Detuviste la voz\. La respuesta completa queda en el chat\.$/);
});

test('a window that did not press it shows the notice too, without saying it aloud', () => {
    bar.started(7);
    assert.equal(bar.ended({ turn: 7, stopped: true }).mine, false);
    assert.equal(bar.ended({ turn: 6, stopped: true }), null, 'a turn this window never showed');
});

test('messages that wait are counted, and stopping one leaves the next with its own clock', () => {
    bar.started(7); bar.asked(7, '  cuéntame   la historia de Roma desde el principio, por favor ');
    bar.started(8);
    assert.equal(shown()[1], 'Un mensaje espera a que termine.');
    bar.started(9);
    assert.equal(shown()[1], '2 mensajes esperan a que termine.');
    advance(30000);
    bar.button.click();
    assert.equal(bar.ended({ turn: 7, stopped: true }).text,
        'Detuviste la respuesta a «cuéntame la historia de Roma desde el pr…». Tu mensaje sigue en el chat.');
    assert.equal(shown()[0], 'Pensando…', 'the next one starts counting now');
    bar.button.click();
    assert.deepEqual(stopped, [7], 'the second half of a double click does not stop the next message');
    advance(1000);
    bar.button.click();
    assert.deepEqual(stopped, [7, 8]);
});

test('it never says that it is stopping for ever', () => {
    bar.started(7); bar.button.click(); advance(13000);
    assert.equal(bar.node.dataset.state, 'running');
    assert.equal(shown()[1], 'Todavía no se detiene. Puedes volver a intentarlo.');
    bar.button.click();
    assert.deepEqual(stopped, [7, 7]);
    // The order did not even leave.
    bar.ended({ turn: 7 }); bar = make({ onStop: () => false }); bar.started(9); bar.button.click();
    assert.equal(shown()[0], 'Pensando…');
    assert.match(shown()[1], /Todavía no se detiene/);
});

test('a lost connection clears it and the next hello brings back only what is still open', () => {
    bar.started(7); bar.started(8);
    bar.reset();
    assert.equal(shown(), null);
    bar.reset([{ turn: 8, elapsed_ms: 62000, tool: 'terminal', replied: false }, { turn: 9, elapsed_ms: 0 }]);
    assert.deepEqual(shown(), ['Luna sigue trabajando · Usando la consola · 1:02', 'Un mensaje espera a que termine.']);
    bar.reset(undefined);  // a Core that says nothing about turns
    assert.equal(shown(), null);
    bar.reset([{ turn: 'x' }, null, 4]);
    assert.equal(shown(), null);
});

test('it works with the keyboard and is not read aloud every second', () => {
    bar.started(7);
    assert.equal(bar.node.getAttribute('role'), 'group');
    for (const node of [bar.node, ...bar.node.querySelectorAll('span,div,button')]) {
        assert.equal(node.getAttribute('aria-live'), null);
        assert.notEqual(node.getAttribute('role'), 'status');
    }
    assert.equal(bar.button.getAttribute('aria-label'), 'Detener esta respuesta');
    bar.button.focus(); bar.button.press('Enter');
    assert.deepEqual(stopped, [7]);
});

test('the name she was given is text, never markup', () => {
    bar = make({ name: () => '<b>Luna</b>' }); bar.started(7); bar.replied(7);
    assert.equal(bar.title.textContent, '<b>Luna</b> está hablando');
    assert.equal(bar.title.children.length, 0);
});

test('a message id is made with or without crypto.randomUUID and counts once', () => {
    for (const source of [globalThis.crypto, { getRandomValues: (b) => globalThis.crypto.getRandomValues(b) }, undefined]) {
        assert.match(newMessageId(source), /^[A-Za-z0-9_-]{8,64}$/);
        assert.notEqual(newMessageId(source), newMessageId(source));
    }
    const seen = new SeenMessages();
    assert.deepEqual([seen.first('a'), seen.first('a'), seen.first('b'), seen.first(undefined), seen.first('')], [true, false, true, true, true]);
    for (let i = 0; i < 500; i += 1) seen.first(`id-${i}`);
    assert.ok(seen.ids.size <= 200);
});

// ── Where it is used, run from the pages' own source ────────────────────────

const method = (file, name) => read(file).match(new RegExp(`^    (?:async )?${name}\\((?:.*\\}$|[^]*?^    \\})`, 'm'))[0];
const build = (file, names, scope = {}) => new Function(...Object.keys(scope),
    `return ({${names.map((name) => method(file, name)).join(',\n')}})`)(...Object.values(scope));

function faceChat() {
    const row = doc.el('div.chat-input-row', {}, doc.el('input#chat-input'));
    doc.body.append(doc.el('section#panel-chat', {}, row));
    const messages = [], sent = [], said = [];
    const panel = Object.assign(build('face/js/panel.js',
        ['showQuestion', 'firstSight', '_turnStatus', 'resetTurns', 'turnStarted', 'turnEnded', 'turnReplied',
            'showToolProgress', 'hideToolProgress', '_sendMessage', '_executeSlashCommand'],
        { TurnStatusBar: class extends TurnStatusBar { constructor(o) { super({ ...o, doc, setTimer: () => 1, clearTimer() {} }); } },
            newMessageId, withAttachments, MESSAGE_AUTHORS: { IRIS: 'Iris' }, document: doc }), {
        chatInput: row.children[0], _attachments: [], _seenMessages: new SeenMessages(), _reasoningEffort: 'low',
        announcer: { name: () => 'Luna', progress: (label) => said.push(label) },
        addMessage: (sender, text, emotion, options) => messages.push([sender, text, options?.announce]),
        _clearAttachments() {}, _autoResizeTextarea() {}, setBrainData() {},
        onSendMessage: (text, meta) => { sent.push({ text, id: meta.message_id }); return true; },
        onExecuteCommand: (line, meta) => { sent.push({ text: line, id: meta.message_id }); return true; },
    });
    const app = { panel, _chatHydrated: false, ...build('face/js/app.js', ['_handleMessage'],
        { window: { dispatchEvent() {} }, CustomEvent: class {}, performance: { now: () => 0 }, document: doc, buildSurfaceReadyPayload: () => ({}) }) };
    Object.assign(app, { _updateStatus() {}, _setWakeUiState() {}, async _fetchConfig() {}, _loadVisionAssistantState() {}, ws: { send: () => true } });
    Object.assign(app, { subtitles: { show() {}, hide() {} }, speechPresentation: { start() {}, end() {} } });
    return { panel, messages, sent, said, receive: (type, payload) => app._handleMessage(type, payload) };
}

function companionChat() {
    const form = doc.el('form#chat-form', {}, doc.el('input#chat-input'));
    const panel = doc.el('section#companion-chat', {}, form); doc.body.append(panel);
    const messages = [], sent = [];
    const app = Object.assign(build('face/companion/companion.js', ['_handleMessage', '_sendChat'],
        { newMessageId, shouldPlaySnapshotAnimation: () => false }), {
        chatInput: form.children[0], _seenMessages: new SeenMessages(), _chatHydrated: false,
        _turnStatus: new TurnStatusBar({ host: panel, before: form, doc, name: () => 'Luna', setTimer: () => 1, clearTimer() {} }),
        _appendChat: (sender, text, options) => messages.push([sender, text, options?.announce]),
        ws: { connected: true, send: (type, payload) => { sent.push({ text: payload.text ?? payload.line, id: payload.message_id }); return true; } },
        _showSpeech() {}, _setOperationalState() {}, _markInteraction() {}, _scheduleSpeechHide() {}, _playAnimation() {},
        _setWakeState() {}, _announceSurfaceReady() {}, _loadVisionAssistantState() {},
        speechPresentation: { start() {}, end() {} }, _lastAnimation: {},
    });
    return { messages, sent, receive: (type, payload) => app._handleMessage(type, payload),
        write: (text) => { app.chatInput.value = text; app._sendChat(); }, bar: () => app._turnStatus };
}
const face = () => { const h = faceChat(); return { ...h, bar: () => h.panel._turnBar,
    write: (text) => { h.panel.chatInput.value = text; h.panel._sendMessage(); } }; };

for (const [name, open] of [['Centro de control', face], ['Companion', companionChat]]) {
    test(`${name}: the question it wrote shows once, and the ones from other windows too`, () => {
        const page = open();
        page.write('hola');
        const [{ id }] = page.sent;
        assert.match(id, /^[A-Za-z0-9_-]{8,64}$/);
        page.receive('user_message', { message_id: id, text: 'hola', turn: 1 });
        page.receive('user_message', { message_id: 'otra-ventana', text: 'desde el móvil', turn: 2 });
        page.receive('user_message', { message_id: 'otra-ventana', text: 'desde el móvil', turn: 2 });
        assert.deepEqual(page.messages.map(([sender, text]) => [sender, text]), [['user', 'hola'], ['user', 'desde el móvil']]);
        assert.equal(page.messages[1][2], false, 'another window\'s question is not read aloud here');
    });

    test(`${name}: after reloading halfway the question and the bar are there, once`, () => {
        const page = open();
        page.receive('hello', { turns: [{ turn: 4, elapsed_ms: 5000, tool: '', replied: false }] });
        assert.equal(page.bar().title.textContent, 'Pensando…');
        const history = [{ role: 'user', content: 'antes' }, { role: 'IRIS', content: 'sí' },
            { role: 'user', content: 'larga', message_id: 'pregunta-1', turn: 4 }];
        page.receive('chat_history', { messages: history });
        page.receive('user_message', { message_id: 'pregunta-1', text: 'larga', turn: 4 });
        // The connection drops and comes back: the same history again, with a new question.
        page.receive('chat_history', { messages: [...history, { role: 'user', content: 'nueva', message_id: 'pregunta-2' }] });
        assert.deepEqual(page.messages.map(([, text]) => text), ['antes', 'sí', 'larga', 'nueva']);
        page.receive('turn_started', { turn: 5 });
        page.receive('turn_ended', { turn: 4, stopped: true });
        assert.match(page.messages.at(-1)[1], /^Detuviste la respuesta a «larga»\./, 'with another waiting it says which one');
        page.receive('turn_ended', { turn: 5 });
        assert.equal(page.bar().node, null);
    });

    test(`${name}: the bar follows Core's events, and a stopped turn says so`, () => {
        const page = open();
        page.receive('hello', {});
        page.receive('turn_started', { turn: 5 });
        page.receive('tool_progress', { turn: 5, tool: 'terminal', status: 'running', detail: 'secreto' });
        assert.equal(page.bar().title.textContent, 'Usando la consola…');
        page.receive('turn_ended', { turn: 5, stopped: true, replied: false, acted: true });
        assert.equal(page.messages.at(-1)[1], 'Detuviste esta respuesta. Tu mensaje sigue en el chat; lo que Luna ya hizo no se deshace.');
        page.receive('turn_started', { turn: 6 });
        page.receive('speech_start', { turn: 6, text: 'Listo.' });
        assert.equal(page.bar().title.textContent, 'Luna está hablando');
        page.receive('turn_ended', { turn: 6 });
        assert.equal(page.bar().node, null);
    });
}

test('what she does is said once by the announcer, and outside a turn the old chip stays', () => {
    const page = face();
    page.receive('turn_started', { turn: 5 });
    page.receive('tool_progress', { turn: 5, tool: 'terminal', status: 'running' });
    page.receive('tool_progress', { turn: 5, tool: 'terminal', status: 'completed' });
    assert.deepEqual(page.said, ['usando la consola']);
    assert.equal(doc.querySelector('.tool-progress-chip'), null);
});

test('a command keeps its own id too, and losing the connection clears the bar', () => {
    const page = face();
    page.panel._executeSlashCommand('/resumen', { available: true, name: 'resumen' });
    page.receive('user_message', { message_id: page.sent[0].id, text: '/resumen', turn: 1 });
    assert.equal(page.messages.length, 1);
    assert.match(method('face/js/panel.js', 'setRuntimeConnection'), /if \(!connected\) this\.resetTurns\(\)/);
    assert.match(read('face/companion/companion.js'), /if \(!connected\) this\._turnStatus\.reset\(\)/);
});

test('Detener goes to Core as barge_in with the turn, never as a background cancellation', () => {
    assert.match(read('face/js/app.js'), /onStopTurn = \(turn\) => this\.ws\?\.send\('barge_in', \{ turn \}\) === true/);
    assert.match(read('face/companion/companion.js'), /onStop: turn => this\.ws\?\.send\('barge_in', \{ turn \}\) === true/);
    const source = read('face/js/turn_status.js').replace(/\/\*\*[^]*?\*\//, '');
    assert.doesNotMatch(source, /background_task_cancel|onCancel/);
    for (const css of ['face/css/styles.css', 'face/companion/companion.css']) {
        assert.match(read(css), /prefers-reduced-motion: reduce\) \{ \.background-task-pulse \{ animation: none/);
    }
});

test('the last message stays in view when the bar takes room, unless the person reads further up', () => {
    let resized; const seen = [];
    class Observer { constructor(fn) { resized = fn; } observe(node) { seen.push(node); } }
    const listeners = {};
    const list = { scrollTop: 300, scrollHeight: 500, clientHeight: 200, addEventListener: (type, fn) => { listeners[type] = fn; } };
    keepLastInView(list, Observer);
    assert.deepEqual(seen, [list]);
    list.clientHeight = 120; resized(); assert.equal(list.scrollTop, 500);
    list.scrollTop = 40; listeners.scroll(); list.clientHeight = 90; resized(); assert.equal(list.scrollTop, 40);
    keepLastInView(null, Observer); keepLastInView(list, undefined); assert.equal(seen.length, 1, 'nothing to watch, nothing breaks');
});

test('in a low window the messages give up the height, never the box where the person writes', () => {
    const css = read('face/css/command_center.css');
    assert.match(css, /#panel-chat \.panel-section-body > \* \{ flex: none; \}/);
    assert.match(css, /#panel-chat \.panel-section-body > \.chat-messages \{ flex: 1 1 0; min-height: 64px; \}/);
});
