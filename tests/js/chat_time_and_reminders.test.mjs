/**
 * The chat keeps the time each line was said, and finished scheduled tasks are told by IRIS Core.
 *
 * QA on 0.9.12 (2026-12-11): restored history showed the time the page loaded, and a reminder
 * reached nobody because only this panel, while open, announced scheduled task results. Core
 * now tells each result once (core/cron_deliveries.py); the panel only lists them.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { BRAIN_HINT, lastReply } from '../../face/js/brain_state.js';
import { SidePanel, messageTime } from '../../face/js/panel.js';

const SAID = 1_765_497_660; // seconds, as Core stores a line's time
const escapeHtml = (text) => String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const shown = (seconds) => new Date(seconds * 1000).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });

test('a stored time is read in seconds, milliseconds or ISO text; a missing or broken one is now', () => {
    assert.equal(messageTime(SAID).getTime(), SAID * 1000);
    assert.equal(messageTime(SAID * 1000).getTime(), SAID * 1000);
    assert.equal(messageTime(String(SAID)).getTime(), SAID * 1000);
    assert.equal(messageTime(`${SAID}.25`).getTime(), SAID * 1000 + 250);
    assert.equal(messageTime(new Date(SAID * 1000).toISOString()).getTime(), SAID * 1000);
    const said = new Date(SAID * 1000);
    assert.equal(messageTime(said), said);
    for (const missing of [undefined, null, 0, -5, '', '  ', 'ayer', NaN, {}, new Date('x')]) {
        const before = Date.now();
        const time = messageTime(missing).getTime();
        assert.ok(time >= before && time <= Date.now(), `now for ${String(missing)}`);
    }
});

function fakeDocument() {
    globalThis.document = { createElement: () => ({ className: '', innerHTML: '', querySelector: () => null }) };
}

function chat() {
    const lines = [];
    return {
        lines,
        messages: [],
        chatMessages: { appendChild: (div) => lines.push(div), replaceChildren: () => lines.splice(0) },
        addMessage: SidePanel.prototype.addMessage,
        _renderMessage: SidePanel.prototype._renderMessage,
        _escapeHtml: escapeHtml,
        _addRecoverAction() {},
        _scrollChat() {},
    };
}

test('a line restored from history shows the time it was said, a new one the time it arrives', () => {
    fakeDocument();
    const panel = chat();
    panel.addMessage('IRIS', '¡Hora de revisar el correo!', 'feliz', { time: SAID });
    assert.equal(panel.messages[0].time.getTime(), SAID * 1000);
    assert.match(panel.lines[0].innerHTML, new RegExp(`<span class="msg-time">${shown(SAID)}</span>`));
    const before = Date.now();
    panel.addMessage('user', 'Gracias');
    assert.ok(panel.messages[1].time.getTime() >= before);
    panel.addMessage('IRIS', 'Listo.', 'neutral', { action: 'recover-conversation' });
    assert.equal(panel.messages[2].action, 'recover-conversation');
});

test('a resumed conversation keeps each line\'s own time', () => {
    fakeDocument();
    const panel = chat();
    panel.replaceMessages = SidePanel.prototype.replaceMessages;
    panel.showLastReply = SidePanel.prototype.showLastReply;
    panel.setBrainData = (data) => { panel.brain = data; };
    panel.replaceMessages([
        { role: 'user', content: 'acuérdame en 2 minutos que tengo que revisar el correo', timestamp: SAID - 120 },
        { role: 'IRIS', content: 'Listo, te aviso.', timestamp: SAID - 118 },
        { role: 'tool', content: 'no se muestra', timestamp: SAID - 117 },
        { sender: 'IRIS', text: '¡Hora de revisar el correo!', timestamp: SAID },
    ]);
    assert.deepEqual(panel.messages.map((m) => m.time.getTime() / 1000), [SAID - 120, SAID - 118, SAID]);
    assert.match(panel.lines[2].innerHTML, new RegExp(shown(SAID)));
    assert.equal(panel.brain.text, '¡Hora de revisar el correo!', '«Estado de Iris» follows the conversation');
});

test('the history Core replays on connect passes each line\'s stored time to the chat', () => {
    const app = readFileSync(new URL('../../face/js/app.js', import.meta.url), 'utf8');
    const replay = app.match(/case 'chat_history':([^]*?)case 'chat_history_replace':/)[1];
    const added = [], brain = [];
    new Function('payload', replay.replace(/\bbreak;/g, 'return;'))
        .call({ panel: { addMessage: (...args) => added.push(args), showLastReply: (messages) => brain.push(lastReply(messages)) } },
            { messages: [{ role: 'IRIS', content: 'Hola', emotion: 'feliz', timestamp: SAID }] });
    assert.deepEqual(added, [['IRIS', 'Hola', 'feliz', { time: SAID, announce: false }]]);
    assert.deepEqual(brain, [{ text: 'Hola', emocion: 'feliz' }], '«Estado de Iris» shows it after a reload');
});

test('«Estado de Iris» shows the last answer of a restored conversation, and claims nothing without one', () => {
    assert.equal(lastReply(), null);
    assert.equal(lastReply([{ role: 'user', content: 'Hola' }, { role: 'IRIS', content: '  ' }]), null);
    assert.deepEqual(lastReply([{ role: 'IRIS', content: 'Una', emotion: 'feliz' }, { role: 'IRIS', content: 'Dos' }, { role: 'user', content: 'Gracias' }]),
        { text: 'Dos', emocion: '' });
    assert.doesNotMatch(BRAIN_HINT, /no has hablado/, 'a reload cannot know that');
});

test('the panel lists scheduled task results and never announces them: Core does, once', async () => {
    const events = [];
    const list = { innerHTML: '' };
    globalThis.window = { dispatchEvent: (event) => events.push(event) };
    globalThis.document = { getElementById: (id) => (id === 'cron-output-list' ? list : null) };
    globalThis.fetch = async (url) => {
        assert.equal(url, '/api/cron/outputs?limit=12');
        return { ok: true, status: 200, json: async () => ({ success: true, outputs: [
            { job_id: 'abc123', name: 'Revisar el correo', run_time: '2026-12-11 20:01:00', text: '¡Hora de revisar el correo!' },
        ] }) };
    };
    const panel = { _renderCronOutputs: SidePanel.prototype._renderCronOutputs, _escapeHtml: escapeHtml };
    await SidePanel.prototype._loadCronOutputs.call(panel);
    assert.match(list.innerHTML, /Revisar el correo/);
    assert.deepEqual(events, []);
    assert.equal(SidePanel.prototype._startCronOutputPolling, undefined);
    delete globalThis.fetch;
    delete globalThis.window;
});

test('no window announces scheduled task results by itself any more', () => {
    const panel = readFileSync(new URL('../../face/js/panel.js', import.meta.url), 'utf8');
    const app = readFileSync(new URL('../../face/js/app.js', import.meta.url), 'utf8');
    for (const source of [panel, app]) {
        assert.doesNotMatch(source, /IRIS:cron-delivery/);
        assert.doesNotMatch(source, /_speakCronDelivery|_startCronOutputPolling|\/api\/cron\/speak/);
    }
    assert.doesNotMatch(panel, /setItem\('IRIS\.cron\.seenOutputs'/);
    assert.match(panel, /localStorage\.removeItem\('IRIS\.cron\.seenOutputs'\)/); // the old list is cleared once
});

test('the cache keys follow every module this change touched', () => {
    const read = (file) => readFileSync(new URL(`../../face/${file}`, import.meta.url), 'utf8');
    // At least the versions this change gave them; later changes bump them further.
    const version = (source, pattern) => Number(source.match(pattern)?.[1] ?? 0);
    assert.ok(version(read('js/app.js'), /\.\/panel\.js\?v=(\d+)'/) >= 90);
    assert.ok(version(read('js/face_bootstrap.js'), /\.\/app\.js\?v=(\d+)'/) >= 477);
    assert.ok(version(read('index.html'), /face_bootstrap\.js\?v=(\d+)"/) >= 54);
    for (const file of ['js/app_notice.js', 'js/calendar_notice.js', 'js/inbox_app.js', 'js/inbox_notice.js', 'js/inbox_voice.js']) {
        assert.match(read(file), /\.\/inbox_state\.js\?v=10'/, file);
    }
});
