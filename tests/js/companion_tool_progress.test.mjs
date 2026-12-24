import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Exercise the real event handler without booting WebGL, sensors or Core.
const source = readFileSync(new URL('../../face/companion/companion.js', import.meta.url), 'utf8');
const block = source.match(/^    _handleMessage\([^]*?^    \}/m)?.[0];
assert.ok(block);
const handle = new Function(`return ({${block.trim()}})._handleMessage;`)();

/** The chat's «Pensando…» bar (turn_status.js), which keeps what it was told. */
const statusBar = (told = []) => ({
    told, started: turn => told.push(['started', turn]), tool: payload => told.push(['tool', payload.turn]),
    replied: turn => told.push(['replied', turn]), ended: payload => { told.push(['ended', payload.turn]); return ''; },
});

for (const status of ['running', 'completed', 'failed']) {
    test(`tool ${status} updates the header without impersonating a spoken reply`, () => {
        const headers = [], bubbles = [], chat = [];
        const app = {
            _turnStatus: statusBar(),
            _setOperationalState: state => headers.push(state),
            _showSpeech: text => bubbles.push(text),
            _appendChat: (...message) => chat.push(message),
        };
        handle.call(app, 'tool_progress', {
            tool: 'terminal', status,
            label: 'python -c "from datetime import datetime"',
            detail: 'private/path command arguments',
        });
        assert.deepEqual(headers, ['tool']);
        assert.deepEqual(bubbles, []);
        assert.deepEqual(chat, []);
    });
}

test('a normal subtitle still reaches the speech bubble after tool progress', () => {
    const bubbles = [];
    const app = { _turnStatus: statusBar(), _setOperationalState() {}, _showSpeech: text => bubbles.push(text) };
    handle.call(app, 'tool_progress', { tool: 'unknown-extension', detail: 'internal preview' });
    handle.call(app, 'subtitle', { text: 'Hola, aquí tienes la respuesta.' });
    assert.deepEqual(bubbles, ['Hola, aquí tienes la respuesta.']);
});

test('turns reach the routines by number, and the end of speech closes none', () => {
    const seen = [];
    const routines = {
        turnStarted: turn => seen.push(['started', turn]),
        toolRunning: turn => seen.push(['tool', turn]),
        turnEnded: turn => seen.push(['ended', turn]),
    };
    const bar = statusBar();
    const app = { routines, _turnStatus: bar, _setOperationalState() {}, speechPresentation: { end() {} }, _hideSpeech() {}, _scheduleSpeechHide() {} };
    handle.call(app, 'turn_started', { turn: 7 });
    handle.call(app, 'tool_progress', { turn: 7 });
    handle.call(app, 'speech_end', {});
    clearTimeout(app._bubbleTimer);
    handle.call(app, 'turn_ended', { turn: 7 });
    assert.deepEqual(seen, [['started', 7], ['tool', 7], ['ended', 7]]);
    assert.deepEqual(bar.told, seen, 'the bar of the chat follows the same turn');
});

test('a reply that could not be spoken says so', () => {
    const shown = [];
    handle.call({ _showError: message => shown.push(message) }, 'voice_unavailable', { message: 'Iris no pudo hablar.' });
    assert.deepEqual(shown, ['Iris no pudo hablar.']);
});

test('an AI service that fails is told once in the chat, however many times the engine tries again', () => {
    const chat = [];
    const app = { _turnStatus: statusBar(), _setOperationalState() {}, _appendChat: (...message) => chat.push(message) };
    const message = 'Tu servicio de IA está fallando. Lo estoy intentando otra vez.';
    for (let attempt = 0; attempt < 5; attempt += 1) handle.call(app, 'ai_retry', { turn: 3, message });
    assert.deepEqual(chat, [['system', message, { announce: true }]]);
    handle.call(app, 'ai_retry', { turn: 4, message });
    assert.equal(chat.length, 2);
});
