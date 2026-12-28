/**
 * IRIS' clips on other bodies. A clip stores the turns of her bones, so on another avatar the same
 * turns leave the hands somewhere else and bend the fingers past what their skin takes: her thumb's
 * first bone sits out by the knuckles and other hands have it at the wrist.
 *
 * This rewrites a clip once, when it is loaded for an avatar, so a frame costs nothing and the
 * mixer goes on blending clips as always:
 *   - fingers bend no further than a finger does, counting how bent her own are at rest;
 *   - where a gesture touches (gesture_contacts.js), the arms bend to put the hands there.
 * IRIS keeps her clips as they are, and so does any clip that was not made on her body.
 */
import * as THREE from 'three';
import { REFERENCE, isReferenceBody, softReach } from './arm_reach.js?v=3';
import { FINGERS, SIDES, frontAt, measureBody } from './body_measure.js?v=1';
import { GESTURE_CONTACTS } from './gesture_contacts.js?v=1';

const RAD = Math.PI / 180;
const vector = (x, y, z) => new THREE.Vector3(x, y, z);
const straight = (base, first, second, tip, pad) => {
    const direction = first.clone().normalize();
    return Object.freeze({ joints: [base, first, second], directions: [direction, direction, direction], tip, pad });
};

/** IRIS' own measures, as measureBody reads them off her, in world size. */
export const IRIS = Object.freeze({
    shoulder: vector(0.0356, 0.3008, 0),
    upper: vector(0.1192, -0.0289, -0.0602),
    lower: vector(0.3379, 0, 0),
    hand: vector(0.4396, 0, 0),
    neck: vector(0, 0.3008, -0.0045),
    head: vector(0, 0.1361, 0.003),
    eyes: 0.061, chin: -0.064, face: 0.159,
    fingers: Object.freeze({
        Thumb: straight(vector(0.0985, -0.0276, 0.0473), vector(0.0166, 0, 0.0166), vector(0.0125, 0, 0.0125), 0.016, 0.0106),
        Index: straight(vector(0.1308, -0.0159, 0.0254), vector(0.0254, 0, 0), vector(0.0262, 0, 0), 0.0267, 0.0123),
        Middle: straight(vector(0.1319, -0.003, -0.0007), vector(0.024, 0, 0), vector(0.0287, 0, 0), 0.0336, 0.0136),
        Ring: straight(vector(0.1257, 0.0045, -0.0267), vector(0.023, 0, 0), vector(0.0226, 0, 0), 0.0288, 0.0113),
        Little: straight(vector(0.1225, 0.0144, -0.0483), vector(0.0111, 0, 0), vector(0.0156, 0, 0), 0.0186, 0.0094),
    }),
});

// How far each joint of a finger bends, from straight (degrees): knuckle, middle joint, last joint.
const FINGER_BEND = Object.freeze([85 * RAD, 98 * RAD, 68 * RAD]);
// The thumb: how far each of its bones turns from its rest.
const THUMB_TURN = Object.freeze([34 * RAD, 52 * RAD, 62 * RAD]);
const FREE = 0.75;               // of a limit: up to here nothing changes, then it eases into it

/** `value` as it is well under the limit, and ever slower towards it. */
export function easeInto(value, limit) {
    const from = limit * FREE, room = limit - from;
    return value <= from ? value : from + room * (1 - Math.exp(-(value - from) / room));
}

const smooth = (value, from, to) => THREE.MathUtils.smoothstep(value, from, to);

/** 0 to 1: how much a contact holds at this second. */
export function contactWeight([start, there, leaves, gone], time) {
    return smooth(time, start, there) * (1 - smooth(time, leaves, gone));
}

// ── The heart for ordinary hands ──
// Each hand is a C seen from its edge: the four fingers rise from the palm and come over to the
// middle line, their last joints pointing down (the two lobes), and the thumbs meet below (the
// point). Bends are from the palm's own line, in degrees; IRIS' clip already holds the wrists so.
const HEART = Object.freeze({
    fingers: Object.freeze([50, 112, 152]),
    thumb: Object.freeze([vector(0.57, -0.82, 0.40), vector(0.10, -0.99, 0.25), vector(-0.31, -0.95, 0.12)]),
});

const CROSSING = 0.045;          // how far a hand comes out for its arm to clear the other
const SKIN = 0.7;                // of a fingertip's thickness, to the plane where two palms meet
const THROUGH = 0.012;          // how far through the other hand a finger is for all that
const THUMB_PRESS = 0.2;         // of its thickness, from the thumb's tip to the middle line: they press together

const a1 = new THREE.Vector3(), a2 = new THREE.Vector3(), a3 = new THREE.Vector3(), a4 = new THREE.Vector3();
const r1 = new THREE.Quaternion(), r2 = new THREE.Quaternion(), r3 = new THREE.Quaternion();
const ASIDE = new THREE.Vector3(1, 0, 0), OUT = new THREE.Vector3(0, 0, 1);

const turnOf = (q) => 2 * Math.acos(Math.min(1, Math.abs(q.w)));

/** `q` turned less, about its own axis, so that it stays under the limit. */
function limitTurn(q, limit) {
    const turn = turnOf(q);
    if (turn <= limit * FREE) return q;
    if (q.w < 0) q.set(-q.x, -q.y, -q.z, -q.w);
    const next = easeInto(turn, limit) / 2, scale = Math.sin(next) / Math.sin(turn / 2);
    return q.set(q.x * scale, q.y * scale, q.z * scale, Math.cos(next));
}

/** The bend of a direction in the plane a finger curls in: 0 along the palm, 90 degrees into it. */
const bendOf = (direction) => {
    const bend = Math.atan2(-direction.y, direction.x);
    return bend < -Math.PI / 2 ? bend + Math.PI * 2 : bend;   // curled past half a turn, not bent back
};

/** The turns that leave a finger straight along the palm; a thumb lies along it at rest. */
const flatTurns = (finger, { directions }) => directions.map((direction, i) => new THREE.Quaternion().setFromAxisAngle(OUT,
    finger === 'Thumb' ? 0 : bendOf(direction) - (i ? bendOf(directions[i - 1]) : 0)));

/** Where an arm is, over the trunk bone: its joints and how each is turned. */
class Arm {
    constructor(shape) {
        this.shape = shape;
        this.top = new THREE.Vector3();
        this.elbow = new THREE.Vector3();
        this.wrist = new THREE.Vector3();
        this.turns = [new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Quaternion()];
    }

    /** From the local turns of shoulder, upper arm, forearm and hand. */
    place([shoulder, upper, lower, hand]) {
        const { shape, turns } = this;
        turns[0].copy(shoulder);
        turns[1].copy(turns[0]).multiply(upper);
        turns[2].copy(turns[1]).multiply(lower);
        turns[3].copy(turns[2]).multiply(hand);
        this.top.copy(shape.upper).applyQuaternion(turns[0]).add(shape.shoulder);
        this.elbow.copy(shape.lower).applyQuaternion(turns[1]).add(this.top);
        this.wrist.copy(shape.hand).applyQuaternion(turns[2]).add(this.elbow);
    }
}

/** The tip of a finger, or its joint number `upTo`, in its hand's own frame. */
function fingerPoint(finger, turns, upTo, out) {
    out.copy(finger.joints[0]);
    r1.identity();
    for (let i = 0; i < upTo; i += 1) {
        r1.multiply(turns[i]);
        if (i === 2) out.addScaledVector(a4.copy(finger.directions[2]).applyQuaternion(r1), finger.tip);
        else out.add(a4.copy(finger.joints[i + 1]).applyQuaternion(r1));
    }
    return out;
}

const handLength = ({ fingers: { Middle } }) => Middle.joints[0].length() + Middle.joints[1].length() + Middle.joints[2].length() + Middle.tip;

const LONG = ['Index', 'Middle', 'Ring', 'Little'];
const TIPS = ['Index', 3, 'Middle', 3], KNUCKLES = ['Middle', 0, 'Middle', 2];

/** The part of a hand that touches, in the hand's own frame. */
function touchPoint(shape, part, turns, out) {
    const { fingers } = shape;
    if (part === 'palm' || !fingers.Index || !fingers.Middle) {
        return out.set(handLengthOf(shape) * 0.5, -0.012, 0);
    }
    if (part === 'index') return fingerPoint(fingers.Index, turns.Index, 3, out);
    const [one, first, two, second] = part === 'tips' ? TIPS : KNUCKLES;
    fingerPoint(fingers[one], turns[one], first, out);
    return out.add(fingerPoint(fingers[two], turns[two], second, a3)).multiplyScalar(0.5);
}

const lengths = new WeakMap();
function handLengthOf(shape) {
    let length = lengths.get(shape);
    if (length === undefined) {
        length = shape.fingers.Middle ? handLength(shape) : shape.hand.length() * 0.55;
        lengths.set(shape, length);
    }
    return length;
}

export class ClipFit {
    constructor(vrm) {
        this.vrm = vrm;
        this._body = undefined;
        this._heart = null;
    }

    /** Her measures, read the first time a clip needs them. */
    get body() {
        if (this._body === undefined) {
            try {
                this._body = measureBody(this.vrm);
            } catch (error) {
                console.warn('[clip fit] Could not measure this body; its clips stay as they are:', error);
                this._body = null;
            }
        }
        return this._body;
    }

    /**
     * Fit one of IRIS' clips to this body, in place. `restHips` is where the clip's own skeleton
     * has its hips at rest: a clip made on any other body is left alone.
     */
    fit(clip, name, restHips) {
        if (!(Math.abs(restHips?.y - REFERENCE.hips[1]) < 1e-3) || !this.body) return clip;
        try {
            this._fit(clip, name);
        } catch (error) {
            console.warn('[clip fit] This clip stays as it is:', name, error);
        }
        return clip;
    }

    _fit(clip, name) {
        const source = new Map(clip.tracks.map((track) => [track.name, track]));
        const fitted = new Map();
        for (const side of SIDES) this._bendFingers(side, source, fitted);
        const contacts = GESTURE_CONTACTS[name];
        if (contacts) this._touch(contacts, source, fitted);
        if (!fitted.size) return;
        clip.tracks = clip.tracks.map((track) => {
            const next = fitted.get(track.name) ?? track;
            fitted.delete(track.name);
            return next;
        });
        clip.tracks.push(...fitted.values());
    }

    _trackName(bone) {
        const node = this.vrm.humanoid.getNormalizedBoneNode(bone);
        return node ? `${node.name}.quaternion` : null;
    }

    /** The signs that take a stored turn to the shared left-hand form, and back. */
    _signs(side) {
        const turned = this.body.turned, mirrored = side === 'right' ? -1 : 1;
        return [turned, mirrored, turned * mirrored];
    }

    /** A bone's turn at any second, in the shared form. A bone the clip does not move is at rest. */
    _reader(bone, side, ...libraries) {
        const name = this._trackName(bone);
        const track = name && libraries.reduce((found, library) => found ?? library.get(name), undefined);
        if (!track) return (_, out) => out.identity();
        const [sx, sy, sz] = this._signs(side), curve = track.createInterpolant();
        return (time, out) => {
            const value = curve.evaluate(time);
            return out.set(value[0] * sx, value[1] * sy, value[2] * sz, value[3]).normalize();
        };
    }

    _write(fitted, bone, side, times, turns) {
        const name = this._trackName(bone);
        if (!name) return;
        const [sx, sy, sz] = this._signs(side);
        const values = new Float32Array(times.length * 4);
        turns.forEach((q, i) => {
            const flip = i && q.x * turns[i - 1].x + q.y * turns[i - 1].y + q.z * turns[i - 1].z + q.w * turns[i - 1].w < 0;
            if (flip) q.set(-q.x, -q.y, -q.z, -q.w);
            values.set([q.x * sx, q.y * sy, q.z * sz, q.w], i * 4);
        });
        fitted.set(name, new THREE.QuaternionKeyframeTrack(name, times, values));
    }

    /** Every moment at which any of these bones has a key. */
    _times(bones, ...libraries) {
        const all = new Set();
        for (const bone of bones) {
            const name = this._trackName(bone);
            const track = libraries.reduce((found, library) => found ?? library.get(name), undefined);
            for (const time of track?.times ?? []) all.add(time);
        }
        return Float32Array.from([...all].sort((a, b) => a - b));
    }

    _bendFingers(side, source, fitted) {
        for (const [finger, segments] of Object.entries(FINGERS)) {
            const shape = this.body.sides[side].fingers[finger];
            if (!shape) continue;
            const bones = segments.map((segment) => side + finger + segment);
            if (finger === 'Thumb') this._bendThumb(side, bones, source, fitted);
            else bones.forEach((bone, joint) => this._bendJoint(side, bone, joint, shape, source, fitted));
        }
    }

    /** One joint of the four long fingers: its bend, her own rest included, under the limit. */
    _bendJoint(side, bone, joint, shape, source, fitted) {
        const track = source.get(this._trackName(bone));
        if (!track) return;
        const read = this._reader(bone, side, source);
        const own = shape.directions[joint];
        const before = bendOf(joint ? shape.directions[joint - 1] : a1.copy(shape.joints[0]).normalize());
        const limit = FINGER_BEND[joint];
        let changed = false;
        const turns = Array.from(track.times, (time) => {
            const q = read(time, new THREE.Quaternion());
            const bend = bendOf(a2.copy(own).applyQuaternion(q)) - before;
            const over = bend - easeInto(bend, limit);
            if (over > 1e-4) {
                changed = true;
                q.premultiply(r2.setFromAxisAngle(OUT, over));
            }
            return q;
        });
        if (changed) this._write(fitted, bone, side, track.times, turns);
    }

    /**
     * The thumb. IRIS' first thumb bone is out by the knuckles and turns the thumb alone; other
     * hands have it at the wrist, where the same turn drags the ball of the thumb. What the first
     * bone does not take goes on to the next.
     */
    _bendThumb(side, bones, source, fitted) {
        if (!bones.some((bone) => source.has(this._trackName(bone)))) return;
        const times = this._times(bones, source);
        const readers = bones.map((bone) => this._reader(bone, side, source));
        const turns = [[], [], []];
        let changed = false;
        for (const time of times) {
            r3.identity();   // what is left from the bone before
            readers.forEach((read, i) => {
                const whole = r3.multiply(read(time, r1));
                const q = limitTurn(whole.clone(), THUMB_TURN[i]);
                turns[i].push(q);
                r3.premultiply(r2.copy(q).invert());
                if (turnOf(r3) > 1e-4) changed = true;
                else r3.identity();
            });
        }
        if (changed) bones.forEach((bone, i) => this._write(fitted, bone, side, times, turns[i]));
    }

    /** Put the hands where the gesture touches. */
    _touch(contacts, source, fitted) {
        const { body } = this;
        const armBones = (side) => ['Shoulder', 'UpperArm', 'LowerArm', 'Hand'].map((part) => side + part);
        const fingerBones = (side) => Object.entries(FINGERS).flatMap(([finger, segments]) => segments.map((segment) => side + finger + segment));
        const fingers = contacts.some(({ touch, part }) => touch === 'heart' || (touch === 'hands' && part === 'palm'));
        const times = this._times(['neck', 'head', ...SIDES.flatMap(armBones), ...(fingers ? SIDES.flatMap(fingerBones) : [])], source);
        if (!times.length) return;
        const reach = this._handsFor(source, fitted, armBones);
        for (const [i, time] of times.entries()) {
            for (const hand of reach) hand.read(time);
            for (const contact of contacts) {
                const weight = contactWeight(contact.when, time);
                if (weight <= 0) continue;
                const hands = reach.filter((hand) => contact.hand === 'both' || contact.hand === hand.side);
                if (contact.touch === 'head') for (const hand of hands) this._toHead(hand, contact.part, weight);
                else if (contact.touch === 'hands') this._together(reach, contact.part, weight);
                else if (contact.touch === 'heart') this._makeHeart(reach, weight);
                else for (const hand of hands) hand.target.z += CROSSING * weight * (contact.touch === 'behind' ? -1 : 1);
            }
            for (const hand of reach) hand.solve(i);
        }
        for (const hand of reach) {
            const bones = armBones(hand.side);
            [1, 2, 3].forEach((part) => this._write(fitted, bones[part], hand.side, times, hand.turns[part]));
            if (!fingers) continue;
            for (const [finger, segments] of Object.entries(FINGERS)) {
                if (!body.sides[hand.side].fingers[finger]) continue;
                segments.forEach((segment, i) => this._write(fitted, hand.side + finger + segment, hand.side, times, hand.fingerTurns[finger][i]));
            }
        }
    }

    _handsFor(source, fitted, armBones) {
        return SIDES.map((side) => {
            const shape = this.body.sides[side];
            const arm = armBones(side).map((bone) => this._reader(bone, side, source));
            const neck = this._reader('neck', side, source), head = this._reader('head', side, source);
            const fingers = Object.fromEntries(Object.entries(FINGERS).map(([finger, segments]) => [finger, segments.map((segment) => ({
                iris: this._reader(side + finger + segment, side, source),
                own: this._reader(side + finger + segment, side, fitted, source),
            }))]));
            const locals = [0, 1, 2, 3].map(() => new THREE.Quaternion());
            const three = () => [0, 1, 2].map(() => new THREE.Quaternion());
            const hand = {
                side, shape,
                iris: new Arm(IRIS), own: new Arm(shape),
                target: new THREE.Vector3(), turn: new THREE.Quaternion(),
                neck: new THREE.Quaternion(), head: new THREE.Quaternion(),
                irisFingers: Object.fromEntries(Object.keys(FINGERS).map((finger) => [finger, three()])),
                ownFingers: Object.fromEntries(Object.keys(FINGERS).map((finger) => [finger, three()])),
                flat: Object.fromEntries(Object.entries(shape.fingers).map(([finger, own]) => [finger, flatTurns(finger, own)])),
                turns: [null, [], [], []],
                fingerTurns: Object.fromEntries(Object.keys(FINGERS).map((finger) => [finger, [[], [], []]])),
                read(time) {
                    arm.forEach((read, i) => read(time, locals[i]));
                    hand.iris.place(locals);
                    hand.own.place(locals);
                    hand.target.copy(hand.own.wrist);
                    hand.turn.copy(hand.own.turns[3]);
                    neck(time, hand.neck);
                    head(time, hand.head).premultiply(hand.neck);
                    for (const [finger, readers] of Object.entries(fingers)) {
                        readers.forEach(({ iris, own }, i) => {
                            iris(time, hand.irisFingers[finger][i]);
                            own(time, hand.ownFingers[finger][i]);
                        });
                    }
                },
                solve(i) {
                    bendArm(hand.own, hand.target, hand.turn, locals);
                    [1, 2, 3].forEach((part) => { hand.turns[part][i] = locals[part].clone(); });
                    for (const [finger, own] of Object.entries(hand.ownFingers)) own.forEach((q, joint) => { hand.fingerTurns[finger][joint][i] = q.clone(); });
                },
            };
            return hand;
        });
    }

    /** The point of a hand that touches, over the trunk bone. */
    _spot(hand, whose, part, out) {
        const iris = whose === 'iris';
        touchPoint(iris ? IRIS : hand.shape, part, iris ? hand.irisFingers : hand.ownFingers, out);
        return out.applyQuaternion(iris ? hand.iris.turns[3] : hand.turn).add(iris ? hand.iris.wrist : hand.target);
    }

    /** Where IRIS has the hand on her face or hair, on this face. */
    _toHead(hand, part, weight) {
        const { body } = this;
        const spot = this._spot(hand, 'iris', part, a1);
        spot.sub(a2.copy(IRIS.head).applyQuaternion(hand.neck).add(IRIS.neck));
        spot.applyQuaternion(r1.copy(hand.head).invert());
        const size = (body.eyes - body.chin) / (IRIS.eyes - IRIS.chin);
        spot.set(spot.x * size, body.chin + (spot.y - IRIS.chin) * size, spot.z * (body.face / IRIS.face));
        spot.applyQuaternion(hand.head).add(a2.copy(body.head).applyQuaternion(hand.neck).add(body.neck));
        const now = this._spot(hand, 'own', part, a2);
        hand.target.addScaledVector(spot.sub(now), weight);
    }

    /** Her hands as far apart as IRIS', in the size of her own. */
    _together([left, right], part, weight) {
        const size = handLengthOf(left.shape) / handLengthOf(IRIS);
        const apart = this._spot(left, 'iris', part, new THREE.Vector3());
        const other = this._spot(right, 'iris', part, a2);
        apart.set(apart.x + other.x, apart.y - other.y, apart.z - other.z).multiplyScalar(size);
        if (part === 'palm') this._lieFlat(left, right, apart, weight);
        const mine = this._spot(left, 'own', part, new THREE.Vector3());
        const hers = this._spot(right, 'own', part, a2);
        // The right hand comes mirrored: x to the middle line for both.
        const gapX = mine.x + hers.x, gapY = mine.y - hers.y, gapZ = mine.z - hers.z;
        const move = apart.set(apart.x - gapX, apart.y - gapY, apart.z - gapZ).multiplyScalar(weight / 2);
        left.target.add(move);
        right.target.add(a3.set(move.x, -move.y, -move.z));
    }

    /**
     * Palm to palm, fingers longer than IRIS' would go through the other hand: each hand opens at
     * the wrist until it lies along the plane between them, and a finger still through straightens.
     */
    _lieFlat(left, right, apart, weight) {
        const line = (hand) => new THREE.Vector3(1, 0, 0).applyQuaternion(hand.turn);
        const lines = [line(left), line(right)];
        const middle = a1.set(lines[0].x - lines[1].x, lines[0].y + lines[1].y, lines[0].z + lines[1].z).multiplyScalar(0.5);
        const along = middle.length();
        if (along < 0.3) return;
        const aside = across(ASIDE, middle.divideScalar(along), new THREE.Vector3());
        if (aside.length() < 0.3) return;
        aside.normalize();
        const half = apart.dot(aside) / 2, slid = across(apart, aside, a2).length();
        // Not when they only pass by each other: arms that cross, or a palm that looks elsewhere.
        const asides = [aside, new THREE.Vector3(aside.x, -aside.y, -aside.z)];
        const faces = Math.min(...[left, right].map((hand, i) => a3.set(0, 1, 0).applyQuaternion(hand.turn).dot(asides[i])));
        const share = weight * smooth(along, 0.3, 0.7) * smooth(faces, 0.5, 0.8) * smooth(half, -0.02, 0) * (1 - smooth(slid, 0.06, 0.12));
        if (share > 0) [left, right].forEach((hand, i) => this._keepAside(hand, asides[i], lines[i], half, share));
    }

    /** One of those hands: `half` is how far its palm is from the plane, on the side `aside` points to. */
    _keepAside({ shape, turn, ownFingers, flat }, aside, line, half, share) {
        const palm = touchPoint(shape, 'palm', ownFingers, new THREE.Vector3()).applyQuaternion(turn);
        const reach = (finger, turns) => fingerPoint(shape.fingers[finger], turns, 3, a2).applyQuaternion(turn).sub(palm);
        const wanted = (finger) => shape.fingers[finger].pad * SKIN - half;
        across(line, aside, line).normalize();
        let opens = 0;
        for (const finger of LONG) {
            if (!shape.fingers[finger]) continue;
            const tip = reach(finger, flat[finger]), out = tip.dot(aside), up = Math.max(tip.dot(line), 1e-3);
            if (out < wanted(finger)) opens = Math.max(opens, Math.asin(Math.min(1, wanted(finger) / Math.hypot(out, up))) - Math.atan2(out, up));
        }
        if (opens) {
            r2.setFromAxisAngle(a3.crossVectors(line, aside), opens * share);
            turn.premultiply(r2);
            palm.applyQuaternion(r2);
        }
        for (const [finger, turns] of Object.entries(ownFingers)) {
            const through = shape.fingers[finger] ? wanted(finger) - reach(finger, turns).dot(aside) : 0;
            if (through <= 0) continue;
            const clip = turns.map((q) => q.clone());
            const straighten = (much) => clip.forEach((q, i) => turns[i].copy(q).slerp(flat[finger][i], much));
            let less = 0, more = 1;
            for (let i = 0; i < 10; i += 1) {
                const much = (less + more) / 2;
                straighten(much);
                if (reach(finger, turns).dot(aside) < wanted(finger)) less = much;
                else more = much;
            }
            straighten(more * share * smooth(through, 0, THROUGH));   // not all at once as it gets there
        }
    }

    /** The heart's fingers and where the wrist goes for its tips to meet, once per body. */
    _heartFor(side) {
        this._heart ??= {};
        if (this._heart[side]) return this._heart[side];
        const shape = this.body.sides[side], turns = {};
        for (const [finger, own] of Object.entries(shape.fingers)) {
            const wanted = finger === 'Thumb' ? HEART.thumb.map((direction) => direction.clone().normalize())
                : HEART.fingers.map((bend) => vector(Math.cos(bend * RAD), -Math.sin(bend * RAD), 0));
            const before = new THREE.Quaternion();
            turns[finger] = wanted.map((direction, i) => {
                const whole = new THREE.Quaternion().setFromUnitVectors(own.directions[i], direction);
                const local = before.clone().invert().multiply(whole);
                before.copy(whole);
                return local;
            });
        }
        // IRIS' wrists: fingers up and in, the palm down and in, the thumb towards her.
        const hand = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(
            vector(-0.74, 0.67, 0).normalize(), vector(0.67, 0.74, 0).normalize(), vector(0, 0, -1)));
        const { Thumb, Index, Middle } = shape.fingers;
        if (!Thumb || !Index || !Middle) return this._heart[side] = { turns, hand, wrist: null };
        const tip = (finger) => fingerPoint(shape.fingers[finger], turns[finger], 3, new THREE.Vector3());
        const thumb = tip('Thumb'), tips = tip('Index').add(tip('Middle')).multiplyScalar(0.5);
        // Roll the hand until the thumb's tip is under the fingers', both touching the middle line.
        const line = tips.clone().sub(thumb).applyQuaternion(hand);
        const apart = (Index.pad - Thumb.pad * THUMB_PRESS) / line.length();
        hand.premultiply(new THREE.Quaternion().setFromAxisAngle(OUT, Math.atan2(line.x, line.y) - Math.asin(THREE.MathUtils.clamp(apart, -0.5, 0.5))));
        const nearest = Math.min(...['Index', 'Middle', 'Ring', 'Little'].filter((finger) => turns[finger]).map((finger) => tip(finger).applyQuaternion(hand).x));
        const middle = tips.add(thumb).multiplyScalar(0.5).applyQuaternion(hand);
        const aside = Math.max(Thumb.pad * THUMB_PRESS - thumb.applyQuaternion(hand).x, Index.pad * 0.7 - nearest);
        return this._heart[side] = { turns, hand, wrist: vector(aside, -middle.y, -middle.z) };
    }

    _makeHeart([left, right], weight) {
        const { body } = this;
        // The middle of IRIS' heart, over her neck, in the size of this body's arms.
        const arms = (body.sides.left.lower.length() + body.sides.left.hand.length()) / (IRIS.lower.x + IRIS.hand.x);
        const spots = [left, right].map((hand) => this._spot(hand, 'iris', 'tips', new THREE.Vector3()));
        const x = (spots[0].x - spots[1].x) / 2 * arms;
        const y = body.neck.y + ((spots[0].y + spots[1].y) / 2 - IRIS.neck.y) * arms;
        let z = (spots[0].z + spots[1].z) / 2 * arms;
        for (const dx of [0, 0.06, 0.12]) for (const dy of [-0.08, 0, 0.06]) z = Math.max(z, frontAt(body.front, dx, y + dy) + 0.1);
        for (const hand of [left, right]) {
            const heart = this._heartFor(hand.side);
            if (!heart.wrist) continue;
            const aside = hand === left ? x : -x;
            hand.target.lerp(a1.set(heart.wrist.x + aside, heart.wrist.y + y, heart.wrist.z + z), weight);
            hand.turn.slerp(heart.hand, weight);
            for (const [finger, turns] of Object.entries(heart.turns)) turns.forEach((q, i) => hand.ownFingers[finger][i].slerp(q, weight));
        }
    }
}

/** How far a turn goes about the arm's own line. */
const twistOf = (q) => 2 * Math.atan2(q.x, q.w);

/** What a direction has across a bone. */
const across = (direction, bone, out) => out.copy(direction).addScaledVector(bone, -direction.dot(bone));

/** Bend an arm by the smallest turn that takes its wrist to `target`, its hand turned as `turn`. */
export function bendArm(arm, target, turn, locals) {
    const { top, elbow, wrist, turns } = arm;
    const first = a1.subVectors(elbow, top).length(), second = a2.subVectors(wrist, elbow).length();
    const line = new THREE.Vector3().subVectors(target, top);
    // Near a straight arm the reach is eased (arm_reach.js), but never shorter than the clip has it.
    const wanted = line.length(), held = a3.subVectors(wrist, top).length();
    const distance = THREE.MathUtils.clamp(Math.max(softReach(wanted, first + second), Math.min(wanted, held)),
        Math.abs(first - second) + 1e-4, first + second);
    const along = line.normalize();
    const reach = (first * first - second * second + distance * distance) / (2 * distance);
    const height = Math.sqrt(Math.max(0, first * first - reach * reach));
    // The elbow stays on the side the clip has it. With the hand by the shoulder it may point along
    // the line instead of to a side: what it lacks to be on one goes outwards, as a person's does.
    const side = across(a3.subVectors(elbow, top), along, new THREE.Vector3());
    const lacks = height - side.length();
    if (lacks > 0) side.addScaledVector(across(ASIDE, along, a3), lacks * 2);
    side.normalize();
    const nextElbow = along.clone().multiplyScalar(reach).addScaledVector(side, height).add(top);
    const nextWrist = along.multiplyScalar(distance).add(top);
    const bone = new THREE.Vector3().subVectors(elbow, top).normalize(), nextBone = new THREE.Vector3().subVectors(nextElbow, top).normalize();
    const forearm = new THREE.Vector3().subVectors(wrist, elbow).normalize(), nextForearm = new THREE.Vector3().subVectors(nextWrist, nextElbow).normalize();
    const upperTurn = new THREE.Quaternion().setFromUnitVectors(bone, nextBone);
    // An elbow is a hinge: the upper arm rolls until the forearm bends to the side it does in the
    // clip. Folded right back it is on no side, and then it counts as bending forwards.
    const bends = across(forearm, bone, new THREE.Vector3()), nextBends = across(nextForearm, nextBone, new THREE.Vector3());
    const missing = nextBends.length() - bends.length();
    if (missing > 0) bends.addScaledVector(across(a1.copy(OUT).applyQuaternion(turns[1]), bone, a2), missing * 2);
    bends.applyQuaternion(upperTurn);
    const roll = Math.atan2(a1.crossVectors(bends, nextBends).dot(nextBone), bends.dot(nextBends));
    upperTurn.premultiply(r1.setFromAxisAngle(nextBone, roll * smooth(nextBends.length(), 0.05, 0.3)));
    const upper = upperTurn.clone().multiply(turns[1]);
    const lower = upperTurn.clone().multiply(turns[2]);
    lower.premultiply(r2.setFromUnitVectors(forearm.applyQuaternion(upperTurn), nextForearm));
    // What the hand turns about the forearm that it did not in the clip is shared between the two,
    // as the bones of a forearm do, so the skin does not wring at the wrist.
    const twist = twistOf(r1.copy(lower).invert().multiply(turn)) - twistOf(locals[3]);
    lower.multiply(r2.setFromAxisAngle(ASIDE, Math.atan2(Math.sin(twist), Math.cos(twist)) / 2));
    locals[1].copy(turns[0]).invert().multiply(upper);
    locals[2].copy(upper).invert().multiply(lower);
    locals[3].copy(lower).invert().multiply(turn);
}

/** What fits IRIS' clips to this avatar, or null for IRIS herself. */
export function clipFitFor(vrm) {
    return !vrm?.humanoid || isReferenceBody(vrm) ? null : new ClipFit(vrm);
}
