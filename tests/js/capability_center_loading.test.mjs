// Permisos while its first answer has not arrived (2026-12-23): it said «NO INSTALADO», «No se pudo
// cargar la política local» and three zeros, all of it false. A fake Core, no DOM.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const { CapabilityCenterApp } = await import('../../face/js/capability_center.js');

const root = () => ({ innerHTML: '', parentElement: null, scrollTop: 0, scrollLeft: 0, addEventListener() {},
    querySelectorAll: () => [], contains: () => false });
const FALSE_ALARM = /NO INSTALADO|no detectado|No se pud|<strong>0|>0 activas|Desactivado|No hay|no entregó|Aún no|Sin servidores/i;
const SNAPSHOT = {
    policy: { capabilities: [{ id: 'files.read', label: 'Leer archivos', mode: 'deny', modes: ['deny', 'allow'] }], presets: ['balanced'] },
    hermes: { installed: false }, tools: [], mcp: { available: true },
};

function core(answer) {
    let release;
    const wait = new Promise(resolve => { release = resolve; });
    globalThis.fetch = async (url) => {
        await wait;
        return url.startsWith('/api/capability-center') ? answer() : { ok: true, json: async () => ({ plugins: [] }) };
    };
    return release;
}

test('Permisos says it is loading, and never a false state, until its first answer', async () => {
    const place = root(), release = core(() => ({ ok: true, json: async () => SNAPSHOT }));
    const app = new CapabilityCenterApp({ root: place });
    for (const moment of ['just opened', 'asking Core']) {
        assert.doesNotMatch(place.innerHTML, FALSE_ALARM, moment);
        assert.match(place.innerHTML, /<strong>CARGANDO<\/strong>/, moment);
        assert.match(place.innerHTML, /Cargando tus permisos…/, moment);
        assert.equal(place.innerHTML.match(/<strong>…<\/strong>/g)?.length, 7, moment);  // no count is a fact yet
        if (moment === 'just opened') var loading = app.load();
    }
    release();
    await loading;
    assert.match(place.innerHTML, /NO INSTALADO/);  // now it is a fact
    assert.match(place.innerHTML, /<span>Bloqueadas<\/span><strong>1<\/strong>/);
    assert.match(place.innerHTML, /<span>Permitidas<\/span><strong>0<\/strong>/);
    assert.doesNotMatch(place.innerHTML, /CARGANDO|Cargando/);
});

test('a first answer that fails says so and how to try again, without inventing counts', async () => {
    const place = root(), release = core(() => ({ ok: false, json: async () => ({ detail: 'No se pudo leer la app Permisos.' }) }));
    const app = new CapabilityCenterApp({ root: place });
    release();
    await app.load();
    assert.match(place.innerHTML, /SIN DATOS/);
    assert.match(place.innerHTML, /Pulsa «Sincronizar» para volver a intentarlo/);
    assert.doesNotMatch(place.innerHTML, /NO INSTALADO|CARGANDO|<strong>0/);
});

test('updating what is already on screen keeps it', async () => {
    const place = root(); core(() => ({ ok: true, json: async () => SNAPSHOT }))();
    const app = new CapabilityCenterApp({ root: place });
    await app.load();
    const release = core(() => ({ ok: true, json: async () => SNAPSHOT })), again = app.load(true);
    assert.match(place.innerHTML, /Sincronizando permisos/);
    assert.match(place.innerHTML, /<span>Bloqueadas<\/span><strong>1<\/strong>/);
    release();
    await again;
});

test('a recovery of the permissions file is told inside Permisos', async () => {
    const place = root();
    core(() => ({ ok: true, json: async () => ({ ...SNAPSHOT, policy: { ...SNAPSHOT.policy, notice: 'El archivo de tus permisos se dañó <b>.' } }) }))();
    const app = new CapabilityCenterApp({ root: place });
    assert.doesNotMatch(place.innerHTML, /cap-recovery/);
    await app.load();
    assert.match(place.innerHTML, /cap-recovery.*El archivo de tus permisos se dañó &lt;b&gt;\./);
});

test('no text of Permisos is smaller than 12 px', () => {
    const css = readFileSync(new URL('../../face/css/styles.css', import.meta.url), 'utf8');
    let seen = 0;
    for (const [, selector, body] of css.matchAll(/([^{}]*\.cap-[^{}]*)\{([^{}]*)\}/g)) {
        for (const [, size, unit] of body.matchAll(/font(?:-size)?:[^;]*?(\d*\.?\d+)(rem|px)/g)) {
            seen += 1;
            assert.ok(Number(size) * (unit === 'rem' ? 16 : 1) >= 12, `${selector.trim()}: ${size}${unit}`);
        }
    }
    assert.ok(seen > 40);
});
