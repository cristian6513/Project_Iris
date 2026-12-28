// A long reply arrives in parts (core/spoken_reply.py): each one is an audio of its own.
import assert from 'node:assert/strict';
import test from 'node:test';
import { LipSyncEngine } from '../../face/js/lipsync.js';
import { TtsAudioPlayer } from '../../face/js/tts_audio_player.js';

const node = (name, log) => ({
    fftSize: 0, smoothingTimeConstant: 0,
    connect(target) { log.push([name, target.name]); }, disconnect() {}, name,
});

test('a paired phone hears every part, not only the first audio of the session', () => {
    const before = { window: globalThis.window, element: globalThis.HTMLAudioElement, stream: globalThis.MediaStream };
    const log = [];
    let sources = 0;
    globalThis.HTMLAudioElement = class {};
    globalThis.MediaStream = class {};
    globalThis.window = {
        AudioContext: class {
            constructor() { this.state = 'running'; this.destination = { name: 'speakers' }; }
            createAnalyser() { return node('analyser', log); }
            createMediaElementSource() { sources += 1; return node(`audio ${sources}`, log); }
            createMediaStreamDestination() { return { name: 'phone', stream: {} }; }
        },
    };
    try {
        const lips = new LipSyncEngine({ setMouthOpen() {}, setMouthShape() {} });
        for (const text of ['Primera parte.', 'Segunda parte.', 'Tercera.']) {
            lips.startAudioReactive(new globalThis.HTMLAudioElement(), { text });
            lips.stopAudioReactive();
        }
        assert.deepEqual(log.filter(([, to]) => to === 'phone').map(([from]) => from), ['audio 1', 'audio 2', 'audio 3']);
    } finally {
        globalThis.window = before.window;
        globalThis.HTMLAudioElement = before.element;
        globalThis.MediaStream = before.stream;
    }
});

test('the mouth takes the vowels of the part that sounds, and each part reports its own end', () => {
    const said = [];
    const reported = [];
    const audios = [];
    const player = new TtsAudioPlayer({
        getLipSync: () => ({ startAudioReactive: (_audio, { text }) => said.push(text), stopAudioReactive() {}, stop() {} }),
        onPlaybackResult: ({ playback_id: id, status }) => reported.push(`${id} ${status}`),
        audioFactory: () => { const audio = { play: async () => {}, pause() {} }; audios.push(audio); return audio; },
        urlApi: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
        logger: {},
    });
    for (const [id, text] of [['a', 'Hola.'], ['b', '¿Vienes?']]) {
        player.handle({ audio: btoa('sonido'), playback_id: id, text, visemes: [] });
        audios.at(-1).onplaying();
        audios.at(-1).onended();
    }
    assert.deepEqual(said, ['Hola.', '¿Vienes?']);
    assert.deepEqual(reported, ['a playing', 'a ended', 'b playing', 'b ended']);
});
