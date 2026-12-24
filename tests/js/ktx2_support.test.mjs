import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

// The module imports three's decoders through the page's import map; here they are replaced by
// stand-ins so only IRIS' wiring is under test.
const source = readFileSync(new URL('../../face/js/ktx2_support.js', import.meta.url), 'utf8')
    .replace(/^import .*$/gm, '').replace(/^export /gm, '');
const MESHOPT = { supported: true };
function load() {
    const made = [];
    class KTX2Loader {
        constructor() { made.push(this); this.detected = []; }
        setTranscoderPath(path) { this.path = path; return this; }
        detectSupport(renderer) { this.detected.push(renderer); return this; }
    }
    const api = new Function('KTX2Loader', 'MeshoptDecoder',
        `${source}; return { useKTX2, sharedKTX2, BASIS_TRANSCODER_PATH };`)(KTX2Loader, MESHOPT);
    return { ...api, made };
}
const gltf = () => ({
    setKTX2Loader(loader) { this.ktx2 = loader; return this; },
    setMeshoptDecoder(decoder) { this.meshopt = decoder; return this; },
});

test('without a renderer no KTX2 decoder starts', () => {
    const { useKTX2, made } = load();
    const loader = gltf();
    assert.equal(useKTX2(loader, null), loader);
    assert.equal(loader.ktx2, undefined);
    assert.equal(made.length, 0);
});

test('every loader shares one decoder that reads the local transcoder', () => {
    const { useKTX2, BASIS_TRANSCODER_PATH, made } = load();
    const renderer = {}, a = gltf(), b = gltf();
    assert.equal(useKTX2(a, renderer), a);
    useKTX2(b, renderer);
    assert.equal(made.length, 1);
    assert.equal(a.ktx2, b.ktx2);
    assert.equal(made[0].path, BASIS_TRANSCODER_PATH);
    assert.equal(BASIS_TRANSCODER_PATH, '/face/vendor/basis/');
    assert.deepEqual(made[0].detected, [renderer]);
});

test('every loader reads meshopt geometry, with or without a renderer', () => {
    const { useKTX2 } = load();
    assert.equal(useKTX2(gltf(), null).meshopt, MESHOPT);
    assert.equal(useKTX2(gltf(), {}).meshopt, MESHOPT);
});

test('the room pictures get the same decoder as the models', () => {
    const { useKTX2, sharedKTX2, made } = load();
    const renderer = {}, a = gltf();
    assert.equal(sharedKTX2(null), null);
    useKTX2(a, renderer);
    assert.equal(sharedKTX2(renderer), a.ktx2);
    assert.equal(made.length, 1);
});
