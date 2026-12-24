import assert from 'node:assert/strict';
import test from 'node:test';
import { SLOW_FPS, SLOW_STRETCHES, STRETCH_MS, SlowRendering } from '../../face/js/slow_rendering.js';

const MINUTE = STRETCH_MS * SLOW_STRETCHES;

function watch(options = {}) {
    let told = 0, now = 1000;
    const slow = new SlowRendering({ onSlow: () => { told++; }, ...options });
    slow.frame(now);
    return { get told() { return told; },
        /** `ms` at `fps`; one frame's gap is even. */
        draw(fps, ms) { for (const end = now + ms; now < end;) slow.frame(now += 1000 / fps); },
        sleep(ms) { now += ms; slow.frame(now); } };
}

test('a minute of slow drawing is told once', () => {
    const room = watch();
    room.draw(15, MINUTE - STRETCH_MS);
    assert.equal(room.told, 0, 'not yet');
    room.draw(15, STRETCH_MS * 2);
    assert.equal(room.told, 1);
    room.draw(8, MINUTE * 3);
    assert.equal(room.told, 1);
});

test('30 and 60 FPS are not slow, nor is a 25 Hz screen', () => {
    for (const fps of [25, 30, 60, 144]) {
        assert.ok(fps > SLOW_FPS);
        const room = watch();
        room.draw(fps, MINUTE * 2);
        assert.equal(room.told, 0, `${fps} FPS`);
    }
});

test('a heavy moment, a hidden window or a PC that slept start the count again', () => {
    const recovered = watch();
    recovered.draw(12, MINUTE - STRETCH_MS * 2);
    recovered.draw(60, STRETCH_MS * 2);
    recovered.draw(12, MINUTE - STRETCH_MS * 2);
    assert.equal(recovered.told, 0);

    const slept = watch();
    slept.draw(12, MINUTE - STRETCH_MS * 2);
    slept.sleep(3_600_000);
    slept.draw(12, MINUTE - STRETCH_MS * 2);
    assert.equal(slept.told, 0);
    slept.draw(12, STRETCH_MS * 3);
    assert.equal(slept.told, 1);
});

test('it waits for a quiet moment', () => {
    let busy = true;
    const room = watch({ isBusy: () => busy });
    room.draw(12, MINUTE * 2);
    assert.equal(room.told, 0);
    busy = false;
    room.draw(12, STRETCH_MS * 2);
    assert.equal(room.told, 1);
});
