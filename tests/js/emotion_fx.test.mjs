// Her emotions in light (2026-12-08): the platform's rings, a column and particles, always at her
// body. The old aura ring (particles.js, removed 2026-12-07) sat at the room's centre and never
// followed her; these tests keep that from coming back, and keep the moments rare and optional.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const threeUrl = new URL('../../companion/node_modules/three/build/three.module.js', import.meta.url).href;
const THREE = await import(threeUrl);
const source = readFileSync(new URL('../../face/js/emotion_fx.js', import.meta.url), 'utf8')
    .replace("from 'three'", `from '${threeUrl}'`);
const { EMOTION_FX, EmotionFx, MOMENTS } = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));

const FRAME = 1 / 60;
const FLOOR = -1.185;

/** A standing avatar: humanoid bones under a root group placed at `at` (x, z). */
function person(at = [0, 0], { seated = false } = {}) {
    const group = new THREE.Group();
    group.position.set(at[0], 0, at[1]);
    const nodes = {};
    const bones = seated
        ? { head: [0, 0.31, -0.3], hips: [0, -0.5, 0], leftFoot: [-0.1, -1.07, 0.6], rightFoot: [0.1, -1.07, 0.6] }
        : { head: [0, 0.98, 0], hips: [0, -0.1, 0], leftFoot: [-0.12, -1.1, 0], rightFoot: [0.12, -1.1, 0] };
    for (const [name, position] of Object.entries(bones)) {
        nodes[name] = new THREE.Object3D();
        nodes[name].position.set(...position);
        group.add(nodes[name]);
    }
    group.updateMatrixWorld(true);
    return {
        group,
        vrm: { humanoid: { getRawBoneNode: (name) => nodes[name] ?? null } },
        moveTo(x, z) { group.position.set(x, 0, z); group.updateMatrixWorld(true); },
    };
}

function rug() {
    const mesh = new THREE.Mesh(new THREE.CircleGeometry(2.28, 16), new THREE.MeshBasicMaterial());
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set(0, FLOOR, 0);
    mesh.updateMatrixWorld(true);
    return mesh;
}

function system(options = {}) {
    const scene = new THREE.Scene();
    let avatar = options.avatar === undefined ? person() : options.avatar;
    const state = { posture: 'standing', reduced: false, quality: 'balanced', atmosphere: 'original', ...options.state };
    const theRug = options.rug === undefined ? rug() : options.rug;
    let seed = 7;
    const fx = new EmotionFx(scene, {
        getAvatar: () => avatar,
        getPosture: () => state.posture,
        reducedMotion: () => state.reduced,
        getQuality: () => state.quality,
        getRug: () => theRug,
        getAtmosphere: () => state.atmosphere,
        random: () => ((seed = (seed * 16807) % 2147483647) / 2147483647),
    });
    return {
        fx, scene, state,
        get avatar() { return avatar; },
        set avatar(next) { avatar = next; },
        run(seconds) { for (let t = 0; t < seconds - 1e-9; t += FRAME) fx.update(FRAME); },
    };
}

/** Every live particle's place in the world. */
function liveParticles(fx) {
    const m = fx.motes, out = [];
    for (let i = 0; i < m.count; i++) if (m.life[i] > 0) out.push(new THREE.Vector3(m.position[i * 3], m.position[i * 3 + 1], m.position[i * 3 + 2]));
    return out;
}

const across = (a, x, z) => Math.hypot(a.x - x, a.z - z);

test('every emotion but neutral has a moment of its own, short, with its own colour', () => {
    const names = ['feliz', 'triste', 'pensativa', 'sorprendida', 'enojada', 'avergonzada', 'cariñosa', 'emocionada',
        'confundida', 'nerviosa', 'somnolienta'];
    assert.deepEqual(Object.keys(MOMENTS).sort(), [...names].sort());
    assert.equal(MOMENTS.neutral, undefined);
    for (const name of names) {
        const spec = MOMENTS[name];
        assert.ok(spec.seconds >= 1 && spec.seconds <= 3.5, `${name} lasts ${spec.seconds} s`);
        assert.ok(spec.floor, `${name} lights the rings`);
        for (const emitter of spec.emit) assert.ok(emitter.to <= spec.seconds, `${name} stops emitting before its end`);
    }
    assert.equal(new Set(names.map((name) => MOMENTS[name].color)).size, names.length, 'no two share a colour');
});

test('a strong mood lights the platform under her feet: rings, column and particles', () => {
    const { fx, run } = system();
    fx.setMood('feliz');
    run(0.4);
    assert.equal(fx.group.visible, true);
    assert.equal(fx.floor.visible, true);
    assert.equal(fx.column.visible, true);
    assert.equal(fx.motes.points.visible, true);
    assert.ok(fx.floor.material.uniforms.uPower.value > 0.5);
    assert.ok(fx.floor.material.uniforms.uPlatform.value > 0.9, 'on the platform, its own printed rings light');
    assert.ok(Math.abs(fx.floor.position.y - (FLOOR + 0.007)) < 1e-6, 'just over the rug');
    run(MOMENTS.feliz.seconds + 2.2);
    assert.equal(fx.group.visible, false, 'then it settles to nothing');
    assert.equal(fx.floor.visible, false);
    assert.equal(fx.motes.alive, 0);
});

test('it goes where she is, and follows her as she walks', () => {
    const s = system();
    s.avatar.moveTo(-0.8, -3.4);           // by the window, off the platform
    s.fx.setMood('emocionada');
    s.run(0.3);
    const { fx } = s;
    assert.ok(across(fx.floor.position, -0.8, -3.4) < 0.01, 'the rings are drawn at her feet');
    assert.ok(fx.floor.material.uniforms.uPlatform.value < 0.05, 'not the platform\'s rings: she is not on it');
    assert.ok(across(fx.column.position, -0.8, -3.4) < 0.01, 'the column stands around her');
    for (const p of liveParticles(fx)) assert.ok(across(p, -0.8, -3.4) < 1.6, `a particle ${across(p, -0.8, -3.4).toFixed(2)} from her`);

    s.avatar.moveTo(1.2, -2.0);            // she walks on
    s.run(0.2);
    assert.ok(across(fx.floor.position, 1.2, -2.0) < 0.01, 'the rings come with her');
    assert.ok(across(fx.column.position, 1.2, -2.0) < 0.01);
});

test('nothing lights the room\'s centre while she is elsewhere', () => {
    for (const [x, z] of [[-0.8, -3.4], [3.2, 1.6], [-2.9, 1.2]]) {
        const s = system();
        s.avatar.moveTo(x, z);
        for (const mood of ['sorprendida', 'emocionada', 'feliz', 'enojada']) {
            s.fx._lastBig = -Infinity;
            s.fx._lastByMood.clear();
            s.fx.setMood(mood);
            for (let t = 0; t < 1.6; t += FRAME) {
                s.fx.update(FRAME);
                const u = s.fx.floor.material.uniforms;
                if (!s.fx.floor.visible) continue;
                assert.ok(u.uPlatform.value < 0.05, 'the platform\'s rings stay dark');
                // What the floor can light is within its disc, centred on her: the shockwave reaches
                // furthest, and it never covers the room's centre unless she is next to it.
                const disc = across(s.fx.floor.position, x, z);
                assert.ok(disc < 0.01);
                const reach = Math.max(u.uShock.value + 0.25, 1.25 * 0.74 + 0.12);
                assert.ok(Math.hypot(x, z) > reach, `${mood} at (${x}, ${z}): its floor light reaches ${reach.toFixed(2)}`);
            }
            for (const p of liveParticles(s.fx)) assert.ok(Math.hypot(p.x, p.z) > 0.6, `${mood}: a particle at the centre`);
            s.fx.setMood('neutral');
        }
    }
});

test('before an avatar has loaded nothing shows anywhere', () => {
    const s = system({ avatar: null });
    s.fx.setMood('emocionada');
    s.fx.setSpeaking(true);
    s.run(1);
    assert.equal(s.fx.active, null, 'no moment without her');
    assert.equal(s.fx.floor.visible, false);
    assert.equal(s.fx.column.visible, false);
    assert.equal(s.fx.motes.alive, 0);
});

test('a PMX without a humanoid: her root on the floor and a fixed height', () => {
    const group = new THREE.Group();
    group.position.set(2, 0, -1);
    group.updateMatrixWorld(true);
    const s = system({ avatar: { group } });
    s.fx.setMood('feliz');
    s.run(0.5);
    assert.ok(across(s.fx.floor.position, 2, -1) < 0.01);
    assert.ok(across(s.fx.column.position, 2, -1) < 0.01);
    assert.ok(s.fx.column.scale.y > 2, 'as tall as her');
});

test('seated or lying, only particles, around her body', () => {
    for (const posture of ['seated', 'lying']) {
        const s = system({ state: { posture } });
        s.avatar = person([-2.6, 1.95], { seated: true });
        s.fx.setMood('cariñosa');
        s.run(0.8);
        assert.equal(s.fx.active?.mode, 'reduced');
        assert.equal(s.fx.floor.visible, false, 'no rings on the floor under the sofa');
        assert.equal(s.fx.column.visible, false, 'no column through the furniture');
        const live = liveParticles(s.fx);
        assert.ok(live.length > 0 && live.length <= Math.ceil(12 * 0.5) + Math.ceil(10 * 0.5), 'half as many');
        for (const p of live) assert.ok(across(p, -2.6, 1.95 - 0.1) < 1.2, 'around her');
    }
    // Her body says so too: head low over her feet, whatever the pose name.
    const s = system();
    s.avatar = person([0, 0], { seated: true });
    s.fx.setMood('feliz');
    s.run(0.3);
    assert.equal(s.fx.active?.mode, 'reduced');
});

test('while she jumps in a line of light nothing starts, and the rings let go of her', () => {
    const s = system({ state: { posture: 'hidden' } });
    s.fx.setMood('feliz');
    s.run(0.5);
    assert.equal(s.fx.active, null);
    assert.equal(s.fx.floor.visible, false);
    s.state.posture = 'standing';
    s.fx.setMood('neutral');
    s.fx._lastBig = -Infinity;
    s.fx._lastByMood.clear();
    s.fx.setMood('enojada');
    s.run(0.3);
    assert.equal(s.fx.floor.visible, true);
    s.state.posture = 'hidden';
    s.run(0.4);
    assert.equal(s.fx.floor.visible, false, 'gone with her');
    assert.equal(s.fx.column.visible, false);
});

test('big moments are rare: a cooldown, and the same emotion waits longer', () => {
    const { fx, run } = system();
    fx.setMood('feliz');
    assert.equal(fx.active?.name, 'feliz');
    run(1);
    fx.setMood('sorprendida');               // 1 s later: only a soft echo
    assert.equal(fx.active?.name, 'feliz');
    assert.ok(fx.echo, 'the rings answer in the new colour');
    fx.setMood('enojada');                   // and not another echo straight away
    assert.equal(fx.echo.colour, MOMENTS.sorprendida.color);
    run(EMOTION_FX.cooldown);
    fx.setMood('enojada');                   // same mood again: nothing new
    assert.equal(fx.active, null);
    fx.setMood('triste');                    // past the cooldown, a new emotion: its moment
    assert.equal(fx.active?.name, 'triste');
    run(EMOTION_FX.cooldown + 0.5);
    fx.setMood('feliz');                     // feliz again, 14 s after its moment: an echo only
    assert.notEqual(fx.active?.name, 'feliz');
    run(EMOTION_FX.repeatAfter);
    fx.setMood('neutral');
    fx.setMood('feliz');
    assert.equal(fx.active?.name, 'feliz', 'long after, it has its moment again');
});

test('speaking breathes the rings and never fires the big moment, sentence after sentence', () => {
    const { fx, run } = system();
    fx.setMood('feliz');
    fx.setSpeaking(true);
    run(EMOTION_FX.cooldown + 3);
    assert.equal(fx.active, null);
    let starts = 0;
    for (let sentence = 0; sentence < 6; sentence++) {
        fx.setMood('feliz');                 // each speech_start repeats the reply's emotion
        fx.setSpeaking(true);
        if (fx.active) starts++;
        run(1.5);
        fx.setSpeaking(false);
        run(0.4);
    }
    assert.equal(starts, 0, 'no burst per sentence');
    fx.setSpeaking(true);
    run(0.8);
    assert.equal(fx.floor.visible, true, 'the rings glow while she speaks');
    const power = fx.floor.material.uniforms.uPower.value;
    assert.ok(power > 0.1 && power < 0.5, `a calm glow (${power.toFixed(2)})`);
    assert.equal(fx.column.visible, false, 'no column for speaking');
    fx.setSpeaking(false);
    run(5);
    assert.equal(fx.group.visible, false, 'and it fades when she stops');
});

test('«Reducir movimiento» turns it off, at once and for good', () => {
    const s = system();
    s.fx.setMood('emocionada');
    s.run(0.3);
    assert.equal(s.fx.group.visible, true);
    s.state.reduced = true;
    s.fx.update(FRAME);
    assert.equal(s.fx.mode, 'off');
    assert.equal(s.fx.group.visible, false);
    assert.equal(s.fx.motes.alive, 0);
    s.fx.setMood('neutral');
    s.fx.setMood('enojada');
    s.fx.setSpeaking(true);
    s.run(1);
    assert.equal(s.fx.group.visible, false);
    assert.equal(s.fx.active, null);
});

test('«Ahorro» keeps the rings only: no column, no particles', () => {
    const s = system({ state: { quality: 'saving' } });
    assert.equal(s.fx.mode, 'light');
    s.fx.setMood('emocionada');
    s.run(0.4);
    assert.equal(s.fx.floor.visible, true);
    assert.equal(s.fx.column.visible, false);
    assert.equal(s.fx.motes.points.visible, false);
    assert.equal(s.fx.motes.alive, 0);
    const seated = system({ state: { quality: 'saving', posture: 'seated' } });
    seated.fx.setMood('feliz');
    seated.run(0.4);
    assert.equal(seated.fx.group.visible, false, 'seated in «Ahorro»: nothing at all');
});

test('`enabled = false` (video renders) stops it at once and starts nothing', () => {
    const s = system();
    s.fx.setMood('feliz');
    s.run(0.2);
    s.fx.enabled = false;
    assert.equal(s.fx.group.visible, false);
    s.fx.setMood('enojada');
    s.fx.setSpeaking(true);
    s.run(1);
    assert.equal(s.fx.group.visible, false);
    assert.equal(s.fx.active, null);
    s.fx.enabled = true;
    s.fx.setMood('neutral');
    s.fx._lastBig = -Infinity;
    s.fx._lastByMood.clear();
    s.fx.setMood('sorprendida');
    s.run(0.2);
    assert.equal(s.fx.group.visible, true, 'on again, it works');
});

test('«Noche» softens it', () => {
    const day = system(), night = system({ state: { atmosphere: 'night' } });
    for (const s of [day, night]) { s.fx.setMood('feliz'); s.run(0.5); }
    const ratio = night.fx.floor.material.uniforms.uPower.value / day.fx.floor.material.uniforms.uPower.value;
    assert.ok(Math.abs(ratio - EMOTION_FX.nightScale) < 0.02);
});

test('the particle budget holds, however many moments and sentences', () => {
    const { fx, run } = system();
    fx.setSpeaking(true);
    for (const name of Object.keys(MOMENTS)) {
        fx._lastBig = -Infinity;
        fx._lastByMood.clear();
        fx.setMood(name);
        run(0.3);
    }
    assert.ok(fx.motes.alive <= EMOTION_FX.particles);
    assert.equal(fx.motes.position.length, EMOTION_FX.particles * 3, 'the buffers never grow');
});

test('each frame reuses its buffers: no new geometry, attribute or array while it plays', () => {
    const { fx, run } = system();
    fx.setMood('emocionada');
    run(0.1);
    const before = {
        position: fx.motes.points.geometry.attributes.position.array,
        colour: fx.motes.points.geometry.attributes.aColor.array,
        geometry: fx.motes.points.geometry,
        uniforms: fx.floor.material.uniforms.uColor.value,
    };
    run(1);
    assert.equal(fx.motes.points.geometry.attributes.position.array, before.position);
    assert.equal(fx.motes.points.geometry.attributes.aColor.array, before.colour);
    assert.equal(fx.motes.points.geometry, before.geometry);
    assert.equal(fx.floor.material.uniforms.uColor.value, before.uniforms);
});

test('at rest it draws nothing and adds no light to the frame', () => {
    const { fx, scene, run } = system();
    run(2);
    assert.equal(fx.group.visible, false);
    const drawn = [];
    scene.traverseVisible((object) => { if (object.isMesh || object.isPoints) drawn.push(object.name); });
    assert.deepEqual(drawn, []);
});

test('its shaders keep every value finite and bounded for the bloom', () => {
    const fx = system().fx;
    for (const material of [fx.floor.material, fx.column.material, fx.motes.material]) {
        const glsl = material.fragmentShader;
        assert.match(glsl, /min\(\s*colour[^;]*vec3\(3\.0\)\s*\)/, 'clamped before it adds');
        assert.doesNotMatch(glsl, /pow\(/, 'no pow of a possibly negative base');
        assert.equal(material.blending, THREE.AdditiveBlending);
        assert.equal(material.depthWrite, false);
        assert.equal(material.transparent, true);
    }
    assert.match(fx.floor.material.fragmentShader, /atan\([^)]*\+ 1e-5\)/, 'never atan(0, 0)');
    assert.ok(fx.floor.renderOrder > 12, 'drawn after the rug');
});

test('the room wires it: mood, speaking, its frame after her final pose, and its shaders at load', () => {
    const app = readFileSync(new URL('../../face/js/app.js', import.meta.url), 'utf8');
    assert.match(app, /import \{ EmotionFx \} from '\.\/emotion_fx\.js\?v=\d+';/);
    assert.match(app, /this\.emotionFx\?\.setMood\(emotion\);/);
    assert.match(app, /_setSpeakingVisuals\(speaking\) \{\s+this\.emotionFx\?\.setSpeaking\(speaking\);/);
    assert.match(app, /this\.avatarManager\.finalizeFrame\(dt\);\s+this\.emotionFx\?\.update\(dt\);/);
    assert.match(app, /this\.emotionFx\?\.prepare\(this\.renderer, this\.camera\);/);
    assert.match(app, /getRug: \(\) => this\.room\?\.objects\?\.center_circular_rug/);
    assert.match(app, /if \(this\.sceneActions\?\.teleportEffect\?\.active\) return 'hidden';/);
});
