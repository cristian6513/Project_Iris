// The library's clips load by groups after the first ones (2026-12-21). A clip that is asked for
// before it is here is accepted, loads at once and takes over from what she was doing.
import test from 'node:test';
import assert from 'node:assert/strict';
import { fixture, deferred, tick, THREE } from './animation_reload_fixture.mjs';
import { AnimationDirector } from '../../face/js/animation_director.js';

// The groups wait for a quiet moment, a timer here: enough turns for one to load and the next to be asked for.
const settle = async () => { for (let i = 0; i < 4; i++) { await new Promise(resolve => setTimeout(resolve, 1)); await tick(); await tick(); } };

/** A library whose clips wait at their gate until `open(name)`. Each stands at its own x. */
function library(h, names, extra = {}, { duration = 2 } = {}) {
    const entries = {};
    names.forEach((name, index) => {
        entries[name] = h.resource(name + '.vrma');
        h.clip(entries[name].url, index, duration);
        h.gates.set(entries[name].url, deferred());
    });
    const asked = () => h.loads.map(load => load.url.split('/').pop().replace('.vrma', ''));
    const open = async (...which) => { for (const name of which) h.gates.get(entries[name].url).resolve(); await settle(); };
    const drop = async name => { h.clips.delete(entries[name].url); await open(name); };
    return { entries, asked, open, drop, snapshot: h.snapshot('one', entries, extra) };
}

async function resting(names, extra, options) {
    const h = fixture(), lib = library(h, ['idle', ...names], extra, options);
    const applied = h.idle.applyManifest(lib.snapshot);
    await settle(); await lib.open('idle'); h.advance(0.5);
    return { h, lib, applied };
}

test('the clips she rests, greets, thinks and talks with load first; the rest, three at a time', async () => {
    const h = fixture(), others = ['a', 'b', 'c', 'd', 'e'];
    const lib = library(h, [...others, 'talk', 'talk_2', 'think', 'wave', 'idle'], {
        activity_clips: { talking: { clip: 'talk' }, thinking: { clip: 'think' } }, variants: { talk: ['talk_2'] },
    });
    const applied = h.idle.applyManifest(lib.snapshot); await settle();
    assert.deepEqual(new Set(lib.asked()), new Set(['idle', 'wave', 'talk', 'talk_2', 'think']));
    // Known from the first moment, though none is here yet.
    for (const name of others) assert.equal(h.player.hasAnimation(name), true, name);
    await lib.open('idle', 'wave', 'talk', 'talk_2', 'think');
    assert.deepEqual(lib.asked().slice(5), ['a', 'b', 'c']);
    await lib.open('a', 'b'); assert.equal(lib.asked().length, 8);
    await lib.open('c'); assert.deepEqual(lib.asked().slice(8), ['d', 'e']);
    await lib.open('d', 'e');
    assert.deepEqual((await applied).failed, []);
    assert.equal(h.loads.length, 10); assert.equal(h.player.clips.size, 10); assert.deepEqual(h.player.expected(), []);
});

test('she moves with her first clip, without waiting for the library', async () => {
    const { h } = await resting(['a', 'b']);
    assert.equal(h.player.currentName, 'idle'); assert.equal(h.player.awaiting, null);
    assert.ok(h.player.current.time > 0.3);
});

test('a clip asked for before it is loaded loads at once and takes over with no jump', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'd', 'far'], {}, { duration: 4 });
    assert.equal(lib.asked().includes('far'), false);
    assert.equal(h.idle.playClipExternal('far'), true); await settle();
    assert.equal(lib.asked().at(-1), 'far');
    assert.equal(h.player.currentName, 'far'); assert.equal(h.player.awaiting, 'far');
    // Meanwhile her rest goes on: neither a T-pose nor a frozen body.
    const waiting = h.hips.position.clone(); h.advance(0.5);
    assert.notEqual(h.hips.position.x, waiting.x); assert.ok(h.hips.position.x < 0.1);
    let last = h.hips.position.clone(), step = 0;
    const measure = seconds => { for (let t = 0; t < seconds; t += 1 / 60) { h.advance(1 / 60); step = Math.max(step, h.hips.position.distanceTo(last)); last = h.hips.position.clone(); } };
    await lib.open('far'); assert.equal(h.player.awaiting, null);
    assert.ok(h.hips.position.distanceTo(last) < 1e-6, 'the pose does not change when it lands');
    measure(1);
    assert.ok(h.hips.position.x > 4.9, 'the clip owns her body'); assert.ok(step < 0.8, `a jump of ${step}`);
    assert.ok(Math.abs(h.player.current.time - 1) < 0.05, 'it plays from its beginning');
    h.advance(3.5); assert.equal(h.player.currentName, 'idle');   // and ends as any other gesture
    assert.equal(h.player.mixer._listeners.finished.length, 0);
});

test('a gesture asked for later wins over one that is still on its way', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'one', 'two']);
    h.idle.playClipExternal('one'); h.idle.playClipExternal('two'); await settle();
    await lib.open('one'); assert.equal(h.player.currentName, 'two'); assert.equal(h.player.awaiting, 'two');
    h.advance(0.5); assert.ok(h.hips.position.x < 0.2, 'the first one does not show');
    await lib.open('two'); h.advance(0.6);
    assert.ok(h.hips.position.x > 4.9); assert.equal(h.player.mixer.stats.actions.inUse, 1);
});

test('one that cannot be loaded says so, she goes back to rest and it is not offered again', async () => {
    const { h, lib, applied } = await resting(['a', 'b', 'c', 'lost'], { pose_map: { greet: 'wave' } });
    let changes = 0; const publish = h.idle._emitPosesChanged.bind(h.idle);
    h.idle._emitPosesChanged = () => { changes++; publish(); };
    h.idle.playClipExternal('lost'); const arrival = h.idle.clipArrival(); await settle();
    await lib.drop('lost');
    assert.equal(await arrival, false);
    assert.equal(h.player.currentName, 'idle'); assert.equal(h.idle._vrmaExternalClip, null); assert.equal(h.player.awaiting, null);
    assert.equal(h.idle.playClipExternal('lost'), false);
    await lib.open('a', 'b', 'c'); assert.deepEqual((await applied).failed, ['lost']);
    // The library is read every few seconds: the lost clip does not come and go from the menu.
    const before = changes, again = await h.idle.applyManifest(lib.snapshot);
    assert.deepEqual(again.failed, ['lost']); assert.ok(changes - before <= 2);
    assert.equal(h.idle._vrmaManifest.clips.lost, undefined); assert.equal(h.player.hasAnimation('lost'), false);
    h.clip(lib.entries.lost.url, 9); assert.deepEqual((await h.idle.applyManifest(lib.snapshot)).failed, []);
    assert.equal(h.idle._vrmaManifest.clips.lost, 'lost.vrma'); assert.equal(h.idle.playClipExternal('lost'), true);
});

test('a clip taken out of the library while it is on its way leaves her at rest', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'gone']);
    h.idle.playClipExternal('gone'); await settle();
    const { idle, a } = lib.entries;
    void h.idle.applyManifest(h.snapshot('two', { idle, a })); await settle();
    assert.equal(h.player.hasAnimation('gone'), false); assert.equal(h.player.currentName, 'idle');
    await lib.open('gone'); h.advance(1);
    assert.equal(h.player.currentName, 'idle'); assert.ok(h.hips.position.x < 0.2);
});

test('a newer library with the same clip keeps what was asked for', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'mine']);
    h.idle.playClipExternal('mine'); await settle();
    const next = h.idle.applyManifest(h.snapshot('two', lib.entries, { menu_poses: ['mine'] })); await settle();
    assert.equal(h.player.awaiting, 'mine');
    await lib.open('mine', 'a', 'b', 'c'); assert.deepEqual((await next).failed, []);
    h.advance(0.6); assert.equal(h.player.currentName, 'mine'); assert.ok(h.hips.position.x > 3.9);
    assert.equal(lib.asked().filter(name => name === 'mine').length, 1, 'read once');
});

test('a seat reached from another starts where the clip that joins them says', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'join']);
    h.player.play('join', { loop: false, fadeIn: 0.2 }); h.player.current.time = 1.2; await settle();
    await lib.open('join'); assert.ok(Math.abs(h.player.current.time - 1.2) < 1e-6);
});

test('an avatar taken away with clips on their way frees them and starts nothing', async () => {
    const { h, lib, applied } = await resting(['a', 'b', 'c', 'd']);
    h.idle.playClipExternal('d'); await settle();
    const player = h.player; h.idle.dispose();
    await lib.open('a', 'b', 'c', 'd'); await applied;
    assert.equal(player.clips.size, 0); assert.deepEqual(player.expected(), []); assert.equal(player.current, null);
});

test('what follows her body waits with it', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'desk_edge']);
    const lying = [];
    Object.assign(h.avatar.avatar, { setLyingHips: weight => lying.push(weight) });
    assert.equal(h.idle.trigger('desk_edge'), true);   // straight to its loop, in a line of light
    h.advance(1.5);
    assert.equal(lying.at(-1), 0);
    await lib.open('desk_edge'); h.advance(1.5);
    assert.ok(lying.at(-1) > 0.98);
});

test('the director makes the gesture another way when its clip never arrives', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'nod', 'custom_twirl']);
    const heads = [], moods = [];
    const director = new AnimationDirector({ getIdle: () => h.idle, onMood: name => moods.push(name), logger: {},
        getAvatarManager: () => ({ playAnimation: name => heads.push(name) }) });
    const arrived = director.play('custom_twirl'); await settle(); await lib.open('custom_twirl');
    assert.equal((await arrived).status, 'clip');
    const lost = director.play('nod'); await settle(); await lib.drop('nod');
    assert.equal((await lost).status.startsWith('procedural'), true);
    assert.equal(h.player.hasAnimation('nod'), false);
});

test('a gesture that replaces another on its way is not undone when the first one fails', async () => {
    const { h, lib } = await resting(['a', 'b', 'c', 'first', 'second']);
    const heads = [];
    const director = new AnimationDirector({ getIdle: () => h.idle, logger: {}, getAvatarManager: () => ({ playAnimation: name => heads.push(name) }) });
    const first = director.play('first'); await settle();
    const second = director.play('second'); await settle();
    await lib.drop('first'); await lib.open('second');
    await first; assert.equal((await second).status, 'clip');
    assert.deepEqual(heads, []); assert.equal(h.player.currentName, 'second');
});

test('asked before the library is known, it plays once the library is listed, not once it is all here', async () => {
    const h = fixture(), lib = library(h, ['idle', 'a', 'b', 'c', 'custom_twirl']);
    h.idle.refreshLibrary = () => h.idle.applyManifest(lib.snapshot);
    const director = new AnimationDirector({ getIdle: () => h.idle, logger: {} });
    const played = director.play('custom_twirl'); await settle();
    assert.equal(h.player.awaiting, 'custom_twirl'); assert.equal(lib.asked().includes('a'), false);
    await lib.open('custom_twirl'); assert.equal((await played).status, 'clip-after-reload');
    h.advance(0.6); assert.ok(h.hips.position.x > 3.9);
});
