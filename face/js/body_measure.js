/**
 * What clip_fit.js needs to know of a body, read once per avatar: the proportions of her arms and
 * fingers, how long and thick her fingertips are, where her chin, eyes and face are, and how far
 * her chest and clothes stand out in front.
 *
 * Everything comes in world size and in one shared form, looking down +Z with her left at +X: a
 * VRM 0 looks the other way in its own space and is turned here. Each side is given as if it were
 * the left one (the right side mirrored), so there is only one hand to reason about.
 */
import * as THREE from 'three';

export const FINGERS = Object.freeze({
    Thumb: Object.freeze(['Metacarpal', 'Proximal', 'Distal']),
    Index: Object.freeze(['Proximal', 'Intermediate', 'Distal']),
    Middle: Object.freeze(['Proximal', 'Intermediate', 'Distal']),
    Ring: Object.freeze(['Proximal', 'Intermediate', 'Distal']),
    Little: Object.freeze(['Proximal', 'Intermediate', 'Distal']),
});
export const SIDES = Object.freeze(['left', 'right']);

// The front of the trunk as a height map: how far out it is, by |x| and height over the chest bone.
export const FRONT = Object.freeze({ step: 0.03, columns: 9, rows: 26, low: -0.45 });
// Clothes on their own bones count as trunk only this close to it: a prop floating in front of her
// (a PMX's ring at half a metre) is not her chest.
const LOOSE_CLOTH = 0.08;
const HAND_PART = /^(left|right)(Thumb|Index|Middle|Ring|Little)(\w+)$/;
const TRUNK_PART = /^(hips|spine|chest|upperChest)$/;

const vertex = new THREE.Vector3();

/** Rest offsets of the normalized rig, in world size and turned to look down +Z. */
function readRig(vrm) {
    const humanoid = vrm.humanoid, size = vrm.scene?.scale?.x ?? 1;
    const turned = String(vrm.meta?.metaVersion) === '0' ? -1 : 1;
    const node = (name) => humanoid.getNormalizedBoneNode(name);
    const offset = (name, mirror = 1) => {
        const { x, y, z } = node(name).position;
        return new THREE.Vector3(x * turned * mirror * size, y * size, z * turned * size);
    };
    /** From one bone to another further down the chain, whatever is in between. */
    const between = (from, to, mirror = 1) => {
        const sum = new THREE.Vector3(), top = node(from);
        for (let bone = node(to); bone && bone !== top; bone = bone.parent) {
            sum.x += bone.position.x * turned * mirror * size;
            sum.y += bone.position.y * size;
            sum.z += bone.position.z * turned * size;
        }
        return sum;
    };
    const sides = {};
    for (const side of SIDES) {
        const mirror = side === 'left' ? 1 : -1;
        for (const part of ['UpperArm', 'LowerArm', 'Hand']) if (!node(side + part)) return null;
        const arm = sides[side] = {
            // A rig without shoulders hangs the arm straight from the chest.
            shoulder: node(side + 'Shoulder') ? offset(side + 'Shoulder', mirror) : new THREE.Vector3(),
            upper: offset(side + 'UpperArm', mirror),
            lower: offset(side + 'LowerArm', mirror),
            hand: offset(side + 'Hand', mirror),
            fingers: {},
        };
        for (const [finger, segments] of Object.entries(FINGERS)) {
            if (!segments.every((segment) => node(side + finger + segment))) continue;
            const joints = segments.map((segment) => offset(side + finger + segment, mirror));
            const directions = [joints[1].clone().normalize(), joints[2].clone().normalize(), joints[2].clone().normalize()];
            // The fingertip has no bone: nearly as long as the segment before, unless the skin says.
            arm.fingers[finger] = { joints, directions, tip: joints[2].length() * 0.9, pad: 0.007 };
        }
    }
    if (!node('head') || !node('hips')) return null;
    const holds = node('leftShoulder')?.parent ?? node('leftUpperArm').parent;   // chest or upper chest
    const trunk = ['upperChest', 'chest', 'spine'].find((name) => node(name) === holds) ?? 'chest';
    if (!node(trunk)) return null;
    const eye = node('leftEye') ? between('head', 'leftEye') : null;
    return {
        turned, size, trunk, sides, eye,
        neck: node('neck') ? between(trunk, 'neck') : new THREE.Vector3(),
        head: between(node('neck') ? 'neck' : trunk, 'head'),
        rise: between('hips', trunk).y,
        between,
    };
}

/** Skinned vertices with the human bone that carries them, handed to `each` in that bone's own frame. */
function eachVertex(vrm, wanted, each) {
    const humanoid = vrm.humanoid;
    // The raw bones take the normalized pose as it is now, so the two agree whatever she is doing.
    humanoid.update?.();
    vrm.scene.updateWorldMatrix(true, true);
    const human = new Map();
    for (const name of Object.keys(humanoid.humanBones ?? {})) {
        const bone = humanoid.getRawBoneNode?.(name);
        if (bone) human.set(bone, name);
    }
    const inverse = new Map();
    vrm.scene.traverse((mesh) => {
        const { skinIndex, skinWeight, position } = mesh.geometry?.attributes ?? {};
        if (!mesh.isSkinnedMesh || !mesh.visible || !skinIndex || !skinWeight || !position) return;
        const carriers = mesh.skeleton.bones.map((bone, index) => {
            let owner = bone, away = 0;
            while (owner && !human.has(owner)) { owner = owner.parent; away += 1; }
            const name = human.get(owner);
            if (!name || !wanted(name, away)) return null;
            if (!inverse.has(name)) inverse.set(name, humanoid.getNormalizedBoneNode(name).matrixWorld.clone().invert());
            const matrix = new THREE.Matrix4().multiplyMatrices(inverse.get(name), bone.matrixWorld)
                .multiply(mesh.skeleton.boneInverses[index]).multiply(mesh.bindMatrix);
            return { name, away, matrix };
        });
        if (!carriers.some(Boolean)) return;
        for (let i = 0; i < position.count; i += 1) {
            let most = 0, slot = 0;
            for (let j = 0; j < 4; j += 1) {
                const weight = skinWeight.getComponent(i, j);
                if (weight > most) { most = weight; slot = j; }
            }
            const carrier = most > 0 ? carriers[skinIndex.getComponent(i, slot)] : null;
            if (carrier) each(carrier.name, carrier.away, vertex.fromBufferAttribute(position, i).applyMatrix4(carrier.matrix));
        }
    });
}

/** How long and thick the fingertips are: the skin past the last joint. */
function readFingertips(rig, tips) {
    for (const side of SIDES) {
        for (const [finger, shape] of Object.entries(rig.sides[side].fingers)) {
            const read = tips.get(side + finger);
            if (!read || read.count < 6) continue;
            const before = shape.joints[2].length();
            shape.tip = THREE.MathUtils.clamp(read.length, before * 0.4, before * 2);
            shape.pad = THREE.MathUtils.clamp(read.under, before * 0.12, before * 0.6);
        }
    }
}

/** The front of the trunk, without holes: a cell with nothing in it takes its neighbours' depth. */
function closeFront(map) {
    const { columns, rows } = FRONT;
    for (let pass = 0; pass < rows && map.some((value) => value === -Infinity); pass += 1) {
        const before = map.slice();
        for (let i = 0; i < map.length; i += 1) {
            if (before[i] !== -Infinity) continue;
            const column = i % columns, row = (i - column) / columns;
            for (const [c, r] of [[column, row - 1], [column, row + 1], [column - 1, row], [column + 1, row]]) {
                if (c < 0 || c >= columns || r < 0 || r >= rows) continue;
                map[i] = Math.max(map[i], before[r * columns + c]);
            }
        }
    }
    return map.map((value) => (value === -Infinity ? 0 : value));
}

/** Her measures, or null for a body this cannot read. */
export function measureBody(vrm) {
    if (!vrm?.humanoid?.getNormalizedBoneNode || !vrm.scene) return null;
    const rig = readRig(vrm);
    if (!rig) return null;
    const { size, turned } = rig;
    const { step, columns, rows, low } = FRONT;
    const skin = new Float32Array(columns * rows).fill(-Infinity);
    const cloth = skin.slice();
    const lift = {};   // from the trunk bone down to the hips, where each part starts
    for (const name of ['hips', 'spine', 'chest', 'upperChest']) {
        if (!vrm.humanoid.getNormalizedBoneNode(name)) continue;
        const down = rig.between('hips', name), top = rig.between('hips', rig.trunk);
        lift[name] = down.sub(top);
    }
    const tips = new Map();
    const face = [];
    const wanted = (name, away) => (TRUNK_PART.test(name) ? away <= 2 : away === 0 && (name === 'head' || /Distal$/.test(name)));
    eachVertex(vrm, wanted, (name, away, point) => {
        const x = point.x * turned * size, y = point.y * size, z = point.z * turned * size;
        if (name === 'head') {
            if (Math.abs(x) < 0.02 && z > 0) face.push(y, z);
            return;
        }
        const part = HAND_PART.exec(name);
        if (part) {
            const shape = rig.sides[part[1]].fingers[part[2]];
            if (!shape) return;
            const direction = shape.directions[2], own = part[1] === 'left' ? x : -x;
            const key = part[1] + part[2];
            const read = tips.get(key) ?? { count: 0, length: 0, under: 0 };
            const along = own * direction.x + y * direction.y + z * direction.z;
            read.count += 1;
            read.length = Math.max(read.length, along);
            if (along > 0) read.under = Math.max(read.under, Math.abs(y - along * direction.y));
            tips.set(key, read);
            return;
        }
        const from = lift[name];
        const column = Math.round(Math.abs(x + from.x) / step), row = Math.round((y + from.y - low) / step);
        if (column >= columns || row < 0 || row >= rows) return;
        const map = away === 0 ? skin : cloth, cell = row * columns + column;
        map[cell] = Math.max(map[cell], z + from.z);
    });
    readFingertips(rig, tips);
    const out = skin.reduce((most, value) => Math.max(most, value), 0);
    const front = closeFront(skin.map((value, i) => (cloth[i] > value && cloth[i] < out + LOOSE_CLOTH ? cloth[i] : value)));
    return { ...rig, front, ...readFace(rig, face) };
}

/** Chin, eyes and how far out her face is, over the head bone. */
function readFace(rig, points) {
    // Without a readable face: a head's usual proportions over the length of the neck and head bones.
    const eyes = rig.eye?.y || 0.09;
    let chin = Infinity, out = 0;
    for (let i = 0; i < points.length; i += 2) {
        // Under the eyes and well forward: the chin's underside, not the back of the neck.
        if (points[i] < eyes && points[i + 1] > 0.045) chin = Math.min(chin, points[i]);
    }
    if (!(chin > eyes - 0.25 && chin < eyes - 0.05)) chin = eyes - 0.12;
    for (let i = 0; i < points.length; i += 2) {
        if (points[i] > chin && points[i] < eyes) out = Math.max(out, points[i + 1]);
    }
    return { eyes, chin, face: out || 0.14 };
}

/** How far out the trunk is at a place in front of it (x, y over the trunk bone). */
export function frontAt(front, x, y) {
    const { step, columns, rows, low } = FRONT;
    const c = Math.min(columns - 1.001, Math.abs(x) / step);
    const r = THREE.MathUtils.clamp((y - low) / step, 0, rows - 1.001);
    const column = Math.floor(c), row = Math.floor(r), u = c - column, v = r - row;
    const at = (i, j) => front[j * columns + i];
    return (at(column, row) * (1 - u) + at(column + 1, row) * u) * (1 - v)
        + (at(column, row + 1) * (1 - u) + at(column + 1, row + 1) * u) * v;
}
