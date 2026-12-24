// What the first frames need from the graphics card, prepared without holding the page.
//
// Drawing with a shader for the first time stops the page until the driver has it. One after
// another, those of the room, the avatar and her jump held the first start after installing (or
// after a driver update) for some 12 s with the page frozen (2026-12-21). Asked for together, the
// driver compiles them on several threads of its own; meanwhile the pictures go to the card and
// the page keeps moving. In the hands of whoever calls: request*, then `prepareFirstFrame`.
import * as THREE from 'three';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const TURN = 12;    // ms of work before the page gets its turn
const POLL = 20;    // ms between looks at the driver

const pause = (ms = 0) => new Promise(resolve => setTimeout(resolve, ms));

/** Runs `work` on each item, a few milliseconds at a time. */
async function inTurns(items, work) {
    let since = performance.now();
    for (const item of items) {
        if (performance.now() - since > TURN) {
            await pause();
            since = performance.now();
        }
        work(item);
    }
}

function intoPicture(renderer, work) {
    // The composer draws the scene into a picture, not on the screen: other programs.
    const target = new THREE.WebGLRenderTarget(4, 4);
    const previous = renderer.getRenderTarget();
    renderer.setRenderTarget(target);
    try { work(); } finally {
        renderer.setRenderTarget(previous);
        target.dispose();
    }
}

/** Ask the driver for the programs that drawing `root` in `scene` needs. Returns at once. */
export function requestShaders(renderer, root, camera, scene = root) {
    intoPicture(renderer, () => renderer.compile(root, camera, scene));
}

/** The same for the composer's own passes: each draws a picture with materials it keeps. */
export function requestPassShaders(renderer, passes) {
    const { outputColorSpace, toneMapping, toneMappingExposure } = renderer;
    const plane = new THREE.PlaneGeometry(2, 2), quads = new THREE.Group();
    for (const pass of passes) {
        if (!pass.enabled) continue;
        // This one writes its program from the renderer's settings as it draws: a draw that goes nowhere.
        if (pass instanceof OutputPass) {
            pass.render({ outputColorSpace, toneMapping, toneMappingExposure, setRenderTarget() {}, clear() {}, render() {} },
                null, { texture: null });
        }
        for (const material of Object.values(pass).flat()) {
            if (material?.isMaterial) quads.add(new THREE.Mesh(plane, material));
        }
    }
    if (quads.children.length) intoPicture(renderer, () => renderer.compile(quads, new THREE.OrthographicCamera()));
    plane.dispose();
}

/**
 * The same, for materials that carry one clipping plane. three.js counts the planes of the last
 * thing it drew, so a speck cut by one goes before them, and an empty frame after. Ask for these
 * first: the speck waits behind whatever the driver already has to do. If a later three.js counts
 * in another way they are of no use, and the jump's are linked when it is prepared, as before.
 */
export function requestClippedShaders(renderer, root, camera, scene, plane) {
    const speck = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.ShaderMaterial({
        vertexShader: 'void main() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); }',
        fragmentShader: 'void main() { gl_FragColor = vec4(0.0); }',
        clippingPlanes: [plane],
    }));
    speck.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(9), 3));
    speck.frustumCulled = false;
    intoPicture(renderer, () => {
        renderer.render(speck, camera);
        renderer.compile(root, camera, scene);
        speck.visible = false;
        renderer.render(speck, camera);
    });
    speck.geometry.dispose();
    speck.material.dispose();
}

/** The pictures of what is in sight of the scene, and the meshes three.js measures to sort them. */
function sceneNeeds(scene) {
    const textures = new Set(), meshes = [];
    const add = value => {
        if (value?.isTexture && !value.isRenderTargetTexture && !value.isVideoTexture && value.version > 0) textures.add(value);
    };
    scene.traverseVisible(object => {
        if (object.boundingSphere === null) meshes.push(object);   // skinned: vertex by vertex
        for (const material of [object.material].flat()) {
            if (!material?.isMaterial || !material.visible) continue;
            Object.values(material).forEach(add);
            for (const uniform of Object.values(material.uniforms ?? {})) [uniform?.value].flat().forEach(add);
        }
    });
    return { textures, meshes };
}

/**
 * With the page alive: the scene's pictures to the card, and then every program that was asked
 * for, as the driver finishes it. After `limit` ms, or if the card is lost, it goes on: what is
 * missing is linked as it is drawn. `onProgress` gets 0 to 1. Resolves to whether all is ready.
 */
export async function prepareFirstFrame(renderer, scene, { limit = 45_000, onProgress = () => {} } = {}) {
    const end = performance.now() + limit;
    const { textures, meshes } = sceneNeeds(scene);
    const programs = new Set(renderer.info.programs);
    const total = textures.size + meshes.length + programs.size || 1;
    let done = 0;
    const step = () => onProgress(++done / total);
    await inTurns([...textures], texture => { renderer.initTexture(texture); step(); });
    await inTurns(meshes, mesh => { mesh.computeBoundingSphere(); step(); });
    while (programs.size) {
        if (performance.now() > end || renderer.getContext().isContextLost()) return false;
        const ready = [...programs].filter(program => program.isReady());
        await inTurns(ready, program => {
            programs.delete(program);
            if (!renderer.info.programs.includes(program)) return step();   // let go of meanwhile
            program.getUniforms();   // its first use: asking the driver what it takes in
            program.getAttributes();
            step();
        });
        if (programs.size) await pause(POLL);
    }
    return true;
}
