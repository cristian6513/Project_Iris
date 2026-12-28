// The first frame's shaders and pictures are prepared with the page alive (2026-12-21).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as THREE from '../../companion/node_modules/three/build/three.module.js';
import { WebGLClipping } from '../../companion/node_modules/three/src/renderers/webgl/WebGLClipping.js';

const read = name => readFileSync(new URL('../../face/js/' + name, import.meta.url), 'utf8');

class OutputPass {
    constructor() { this.enabled = true; this.material = new THREE.RawShaderMaterial(); }
    render(renderer, write, buffer) { this.seen = [renderer.toneMapping, buffer.texture]; renderer.setRenderTarget(null); renderer.render(); }
}

const load = () => new Function('THREE', 'OutputPass', read('shader_warmup.js').replace(/^import .*;\r?$/gm, '')
    .replace(/^export /gm, '') + '\nreturn { requestShaders, requestPassShaders, requestClippedShaders, prepareFirstFrame };')(THREE, OutputPass);

/** Counts what it is asked for; each program is ready after `turns` looks. */
function fakeRenderer({ turns = 0 } = {}) {
    const log = [], programs = [];
    let target = null, lost = false;
    const renderer = {
        log, info: { programs }, toneMapping: THREE.ACESFilmicToneMapping, outputColorSpace: 'srgb', toneMappingExposure: 1,
        getRenderTarget: () => target, setRenderTarget: value => { target = value; },
        getContext: () => ({ isContextLost: () => lost }), lose: () => { lost = true; },
        render: object => log.push(['render', object.visible, Boolean(target)]),
        compile(root, camera, scene) {
            const materials = [];
            root.traverse(object => { if (object.material) materials.push(object.material); });
            log.push(['compile', materials.length, Boolean(target), scene]);
            for (const material of materials) {
                let looks = 0;
                programs.push({ material, isReady: () => ++looks > turns, getUniforms() { this.opened = true; }, getAttributes() {} });
            }
        },
        initTexture: texture => log.push(['texture', texture.name]),
    };
    return renderer;
}

function scene() {
    const root = new THREE.Scene(), texture = name => Object.assign(new THREE.Texture(), { name, version: 1 });
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ map: texture('map') }));
    const toon = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.ShaderMaterial({ uniforms: { shade: { value: texture('shade') }, none: { value: null } } }));
    const hidden = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ map: texture('hidden') }));
    hidden.visible = false;
    let measured = 0;
    Object.assign(toon, { boundingSphere: null, computeBoundingSphere() { measured++; this.boundingSphere = {}; } });
    root.add(mesh, toon, hidden);
    return { root, measured: () => measured };
}

test('programs are asked for as the composer draws, into a picture, and the screen comes back', () => {
    const { requestShaders } = load(), renderer = fakeRenderer(), { root } = scene();
    requestShaders(renderer, root, new THREE.Camera());
    assert.deepEqual(renderer.log[0].slice(0, 3), ['compile', 3, true]); assert.equal(renderer.getRenderTarget(), null);
    renderer.compile = () => { throw Error('driver'); };
    assert.throws(() => requestShaders(renderer, root, new THREE.Camera())); assert.equal(renderer.getRenderTarget(), null);
});

test('the passes in use are asked for, and the output pass writes its program without drawing', () => {
    const { requestPassShaders } = load(), renderer = fakeRenderer(), output = new OutputPass();
    const bloom = { enabled: true, blur: [new THREE.ShaderMaterial(), new THREE.ShaderMaterial()], high: new THREE.ShaderMaterial(), strength: 1 };
    requestPassShaders(renderer, [{ enabled: false, material: new THREE.ShaderMaterial() }, bloom, output]);
    assert.deepEqual(renderer.log.map(entry => entry.slice(0, 3)), [['compile', 4, true]]);
    assert.deepEqual(output.seen, [THREE.ACESFilmicToneMapping, null]);
});

test('with the page alive: pictures in sight once, meshes measured, every program opened', async () => {
    const { requestShaders, prepareFirstFrame } = load(), renderer = fakeRenderer({ turns: 3 }), { root, measured } = scene();
    requestShaders(renderer, root, new THREE.Camera());
    let turns = 0; const beat = setInterval(() => turns++, 1);
    const progress = [];
    assert.equal(await prepareFirstFrame(renderer, root, { onProgress: value => progress.push(value) }), true);
    clearInterval(beat);
    assert.deepEqual(renderer.log.filter(entry => entry[0] === 'texture').map(entry => entry[1]).sort(), ['map', 'shade']);
    assert.equal(measured(), 1); assert.ok(renderer.info.programs.every(program => program.opened)); assert.ok(turns > 0);
    assert.deepEqual(progress, [...progress].sort((a, b) => a - b)); assert.equal(progress.at(-1), 1);
});

test('a driver that never answers, or a lost card, does not keep her waiting', async () => {
    const { requestShaders, prepareFirstFrame } = load(), { root } = scene();
    const slow = fakeRenderer({ turns: Infinity }); requestShaders(slow, root, new THREE.Camera());
    assert.equal(await prepareFirstFrame(slow, root, { limit: 60 }), false);
    const lost = fakeRenderer({ turns: Infinity }); requestShaders(lost, root, new THREE.Camera()); lost.lose();
    assert.equal(await prepareFirstFrame(lost, root), false);
});

test('three.js still counts the clipping planes of the last thing it drew', () => {
    // requestClippedShaders leans on it; if this fails after updating three.js, look there.
    const properties = new Map(), counting = new WebGLClipping({ get: material => properties.get(material) ?? properties.set(material, {}).get(material) });
    const camera = new THREE.PerspectiveCamera();
    counting.init([], true); counting.setGlobalState([], camera); assert.equal(counting.numPlanes, 0);
    counting.setState({ clippingPlanes: [new THREE.Plane()], clipIntersection: false, clipShadows: false }, camera, false);
    assert.equal(counting.numPlanes, 1);
    counting.init([], true); counting.setGlobalState([], camera); assert.equal(counting.numPlanes, 0);
});

test('the jump is asked for first, and everything before the first frame', () => {
    const app = read('app.js'), body = app.slice(app.indexOf('async _prepareShaders()'), app.indexOf('_normalizeUiText() {'));
    const order = ['touchReactions?.update()', 'requestClippedShaders)', 'requestPassShaders', 'requestShaders(renderer, scene', 'emotionFx?.prepare', 'await prepareFirstFrame', 'prepareTeleport(renderer, camera);'];
    const at = order.map(text => body.indexOf(text)); assert.ok(at.every(index => index > 0)); assert.deepEqual(at, [...at].sort((a, b) => a - b));
    assert.ok(app.indexOf('await this._prepareShaders();') < app.indexOf('this._awaitingFirstFrame = true;'));
});
