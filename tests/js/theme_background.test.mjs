import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { SOURCE_MAX_BYTES, homeBackgroundLight, prepareThemeImage } from '../../face/js/theme_background.js';

const photo = (size, type = 'image/png') => { const file = new File([new Uint8Array(64)], 'foto', { type }); Object.defineProperty(file, 'size', { value: size }); return file; };
const decode = (width, height) => async () => ({ width, height, close() {} });

test('a photo Core can keep is sent untouched', async () => {
    const file = photo(2_000_000);
    assert.equal(await prepareThemeImage(file, 'backgroundUrl', { decode: decode(1920, 1080), draw: () => assert.fail('must not redraw') }), file);
});

test('a heavy screenshot becomes a WebP of the same size in pixels', async () => {
    const sizes = [];
    const out = await prepareThemeImage(photo(9_000_000), 'backgroundUrl', { decode: decode(1920, 1080),
        draw: async (_, w, h, quality) => { sizes.push([w, h, quality]); return new Blob([new Uint8Array(sizes.length === 1 ? 3_300_000 : 900_000)], { type: 'image/webp' }); } });
    assert.deepEqual(sizes, [[1920, 1080, 0.92], [1920, 1080, 0.86]]);
    assert.equal(out.type, 'image/webp'); assert.ok(out.size <= 3_200_000);
});

test('huge photos fit 4K, profile photos 1024, and other formats are converted', async () => {
    const at = async (field, w, h, type) => { let seen; await prepareThemeImage(photo(100_000, type), field, { decode: decode(w, h), draw: async (_, a, b) => { seen = [a, b]; return new Blob(['x'], { type: 'image/webp' }); } }); return seen; };
    assert.deepEqual(await at('backgroundUrl', 7680, 4320), [3840, 2160]);
    assert.deepEqual(await at('profileUrl', 1920, 1080), [1024, 576]);
    assert.deepEqual(await at('backgroundUrl', 800, 600, 'image/avif'), [800, 600]);
});

test('a GIF keeps its movement: it is never redrawn', async () => {
    const small = photo(1_000_000, 'image/gif');
    assert.equal(await prepareThemeImage(small, 'profileUrl', { decode: decode(3000, 3000), draw: () => assert.fail() }), small);
    await assert.rejects(prepareThemeImage(photo(5_000_000, 'image/gif'), 'backgroundUrl', { decode: decode(800, 600) }), /GIF.*movimiento.*3,2/);
});

test('damaged, empty, enormous and cloud-only files are explained in plain words', async () => {
    await assert.rejects(prepareThemeImage(photo(5000), 'backgroundUrl', { decode: async () => { throw new Error('InvalidStateError'); } }), /puede estar dañada/);
    await assert.rejects(prepareThemeImage(photo(0), 'backgroundUrl'), /vacío/);
    await assert.rejects(prepareThemeImage(photo(SOURCE_MAX_BYTES + 1), 'backgroundUrl'), /pesa más de 80/);
    const cloud = photo(5000); cloud.slice = () => ({ arrayBuffer: async () => { throw new Error('NotReadableError'); } });
    await assert.rejects(prepareThemeImage(cloud, 'backgroundUrl'), /OneDrive/);
});

test('«Oscurecer fondo» changes Inicio: included backgrounds stay as they were at 80 %', () => {
    assert.equal(homeBackgroundLight(80, false), 1);
    for (const own of [true, false]) for (let dim = 1; dim <= 95; dim++) {
        const now = homeBackgroundLight(dim, own), before = homeBackgroundLight(dim - 1, own);
        assert.ok(now < before, `${own} ${dim}`); assert.ok(now > 0.3 && now < 1.6);
    }
    assert.equal(homeBackgroundLight(0, true), 1); assert.equal(homeBackgroundLight('nada', true), 1);
    const css = readFileSync(new URL('../../face/css/styles.css', import.meta.url), 'utf8');
    assert.match(css, /filter: brightness\(var\(--iris-home-light, 1\)\)/);
});
