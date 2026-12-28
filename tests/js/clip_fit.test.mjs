// IRIS' clips on other bodies (clip_fit.js): fingers that bend as fingers do, hands that meet where
// the gesture asks for it, and IRIS herself left exactly as she is. The bodies here are made up.
import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, readFileSync } from 'node:fs';
import { fixture } from './animation_reload_fixture.mjs';

const threeUrl = new URL('../../companion/node_modules/three/build/three.module.js', import.meta.url).href;
const THREE = await import(threeUrl);
const face = (name) => new URL(`../../face/js/${name}`, import.meta.url);
/** A face module and the ones it imports, as data URLs: the browser's import map is not here. */
const built = new Map();
function moduleUrl(name) {
    if (!built.has(name)) {
        const text = readFileSync(face(name), 'utf8').replaceAll("from 'three'", `from '${threeUrl}'`)
            .replace(/from '\.\/(\w+\.js)[^']*'/g, (_, other) => `from '${moduleUrl(other)}'`);
        built.set(name, `data:text/javascript;base64,${Buffer.from(text).toString('base64')}`);
    }
    return built.get(name);
}
const { IRIS, bendArm, clipFitFor, contactWeight, easeInto } = await import(moduleUrl('clip_fit.js'));
const { FINGERS, frontAt, measureBody } = await import(moduleUrl('body_measure.js'));
const { GESTURE_CONTACTS } = await import(moduleUrl('gesture_contacts.js'));
const { REFERENCE } = await import(moduleUrl('arm_reach.js'));

const RAD = Math.PI / 180;
const IRIS_HIPS = new THREE.Vector3(...REFERENCE.hips);
const v = (x, y, z) => new THREE.Vector3(x, y, z);
const sidesOf = (name) => name.replace(/^left|^right/, '');

/**
 * A normalized rig with fingers and a head. `arm`, `hand` and `wide` scale those parts against
 * IRIS', `scale` is her whole size, `flip` looks the other way as a VRM 0 does, `without` are bones
 * she has not got, `bent` is how far her fingers curl at rest (degrees).
 */
function body({ arm = 1, hand = 1, wide = 1, scale = REFERENCE.scale, flip = false, hipsY = REFERENCE.hips[1], without = [], thumbAtWrist = false, bent = 0 } = {}) {
    const f = flip ? -1 : 1, unit = 1 / REFERENCE.scale;
    const parts = {
        hips: [null, [0, hipsY, 0]], spine: ['hips', REFERENCE.spine], chest: ['spine', REFERENCE.chest],
        neck: ['chest', IRIS.neck.toArray().map((x) => x * unit)], head: ['neck', IRIS.head.toArray().map((x) => x * unit)],
    };
    for (const side of ['left', 'right']) {
        const m = side === 'left' ? 1 : -1;
        const put = ([x, y, z], by = 1) => [x * m * by, y * by, z * by];
        parts[side + 'Eye'] = ['head', [0.02 * m, IRIS.eyes * unit, 0.05]];
        parts[side + 'Shoulder'] = ['chest', put(REFERENCE.shoulder, wide)];
        parts[side + 'UpperArm'] = [side + 'Shoulder', put(REFERENCE.upperArm, wide)];
        parts[side + 'LowerArm'] = [side + 'UpperArm', put(REFERENCE.lowerArm, arm)];
        parts[side + 'Hand'] = [side + 'LowerArm', put(REFERENCE.hand, arm)];
        for (const [finger, segments] of Object.entries(FINGERS)) {
            let parent = side + 'Hand';
            IRIS.fingers[finger].joints.forEach((joint, i) => {
                const place = joint.toArray().map((x) => x * unit * hand);
                // Most hands have the thumb's first bone by the wrist; IRIS' is out by the knuckles.
                if (thumbAtWrist && finger === 'Thumb' && i === 0) place.splice(0, 3, ...place.map((x) => x * 0.3));
                if (finger !== 'Thumb' && i) place.splice(0, 3, ...v(...place).applyQuaternion(curl(bent)).toArray());
                parts[side + finger + segments[i]] = [parent, put(place)];
                parent = side + finger + segments[i];
            });
        }
    }
    const scene = new THREE.Group(), bones = {};
    scene.scale.setScalar(scale);
    for (const [name, [parent, [x, y, z]]] of Object.entries(parts)) {
        if (without.includes(name)) continue;
        let above = parent;
        while (above && !bones[above]) above = parts[above][0];
        const bone = new THREE.Group();
        bone.name = `Normalized_${name}`;
        bone.position.set(x * f, y, z * f);
        (above ? bones[above] : scene).add(bone);
        bones[name] = bone;
    }
    const vrm = {
        scene, meta: { metaVersion: flip ? '0' : '1' },
        humanoid: {
            humanBones: {},
            normalizedRestPose: { hips: { position: [0, hipsY, 0] } },
            getNormalizedBoneNode: (name) => bones[name] ?? null,
        },
    };
    return { vrm, bones, flip };
}

/** A clip of IRIS' as the loader builds it for a body: `keys` is {bone: [[second, quaternion]...]}. */
function clipFor({ flip, bones }, keys, duration = 3) {
    const tracks = Object.entries(keys).filter(([bone]) => bones[bone]).map(([bone, list]) => new THREE.QuaternionKeyframeTrack(
        `Normalized_${bone}.quaternion`, list.map(([time]) => time),
        list.flatMap(([, q]) => (flip ? [-q.x, q.y, -q.z, q.w] : q.toArray()))));
    return new THREE.AnimationClip('clip', duration, tracks);
}

/** Put a body in the pose a clip has at this second, and ask where things are, in world size. */
function at({ vrm, bones, flip }, clip, time) {
    for (const bone of Object.values(bones)) bone.quaternion.identity();
    for (const track of clip.tracks) {
        bones[track.name.slice('Normalized_'.length).split('.')[0]].quaternion.fromArray(track.createInterpolant().evaluate(time));
    }
    vrm.scene.updateMatrixWorld(true);
    const f = flip ? -1 : 1;
    const turned = (p) => v(p.x * f, p.y, p.z * f);   // a VRM 0 looks the other way: as if it did not
    const world = (name, point = v(0, 0, 0)) => turned(bones[name].localToWorld(turned(point)));
    const size = vrm.scene.scale.x;
    const tip = (side, finger) => {
        const last = bones[side + finger + FINGERS[finger][2]], out = turned(last.position).normalize();
        return world(side + finger + FINGERS[finger][2], out.multiplyScalar(measureBody(vrm).sides[side].fingers[finger].tip / size));
    };
    return { world, tip };
}

const turnTo = (from, to) => new THREE.Quaternion().setFromUnitVectors(from.clone().normalize(), to.clone().normalize());
const mirrored = (q) => new THREE.Quaternion(q.x, -q.y, -q.z, q.w);
const angle = (a, b) => 2 * Math.acos(Math.min(1, Math.abs(a.dot(b)))) / RAD;
const curl = (degrees) => new THREE.Quaternion().setFromAxisAngle(v(0, 0, 1), -degrees * RAD);
/** How far a bone turns in its finger's own plane, palm side positive. */
const bendIn = (clip, bone, time) => {
    const q = new THREE.Quaternion().fromArray(clip.tracks.find((track) => track.name === `Normalized_${bone}.quaternion`).createInterpolant().evaluate(time));
    const x = v(/^right/.test(bone) ? -1 : 1, 0, 0).applyQuaternion(q);
    return Math.atan2(-x.y, Math.abs(x.x) < 1e-9 ? 0 : x.x * (/^right/.test(bone) ? -1 : 1)) / RAD;
};

/** Both arms to the front from rest and back: hands near each other by the middle of the chest. */
function handsInFront({ reach = 1 } = {}) {
    const upper = turnTo(v(1, 0, 0), v(0.25, -0.8, 0.5)), whole = turnTo(v(1, 0, 0), v(-0.62, 0.28, 0.72 * reach));
    const lower = upper.clone().invert().multiply(whole);
    const hand = new THREE.Quaternion().setFromEuler(new THREE.Euler(0.2, -0.3, 0.1));
    // Her arms hang by her sides with a little bend, as between gestures.
    const hang = turnTo(v(1, 0, 0), v(0.3, -0.95, 0)), bent = turnTo(v(1, 0, 0), v(1, 0, 0.25)), rest = new THREE.Quaternion();
    const hold = (from, q) => [[0, from], [0.4, from], [1, q], [2, q], [2.8, from], [3, from]];
    const left = { UpperArm: [hang, upper], LowerArm: [bent, lower], Hand: [rest, hand] };
    return Object.fromEntries(Object.entries(left).flatMap(([part, [from, q]]) => [
        ['left' + part, hold(from, q)], ['right' + part, hold(mirrored(from), mirrored(q))]]));
}

const OTHERS = {
    'long arms': { arm: 1.12, hand: 0.9, scale: 1.35 },
    'short arms, big hands': { arm: 0.86, hand: 1.15, scale: 1.2 },
    'wide shoulders': { wide: 1.35, hipsY: 0.95 },
    'VRM 0': { arm: 1.08, flip: true, scale: 1 },
};

test('IRIS has nothing to fit, and a body without a rig is not touched', () => {
    assert.equal(clipFitFor(body().vrm), null);
    assert.equal(clipFitFor(null), null);
    assert.equal(clipFitFor({ scene: new THREE.Group() }), null);
    assert.ok(clipFitFor(body({ scale: 1.2 }).vrm));
});

test('a clip made on another body stays as it is, and so does one of IRIS\' that asks for nothing', () => {
    const other = body({ arm: 1.2, scale: 1 }), fit = clipFitFor(other.vrm);
    const foreign = clipFor(other, { ...handsInFront(), leftIndexProximal: [[0, curl(150)]] });
    const before = foreign.tracks.slice();
    fit.fit(foreign, 'clap', v(0, 1.02, 0));
    fit.fit(foreign, 'clap', undefined);
    assert.deepEqual(foreign.tracks, before);

    const calm = clipFor(other, { ...handsInFront(), leftIndexProximal: [[0, curl(10)], [1, curl(55)]], leftThumbProximal: [[0, curl(20)]] });
    const tracks = calm.tracks.slice();
    fit.fit(calm, 'a_gesture_without_contacts', IRIS_HIPS);
    calm.tracks.forEach((track, i) => assert.equal(track, tracks[i], track.name));
});

test('easing into a limit changes nothing well under it and never passes it', () => {
    assert.equal(easeInto(0.7, 1), 0.7);
    let last = 0;
    for (let value = 0; value < 4; value += 0.05) {
        const eased = easeInto(value, 1);
        assert.ok(eased <= 1 && eased <= value + 1e-12 && eased >= last, `${value} became ${eased}`);
        last = eased;
    }
});

test('no finger joint bends further than a finger does, on either hand and either kind of VRM', () => {
    for (const flip of [false, true]) {
        const other = body({ scale: 1.1, flip });
        const keys = {};
        for (const side of ['left', 'right']) {
            for (const segment of FINGERS.Index) keys[side + 'Index' + segment] = [0, 30, 60, 90, 120, 140].map((degrees, i) => [i / 5, side === 'left' ? curl(degrees) : mirrored(curl(degrees))]);
        }
        const clip = clipFor(other, keys, 1);
        clipFitFor(other.vrm).fit(clip, 'fist', IRIS_HIPS);
        for (const side of ['left', 'right']) {
            FINGERS.Index.forEach((segment, joint) => {
                // The knuckle counts from the palm's bone, which on this hand slopes 7 degrees down to it.
                const limit = [85 + 7, 98, 68][joint], bone = side + 'Index' + segment;
                let last = -1;
                for (const [i, asked] of [0, 30, 60, 90, 120, 140].entries()) {
                    const q = clip.tracks.find((track) => track.name === `Normalized_${bone}.quaternion`).values.slice(i * 4, i * 4 + 4);
                    const bend = 2 * Math.atan2(Math.hypot(q[0], q[1], q[2]), Math.abs(q[3])) / RAD;
                    assert.ok(bend <= limit + 0.01, `${bone}: ${bend.toFixed(1)} of ${limit}`);
                    assert.ok(bend >= last - 1e-3, `${bone} opens again at ${asked}`);
                    if (asked <= limit * 0.75) assert.ok(Math.abs(bend - asked) < 0.01, `${bone}: ${asked} became ${bend.toFixed(2)}`);
                    last = bend;
                }
            });
        }
    }
});

test('a finger already bent at rest has that much less to go', () => {
    const other = body({ scale: 1.1 });
    // Her last joint hangs 30 degrees into the palm.
    other.bones.leftIndexDistal.position.copy(v(Math.cos(30 * RAD), -Math.sin(30 * RAD), 0).multiplyScalar(0.018));
    const clip = clipFor(other, { leftIndexIntermediate: [[0, curl(95)]] }, 1);
    clipFitFor(other.vrm).fit(clip, 'fist', IRIS_HIPS);
    const bend = bendIn(clip, 'leftIndexIntermediate', 0);
    assert.ok(bend + 30 <= 98.01 && bend > 50, `${bend.toFixed(1)} over her own 30`);
});

test('what the thumb\'s first bone does not take goes on to the next, up to what each one turns', () => {
    const other = body({ scale: 1.1, thumbAtWrist: true });
    const axis = v(0.3, 0.8, 0.5).normalize();
    const turn = (degrees) => new THREE.Quaternion().setFromAxisAngle(axis, degrees * RAD);
    const clip = clipFor(other, { leftThumbMetacarpal: [[0, turn(20)], [1, turn(110)]], leftThumbProximal: [[0, turn(0)], [1, turn(5)]] }, 1);
    clipFitFor(other.vrm).fit(clip, 'heart_like', IRIS_HIPS);
    const read = (bone, time) => new THREE.Quaternion().fromArray(clip.tracks.find((track) => track.name === `Normalized_${bone}.quaternion`).createInterpolant().evaluate(time));
    const turns = ['Metacarpal', 'Proximal', 'Distal'].map((segment) => angle(read('leftThumb' + segment, 1), new THREE.Quaternion()));
    [34, 52, 62].forEach((limit, i) => assert.ok(turns[i] <= limit + 0.01, `bone ${i}: ${turns[i].toFixed(1)} of ${limit}`));
    assert.ok(turns[1] > 40 && turns[2] > 20, `the rest was lost: ${turns.map((x) => x.toFixed(0))}`);
    assert.ok(angle(read('leftThumbMetacarpal', 0), turn(20)) < 0.1, 'a small turn is hers to keep');
});

test('hands that meet on IRIS meet on every body, in the size of her own hands', () => {
    const iris = body(), reference = clipFor(iris, handsInFront());
    const palm = (pose, side, hand) => pose.world(side + 'Hand', v((side === 'left' ? 0.5 : -0.5) * hand, -0.012 / REFERENCE.scale, 0));
    const hand = (one) => { const { joints, tip } = measureBody(one.vrm).sides.left.fingers.Middle; return joints[0].length() + joints[1].length() + joints[2].length() + tip; };
    const gap = (one, clip, time) => {
        const pose = at(one, clip, time), length = hand(one);
        return palm(pose, 'left', length / one.vrm.scene.scale.x).distanceTo(palm(pose, 'right', length / one.vrm.scene.scale.x)) / length;
    };
    const wanted = gap(iris, reference, 1.5);
    for (const [name, shape] of Object.entries(OTHERS)) {
        const other = body(shape), raw = clipFor(other, handsInFront()), clip = clipFor(other, handsInFront());
        clipFitFor(other.vrm).fit(clip, 'apologize', IRIS_HIPS);
        const before = gap(other, raw, 1.5), after = gap(other, clip, 1.5);
        assert.ok(Math.abs(after - wanted) < 0.06, `${name}: ${after.toFixed(2)} of a hand apart, IRIS ${wanted.toFixed(2)} (it was ${before.toFixed(2)})`);
        // Before and after the contact she moves as the clip says.
        for (const time of [0.2, 2.9]) {
            const one = at(other, raw, time).world('leftHand'), two = at(other, clip, time).world('leftHand');
            assert.ok(one.distanceTo(two) < 1e-4, `${name} at ${time} s`);
        }
        for (const side of ['left', 'right']) {
            const a = at(other, clip, 1.5).world('leftHand'), b = at(other, clip, 1.5).world('rightHand');
            assert.ok(Math.abs(a.x + b.x) < 1e-3 && Math.abs(a.y - b.y) < 1e-3, `${name}: ${side} is not the other's mirror`);
        }
    }
});

/** IRIS' hands near the middle line, `back` being where their backs look, leaning in and the fingers curled. */
function handsTogether({ lean = 14, bend = 20, back = v(1, 0, 0) } = {}) {
    const locals = [0, 1, 2, 3].map(() => new THREE.Quaternion());
    const shape = measureBody(body().vrm).sides.left;
    const top = shape.upper.clone().add(shape.shoulder), elbow = shape.lower.clone().add(top);
    const line = v(-Math.sin(lean * RAD), Math.cos(lean * RAD), 0.2).normalize();
    const up = back.clone().addScaledVector(line, -back.dot(line)).normalize();
    const turn = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(line, up, line.clone().cross(up)));
    bendArm({ top, elbow, wrist: shape.hand.clone().add(elbow), turns: locals.map((q) => q.clone()) }, v(0.05, 0.1, 0.35), turn, locals);
    const held = (q) => [0, 1.5, 3].map((time) => [time, q]);
    const keys = Object.fromEntries(['UpperArm', 'LowerArm', 'Hand'].flatMap((part, i) => [['left' + part, held(locals[i + 1])], ['right' + part, held(mirrored(locals[i + 1]))]]));
    for (const [finger, segments] of Object.entries(FINGERS)) for (const segment of segments) {
        const q = finger === 'Thumb' ? turnTo(v(1, 0, 1), v(1, -0.5, 1)) : curl(bend);
        keys['left' + finger + segment] = held(q);
        keys['right' + finger + segment] = held(mirrored(q));
    }
    return keys;
}

test('palm to palm no finger goes through the other hand, however long it is', () => {
    for (const [name, shape] of Object.entries({ ...OTHERS, 'long hands': { arm: 1.05, hand: 1.25, scale: 1.1 }, 'fingers bent at rest': { scale: 1.1, bent: 30 } })) {
        for (const pose of [{ lean: 14, bend: 0 }, { lean: 0, bend: 24 }, {}]) {
            const other = body({ ...shape, thumbAtWrist: true }), clip = clipFor(other, handsTogether(pose));
            clipFitFor(other.vrm).fit(clip, 'apologize', IRIS_HIPS);
            const now = at(other, clip, 1.5);
            for (const finger of Object.keys(FINGERS)) {
                const left = now.tip('left', finger).x, right = -now.tip('right', finger).x;
                for (const x of [left, right]) assert.ok(x > 0, `${name}, ${JSON.stringify(pose)}: ${finger} is ${(x * 100).toFixed(1)} cm from the middle line`);
            }
            // And they still touch.
            assert.ok(now.tip('left', 'Middle').x < 0.05, `${name}: the tips are ${(now.tip('left', 'Middle').x * 100).toFixed(1)} cm away`);
        }
    }
});

test('hands that only pass by each other keep their fingers and how they are turned', () => {
    const other = body(OTHERS['VRM 0']), pose = { lean: 60, bend: 20, back: v(0, 1, 0) };
    const raw = clipFor(other, handsTogether(pose)), clip = clipFor(other, handsTogether(pose));
    clipFitFor(other.vrm).fit(clip, 'apologize', IRIS_HIPS);
    const turned = (one, bone) => { at(other, one, 1.5); return other.bones[bone].getWorldQuaternion(new THREE.Quaternion()); };
    for (const bone of ['leftHand', 'rightHand', 'leftIndexDistal', 'rightThumbDistal']) assert.ok(angle(turned(raw, bone), turned(clip, bone)) < 0.5, bone);
});

test('a hand on IRIS\' face goes to the same place of another face', () => {
    const upper = turnTo(v(-1, 0, 0), v(-0.3, -0.75, 0.55)), whole = turnTo(v(-1, 0, 0), v(0.42, 0.86, 0.12));
    const rest = new THREE.Quaternion(), hold = (q) => [[0, rest], [0.7, q], [2.6, q], [3.1, rest]];
    const keys = { rightUpperArm: hold(upper), rightLowerArm: hold(upper.clone().invert().multiply(whole)), head: hold(new THREE.Quaternion().setFromEuler(new THREE.Euler(0.2, 0.3, 0.05))) };
    const spot = (one, clip) => {
        const pose = at(one, clip, 1.5), measures = measureBody(one.vrm);
        const tips = pose.tip('right', 'Index').add(pose.tip('right', 'Middle')).multiplyScalar(0.5);
        const f = one.flip ? -1 : 1, local = one.bones.head.worldToLocal(v(tips.x * f, tips.y, tips.z * f)).multiplyScalar(one.vrm.scene.scale.x);
        const height = measures.eyes - measures.chin;
        return v(local.x * f / height, (local.y - measures.chin) / height, local.z * f / measures.face);
    };
    const iris = body(), wanted = spot(iris, clipFor(iris, keys));
    // The meter of a body without skin guesses chin and face; IRIS' own are known.
    const measures = measureBody(iris.vrm), irisHeight = measures.eyes - measures.chin;
    wanted.set(wanted.x * irisHeight / (IRIS.eyes - IRIS.chin), (wanted.y * irisHeight + measures.chin - IRIS.chin) / (IRIS.eyes - IRIS.chin), wanted.z * measures.face / IRIS.face);
    for (const [name, shape] of Object.entries(OTHERS)) {
        const other = body(shape), clip = clipFor(other, keys);
        const before = spot(other, clip).distanceTo(wanted);
        clipFitFor(other.vrm).fit(clip, 'think', IRIS_HIPS);
        const after = spot(other, clip).distanceTo(wanted);
        assert.ok(after < 0.08, `${name}: ${after.toFixed(3)} of a face away (it was ${before.toFixed(3)})`);
    }
});

test('the heart closes on ordinary hands: fingertips over thumbs, both on the middle line', () => {
    const keys = handsInFront();
    for (const [name, shape] of Object.entries(OTHERS)) {
        const other = body({ ...shape, thumbAtWrist: true }), clip = clipFor(other, keys);
        clipFitFor(other.vrm).fit(clip, 'heart', IRIS_HIPS);
        const pose = at(other, clip, 1.5);
        const point = Object.fromEntries(['left', 'right'].flatMap((side) => ['Thumb', 'Index', 'Middle'].map((finger) => [side + finger, pose.tip(side, finger)])));
        const { pad } = measureBody(other.vrm).sides.left.fingers.Index;
        for (const finger of ['Index', 'Thumb']) {
            const gap = point['left' + finger].distanceTo(point['right' + finger]);
            assert.ok(gap < pad * 5, `${name}: ${finger} tips ${(gap * 100).toFixed(1)} cm apart`);
            assert.ok(point['left' + finger].x > -pad && point['right' + finger].x < pad, `${name}: the ${finger} tips cross`);
        }
        assert.ok(point.leftIndex.y - point.leftThumb.y > 0.04, `${name}: no room inside the heart`);
        const front = at(other, clip, 1.5).world('leftHand').z - at(other, clip, 1.5).world('chest').z;
        assert.ok(front > 0.1, `${name}: the hands are ${(front * 100).toFixed(1)} cm out`);
        // The two lobes: the knuckles stand higher than the tips that come down between them.
        assert.ok(pose.world('leftIndexIntermediate').y > point.leftIndex.y + 0.004, `${name}: no lobes`);
    }
});

test('contacts come and go without a step: no turn a frame does not show in the clip', () => {
    for (const [name, shape] of Object.entries(OTHERS)) {
        for (const gesture of ['apologize', 'heart', 'think', 'shy']) {
            const other = body(shape), raw = clipFor(other, handsInFront()), clip = clipFor(other, handsInFront());
            // Keys at every frame, as the real clips have them.
            for (const track of [...raw.tracks, ...clip.tracks]) {
                const read = track.createInterpolant(), times = Array.from({ length: 91 }, (_, i) => i / 30);
                track.values = Float32Array.from(times.flatMap((time) => [...read.evaluate(time)]));
                track.times = Float32Array.from(times);
            }
            clipFitFor(other.vrm).fit(clip, gesture, IRIS_HIPS);
            for (const track of clip.tracks.filter(({ name: bone }) => /Arm|Hand/.test(bone))) {
                const curve = track.createInterpolant(), base = raw.tracks.find((one) => one.name === track.name).createInterpolant();
                // After the heart IRIS brings her fists to her chin, and this made-up clip does not.
                for (let i = 1; i < (gesture === 'heart' ? 120 : 180); i += 1) {
                    const step = (from) => angle(new THREE.Quaternion().fromArray(from.evaluate((i - 1) / 60)), new THREE.Quaternion().fromArray(from.evaluate(i / 60)));
                    const extra = step(curve) - step(base);
                    assert.ok(extra < 9, `${name}, ${gesture}, ${sidesOf(track.name)}: ${extra.toFixed(1)} degrees more at ${(i / 60).toFixed(2)} s`);
                }
            }
        }
    }
});

/** A left arm by itself, as bendArm takes it. */
function lonelyArm() {
    const shape = measureBody(body({ arm: 1.1 }).vrm).sides.left;
    const rest = () => [0, 1, 2, 3].map(() => new THREE.Quaternion());
    const place = (locals) => {
        const turns = [locals[0].clone()];
        for (let i = 1; i < 4; i += 1) turns.push(turns[i - 1].clone().multiply(locals[i]));
        const top = shape.upper.clone().applyQuaternion(turns[0]).add(shape.shoulder);
        const elbow = shape.lower.clone().applyQuaternion(turns[1]).add(top);
        return { top, elbow, wrist: shape.hand.clone().applyQuaternion(turns[2]).add(elbow), turns };
    };
    return { rest, place };
}

test('with the hand by the shoulder, an elbow that is to no side goes outwards and stays there', () => {
    const { rest, place } = lonelyArm();
    const forwards = v(0.1, 0, 1).normalize();
    let last = null;
    for (let i = -10; i <= 10; i += 1) {
        const locals = rest();
        locals[1].copy(turnTo(v(1, 0, 0), forwards));
        locals[2].setFromAxisAngle(v(0, 0, 1), 178 * RAD);
        const arm = place(locals);
        // The hand crosses the line from the shoulder to the elbow: up to there the elbow is
        // under it, and past it, over.
        const target = arm.top.clone().addScaledVector(forwards, 0.125).add(v(0, i * 0.002, 0));
        bendArm(arm, target, arm.turns[3].clone(), locals);
        const now = place(locals);
        assert.ok(now.elbow.x - now.top.x > 0.08, `step ${i}: the elbow is ${((now.elbow.x - now.top.x) * 100).toFixed(1)} cm out`);
        if (last) assert.ok(angle(now.turns[1], last.turns[1]) < 8, `step ${i}: it turned ${angle(now.turns[1], last.turns[1]).toFixed(0)} degrees`);
        last = now;
    }
});

test('the elbow does not flip when the forearm folds right back', () => {
    const { rest, place } = lonelyArm();
    let last = null;
    for (let i = 0; i <= 40; i += 1) {
        // The forearm folds right back over the upper arm, past the line of the shoulder.
        const locals = rest();
        locals[1].copy(turnTo(v(1, 0, 0), v(0.75, 0.2, 0.6)));
        locals[2].setFromAxisAngle(v(0, 1, 0), -(168 + i * 0.6) * RAD);
        const arm = place(locals), hand = arm.turns[3].clone();
        const target = arm.wrist.clone().add(v(0.03, 0.05, -0.06));
        bendArm(arm, target, hand, locals);
        const now = place(locals);
        assert.ok(now.wrist.distanceTo(target) < 2e-3, `step ${i}: the hand is not there`);
        assert.ok(angle(now.turns[3], hand) < 0.05, 'the hand keeps its turn');
        if (last) [1, 2, 3].forEach((part) => assert.ok(angle(now.turns[part], last.turns[part]) < 14, `step ${i}: part ${part} turned ${angle(now.turns[part], last.turns[part]).toFixed(0)} degrees`));
        last = now;
    }
});

test('a body without shoulders, neck, thumbs or fingers still gets its clips', () => {
    const fingers = ['left', 'right'].flatMap((side) => Object.entries(FINGERS).flatMap(([finger, segments]) => segments.map((segment) => side + finger + segment)));
    for (const without of [['leftShoulder', 'rightShoulder'], ['neck'], ['leftEye', 'rightEye'], fingers.filter((name) => /Thumb/.test(name)), fingers.filter((name) => /Little|Ring/.test(name)), fingers]) {
        const other = body({ arm: 1.1, scale: 1.2, without }), fit = clipFitFor(other.vrm);
        for (const gesture of ['heart', 'apologize', 'think', 'shy', 'idea', 'wave_big_2']) {
            const clip = clipFor(other, handsInFront());
            fit.fit(clip, gesture, IRIS_HIPS);
            for (const track of clip.tracks) {
                assert.ok(track.values.every(Number.isFinite), `${gesture} without ${without[0]}: ${track.name}`);
                assert.ok(other.bones[track.name.slice('Normalized_'.length).split('.')[0]], `${track.name} is not hers`);
            }
        }
    }
    // Without arms there is nothing to read, and the clip stays.
    const armless = body({ arm: 1.1, scale: 1.2, without: ['leftHand', 'rightHand', ...fingers] }), clip = clipFor(armless, handsInFront()), tracks = clip.tracks.slice();
    clipFitFor(armless.vrm).fit(clip, 'heart', IRIS_HIPS);
    assert.deepEqual(clip.tracks, tracks);
});

test('her skin says how long her fingertips are and how far out her chest is', () => {
    const other = body({ scale: 1 }), { vrm, bones } = other;
    const raw = new Map(), copy = (bone, above) => {
        const twin = new THREE.Bone();
        twin.position.copy(bone.position);
        above.add(twin);
        raw.set(bone, twin);
        for (const child of bone.children) copy(child, twin);
    };
    const root = new THREE.Group();
    vrm.scene.add(root);
    copy(bones.hips, root);
    vrm.humanoid.humanBones = Object.fromEntries(Object.keys(bones).map((name) => [name, {}]));
    vrm.humanoid.getRawBoneNode = (name) => raw.get(bones[name]) ?? null;
    vrm.scene.updateMatrixWorld(true);
    const list = [...raw.values()], points = [], carriers = [];
    const paint = (name, ...offsets) => {
        const bone = raw.get(bones[name]), origin = bone.getWorldPosition(v(0, 0, 0));
        for (const offset of offsets) { points.push(...origin.clone().add(v(...offset)).toArray()); carriers.push(list.indexOf(bone)); }
    };
    const chest = [];
    for (let x = -0.12; x <= 0.12; x += 0.02) for (let y = -0.1; y <= 0.2; y += 0.02) chest.push([x, y, 0.13]);
    paint('chest', ...chest);
    paint('leftIndexDistal', [0, 0.005, 0], [0, -0.006, 0], [0.01, -0.006, 0], [0.01, 0.005, 0], [0.024, 0, 0], [0.02, -0.004, 0], [0.02, 0.004, 0]);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
    geometry.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(carriers.flatMap((i) => [i, 0, 0, 0]), 4));
    geometry.setAttribute('skinWeight', new THREE.Float32BufferAttribute(carriers.flatMap(() => [1, 0, 0, 0]), 4));
    const mesh = new THREE.SkinnedMesh(geometry, new THREE.MeshBasicMaterial());
    vrm.scene.add(mesh);
    vrm.scene.updateMatrixWorld(true);
    mesh.bind(new THREE.Skeleton(list));
    const measures = measureBody(vrm);
    assert.ok(Math.abs(measures.sides.left.fingers.Index.tip - 0.024) < 1e-6, `${measures.sides.left.fingers.Index.tip}`);
    assert.ok(Math.abs(measures.sides.left.fingers.Index.pad - 0.006) < 1e-6);
    assert.ok(Math.abs(frontAt(measures.front, 0.05, 0.05) - 0.13) < 1e-3, `${frontAt(measures.front, 0.05, 0.05)}`);
});

test('every contact names a clip of IRIS\' and eases in and out inside it', () => {
    const animations = new URL('../../face/animations/', import.meta.url);
    const { clips } = JSON.parse(readFileSync(new URL('manifest.json', animations), 'utf8'));
    for (const [name, contacts] of Object.entries(GESTURE_CONTACTS)) {
        assert.ok(clips[name], `${name} is not in the manifest`);
        const file = new URL(clips[name], animations);
        let duration = Infinity;
        if (existsSync(file)) {   // the clips are not in every checkout
            const bytes = readFileSync(file), gltf = JSON.parse(bytes.subarray(20, 20 + bytes.readUInt32LE(12)));
            duration = Math.max(...gltf.animations.flatMap(({ samplers }) => samplers.map(({ input }) => gltf.accessors[input].max[0])));
        }
        for (const { touch, part, hand, when } of contacts) {
            assert.ok(['hands', 'head', 'heart', 'front', 'behind'].includes(touch), `${name}: ${touch}`);
            assert.ok(['palm', 'fist', 'tips', 'index', null].includes(part), `${name}: ${part}`);
            assert.ok(['left', 'right', 'both'].includes(hand), `${name}: ${hand}`);
            const [start, there, leaves, gone] = when;
            assert.ok(start >= 0 && there - start >= 0.2 && leaves >= there && gone - leaves >= 0.25 && gone <= duration, `${name}: ${when} of ${duration} s`);
            assert.equal(contactWeight(when, start), 0);
            assert.equal(contactWeight(when, (there + leaves) / 2), 1);
            assert.equal(contactWeight(when, gone), 0);
        }
    }
});

test('the player hands every clip it loads to the avatar\'s fit, once', async () => {
    const h = fixture(), seen = [];
    h.clip('/wave.vrma', 0).restHipsPosition = 'where the clip had them';
    h.player.vrm.clipFit = { fit: (clip, name, hips) => seen.push({ clip, name, hips }) };
    await h.player.load('wave', '/wave.vrma', { revision: 'a' });
    h.player.play('wave');
    h.player.update(0.5);
    assert.equal(seen.length, 1);
    assert.equal(seen[0].clip, h.player.current.getClip(), 'the one that plays is the one fitted');
    assert.deepEqual([seen[0].name, seen[0].hips], ['wave', 'where the clip had them']);
});
