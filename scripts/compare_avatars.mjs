#!/usr/bin/env node
/**
 * The same avatar before and after compressing it, up close in the real room.
 *
 *   node scripts/compare_avatars.mjs --web BUILD --original A.vrm --compressed B.vrm --output FOLDER
 *
 * BUILD is a folder made by scripts/build_web.mjs. Every shot stops the room and puts her in the
 * same instant of her idle, so the two pictures can be subtracted. For each one FOLDER gets
 * `<shot>.png`: original, compressed, and what changed, eight times brighter. A second load of the
 * original says how much of that the room itself changes from one start to the next.
 *
 * Differences are of 255: the mean over the picture, and the pixel that 99.9 % of them stay under.
 * It uses the Microsoft Edge already installed, with a profile of its own, and nothing online.
 */
import { mkdir, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { openBrowser, serve } from './measure_startup.mjs';

const SIZE = [900, 900];

/** `aim`: metres over the head bone; `side`: towards her left; `from`: the camera, her own left, up and front. */
const HEAD = { aim: 0.07, fov: 14 };
export const SHOTS = [
    { name: 'cara', ...HEAD, from: [0, 0.02, 1.25] },
    { name: 'ojos', aim: 0.055, side: 0.035, fov: 6, from: [0.1, 0, 1.0] },
    { name: 'boca', aim: -0.005, fov: 6, from: [0, 0, 1.0], expressions: { aa: 1 } },
    { name: 'cabello', aim: 0.08, fov: 22, from: [0.95, 0.25, 0.75] },
    { name: 'cabello-detras', aim: -0.1, fov: 34, from: [-0.55, 0.2, -1.1] },
    { name: 'chaqueta', aim: -0.32, fov: 26, from: [0.35, 0.1, 1.2] },
    { name: 'cuerpo', aim: -0.6, fov: 48, from: [0.5, 0.2, 2.2] },
    ...['happy', 'relaxed', 'surprised', 'sad', 'angry', 'blink', 'blinkLeft', 'ou'].map(name =>
        ({ name: `gesto-${name}`, ...HEAD, from: [0, 0.02, 1.25], expressions: { [name]: 1 } })),
];

/** In the page: one shot, as a PNG data URL. Nothing else runs between posing her and reading it. */
function shoot(shot, [width, height]) {
    const app = globalThis.iris, vrm = app.avatarManager.avatar.vrm, player = app.idle._vrmaPlayer;
    cancelAnimationFrame(app._animationFrame);
    app._animate = () => {};
    const face = vrm.expressionManager;
    for (const { expressionName } of face.expressions) face.setValue(expressionName, 0);
    for (const [name, value] of Object.entries(shot.expressions || {})) {
        if (!face.getExpression(name)) return null;
        face.setValue(name, value);
    }
    player.mixer.stopAllAction();
    const idle = player.actions.get('idle');
    idle.reset().setEffectiveWeight(1).play();
    player.mixer.setTime(1);
    if (vrm.lookAt) { vrm.lookAt.target = null; vrm.lookAt.yaw = 0; vrm.lookAt.pitch = 0; }
    vrm.humanoid.update();
    vrm.scene.updateWorldMatrix(true, true);
    vrm.springBoneManager?.setInitState?.();
    vrm.springBoneManager?.reset();
    vrm.update(0);
    vrm.scene.updateWorldMatrix(true, true);

    const head = vrm.humanoid.getRawBoneNode('head').getWorldPosition(app.camera.position.clone());
    const quaternion = vrm.scene.getWorldQuaternion(app.camera.quaternion.clone());
    const target = head.clone().add(head.clone().set(shot.side || 0, shot.aim, 0).applyQuaternion(quaternion));
    app.camera.position.copy(target).add(head.clone().set(...shot.from).applyQuaternion(quaternion));
    app.camera.fov = shot.fov; app.camera.near = 0.05; app.camera.aspect = width / height;
    app.camera.updateProjectionMatrix();
    app.camera.lookAt(target);
    app.camera.updateMatrixWorld(true);
    app.renderer.setPixelRatio(1);
    app.renderer.setSize(width, height, false);
    app.composer.setPixelRatio(1);
    app.composer.setSize(width, height);
    app.composer.render();
    return app.renderer.domElement.toDataURL('image/png');
}

/** In the page: how `b` differs from `a`, and the three pictures side by side. */
async function compare(a, b, width, height) {
    const read = async url => {
        const canvas = new OffscreenCanvas(width, height), context = canvas.getContext('2d', { willReadFrequently: true });
        context.drawImage(await createImageBitmap(await (await fetch(url)).blob()), 0, 0);
        return context.getImageData(0, 0, width, height);
    };
    const [before, after] = [await read(a), await read(b)];
    const changed = new ImageData(width, height), count = new Uint32Array(256);
    let sum = 0;
    for (let i = 0; i < before.data.length; i += 4) {
        let most = 0;
        for (let c = 0; c < 3; c++) {
            const difference = Math.abs(before.data[i + c] - after.data[i + c]);
            most = Math.max(most, difference);
            sum += difference;
            changed.data[i + c] = Math.min(255, difference * 8);
        }
        changed.data[i + 3] = 255;
        count[most]++;
    }
    let left = Math.floor(width * height * 0.001), p999 = 255;
    while (p999 > 0 && (left -= count[p999]) >= 0) p999--;
    const sheet = document.createElement('canvas');
    sheet.width = width * 3 + 16; sheet.height = height;
    const context = sheet.getContext('2d');
    [before, after, changed].forEach((image, index) => context.putImageData(image, index * (width + 8), 0));
    return { mean: sum / (width * height * 3), p999, sheet: sheet.toDataURL('image/png') };
}

async function shots(browser, web, avatar) {
    const server = await serve(web, { overrides: { '/face/animations/iris.vrm': avatar } });
    try {
        const page = await browser.page();
        await page.goto(`${server.origin}/face/`);
        await page.until(`globalThis.iris?.avatarManager?.avatar?.vrm && iris.idle?._vrmaPlayer?.actions.has('idle')
            && document.getElementById('loading-screen')?.classList.contains('hidden')`, { timeout: 25_000 });
        const taken = [];
        for (const shot of SHOTS) taken.push(await page.evaluate(`(${shoot})(${JSON.stringify(shot)}, ${JSON.stringify(SIZE)})`));
        await page.call('Page.close');
        return taken;
    } finally {
        await server.close();
    }
}

async function main() {
    const { values } = parseArgs({ options: { web: { type: 'string' }, original: { type: 'string' },
        compressed: { type: 'string' }, output: { type: 'string' } } });
    for (const name of ['web', 'original', 'compressed', 'output']) if (!values[name]) throw new Error(`Falta --${name}`);
    const output = resolve(values.output);
    await mkdir(output, { recursive: true });
    const browser = await openBrowser();
    try {
        const original = await shots(browser, values.web, values.original);
        const again = await shots(browser, values.web, values.original);
        const compressed = await shots(browser, values.web, values.compressed);
        const page = await browser.page();
        const against = (a, b) => page.evaluate(`(${compare})(${JSON.stringify(a)}, ${JSON.stringify(b)}, ${SIZE})`);
        const rows = [];
        for (const [index, { name }] of SHOTS.entries()) {
            if (!original[index] || !compressed[index]) { rows.push({ name, missing: true }); continue; }
            const { sheet, ...change } = await against(original[index], compressed[index]);
            const { sheet: _, ...noise } = await against(original[index], again[index]);
            await writeFile(join(output, `${name}.png`), Buffer.from(sheet.split(',')[1], 'base64'));
            rows.push({ name, ...change, noise });
        }
        await writeFile(join(output, 'diferencias.json'), JSON.stringify(rows, null, 1) + '\n');
        for (const row of rows) {
            console.log(row.missing ? `${row.name.padEnd(18)} este avatar no la tiene`
                : `${row.name.padEnd(18)} media ${row.mean.toFixed(2)}  99,9 % ≤ ${row.p999}   (la sala sola: ${row.noise.mean.toFixed(2)}, ${row.noise.p999})`);
        }
    } finally {
        await browser.close();
    }
}

if (process.argv[1]?.endsWith('compare_avatars.mjs')) await main();
