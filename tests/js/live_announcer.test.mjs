// What a screen reader hears: each finished reply once, from one window, without Markdown marks.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { LiveAnnouncer, spokenText } from '../../face/js/live_announcer.js';
import { miniDocument } from './mini_dom.mjs';

let doc, clock, timers, said;
const advance = (ms) => {
    const until = clock + ms;
    for (;;) {
        const next = timers.filter((t) => t.at <= until).sort((a, b) => a.at - b.at)[0];
        if (!next) break;
        clock = next.at; timers = timers.filter((t) => t !== next); next.fn(); listen();
    }
    clock = until;
};
const listen = () => { const text = doc.getElementById('iris-live-announcer')?.textContent; if (text && text !== said.at(-1)) said.push(text); };
const announcer = (options = {}) => {
    const live = new LiveAnnouncer({
        documentLike: doc, name: () => 'Iris', hostname: '127.0.0.1', now: () => clock,
        setTimer: (fn, ms) => { const t = { fn, at: clock + ms }; timers.push(t); return t; },
        clearTimer: (id) => { timers = timers.filter((t) => t !== id); }, ...options,
    });
    return live;
};
beforeEach(() => { doc = miniDocument(); clock = 0; timers = []; said = []; });

test('a finished reply is said once, in a polite region outside any panel', () => {
    const live = announcer();
    live.reply({ text: 'Hola.' }, 'room'); listen(); advance(20000);
    assert.deepEqual(said, ['Iris: Hola.']);
    const region = doc.getElementById('iris-live-announcer');
    assert.equal(region.getAttribute('aria-live'), 'polite');
    assert.equal(region.parentElement, doc.body);
    assert.equal(region.textContent, '', 'the copy goes away');
});

test('with the room and Companion open, only the window Core chose speaks', () => {
    const payload = { text: 'Hola.', announce_surface_id: 'companion' };
    assert.equal(announcer().reply(payload, 'room'), false);
    assert.equal(announcer().reply(payload, 'companion'), true);
    // Another computer or a phone has its own screen reader.
    assert.equal(announcer({ hostname: '192.168.1.20' }).reply(payload, 'phone'), true);
    // An older Core names nobody: better heard than lost.
    assert.equal(announcer().reply({ text: 'Hola.' }, 'room'), true);
});

test('waiting is only said when the reply takes a while, and what she does once per turn', () => {
    const live = announcer();
    live.awaitReply(); advance(1000); live.reply({ text: 'Rápida.' }); listen(); advance(20000);
    assert.deepEqual(said, ['Iris: Rápida.']);
    said = []; live.awaitReply(); advance(2000);
    live.progress('buscando en internet'); live.progress('buscando en internet'); advance(3000);
    live.reply({ text: 'Lenta.' }); advance(3000);
    assert.deepEqual(said, ['Iris está pensando…', 'Iris está buscando en internet…', 'Iris: Lenta.']);
});

test('a finished turn is no longer waited for, and tools outside a turn are not said', () => {
    const live = announcer();
    live.awaitReply(); live.settled(); advance(10000); live.progress('leyendo'); advance(10000);
    assert.deepEqual(said, []);
});

test('the same notice in the chat and over the avatar counts once; two messages wait their turn', () => {
    const live = announcer();
    live.notice('No pude conectar.'); live.notice('No pude conectar.'); live.notice('Otra cosa.'); listen();
    assert.deepEqual(said, ['No pude conectar.']);
    advance(2000);
    assert.deepEqual(said, ['No pude conectar.', 'Otra cosa.']);
    advance(5000); live.notice('No pude conectar.'); listen();
    assert.equal(said.length, 3, 'a later one is a new notice');
});

test('the first connection is silent; losing it and getting it back are said', () => {
    const live = announcer();
    live.connection(false); live.connection(true); listen();
    assert.deepEqual(said, []);
    live.connection(false); listen(); live.connection(false); advance(5000); live.connection(true); advance(1000);
    assert.equal(said.length, 2);
});

test('Markdown marks are not read out, and other text is left alone', () => {
    assert.equal(spokenText('# Plan\n1. **Pasear** un rato\n- Leer un *cuento*\n- Escribir `hola`'), 'Plan\n1. Pasear un rato\nLeer un cuento\nEscribir hola');
    assert.equal(spokenText('Mira [el sitio](https://ejemplo.test/a).'), 'Mira el sitio.');
    assert.equal(spokenText('```js\nlet a = 2 * 3 * 4;\n```'), 'let a = 2 * 3 * 4;');
    for (const text of ['5*3*2 = 30', 'mi_archivo_final.txt', 'a < b > c', '-3 grados']) assert.equal(spokenText(text), text);
});
