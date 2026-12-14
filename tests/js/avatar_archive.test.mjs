// RAR and 7z avatars (2026-11-28): the browser picks the path by content, Core converts
// RAR and 7z (/api/avatar/convert) and the result continues as a ZIP or a VRM.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
    AVATAR_ARCHIVE_LIMIT, PREPARING_MESSAGE, SPLIT_MESSAGE, avatarSourceKind, convertAvatarArchive,
    isSplitArchiveName, prepareAvatarUpload, sniffArchive,
} from '../../face/js/avatar_archive.js';
import { createAvatarActions } from '../../face/js/avatar_intent.js';

const RAR = [0x52, 0x61, 0x72, 0x21, 0x1a, 0x07, 0x01, 0x00];
const SEVEN = [0x37, 0x7a, 0xbc, 0xaf, 0x27, 0x1c, 0x00, 0x04];
const ZIP = [0x50, 0x4b, 0x03, 0x04, 0x14, 0x00, 0x00, 0x00];
const file = (bytes, name) => new File([new Uint8Array(bytes)], name);

class FakeForm {
    constructor() { this.parts = []; }
    append(...part) { this.parts.push(part); }
    get(name) { return this.parts.find(([key]) => key === name)?.[1]; }
}

function binary(body, headers) {
    const map = new Map(Object.entries({ 'content-type': 'application/zip', ...headers }));
    return { ok: true, headers: { get: name => map.get(name.toLowerCase()) ?? null }, blob: async () => new Blob([body]) };
}

function json(body, ok = true) {
    return { ok, headers: { get: name => (name.toLowerCase() === 'content-type' ? 'application/json' : null) }, json: async () => body };
}

test('the path follows the first bytes, not the name', async () => {
    assert.equal(await sniffArchive(file(RAR, 'x')), 'rar');
    assert.equal(await sniffArchive(file(SEVEN, 'x')), '7z');
    assert.equal(await sniffArchive(file(ZIP, 'x')), 'zip');
    assert.equal(await avatarSourceKind(file(RAR, 'avatar 2.zip')), 'archive');   // a RAR renamed .zip
    assert.equal(await avatarSourceKind(file(ZIP, 'avatar.rar')), 'zip');      // a ZIP renamed .rar
    assert.equal(await avatarSourceKind(file(SEVEN, 'modelo.7z')), 'archive');
    assert.equal(await avatarSourceKind(file([1, 2, 3], 'roto.zip')), 'zip');
    assert.equal(await avatarSourceKind({ name: 'chica.vrm' }), 'vrm');         // never read
});

test('split volumes are recognised by name', () => {
    for (const name of ['a.part1.rar', 'a.PART02.rar', 'a.7z.001', 'a.zip.002', 'a.r00', 'a.z01']) {
        assert.ok(isSplitArchiveName(name), name);
    }
    for (const name of ['a.rar', 'a.7z', 'part1.zip', 'a.vrm']) assert.ok(!isSplitArchiveName(name), name);
});

test('a converted archive comes back as a named file, with progress shown', async () => {
    const calls = [];
    const status = [];
    const fetchImpl = async (url, init) => {
        calls.push({ url, init });
        return binary('PK-zip', { 'x-iris-avatar-kind': 'pmx', 'x-iris-avatar-name': 'chica.zip',
            'x-iris-avatar-label': encodeURIComponent('モデル_一 1.05') });
    };
    const result = await convertAvatarArchive(file(RAR, 'chica.rar'), { fetchImpl, FormDataImpl: FakeForm, onStatus: m => status.push(m) });
    assert.equal(calls[0].url, '/api/avatar/convert');
    assert.equal(calls[0].init.body.get('file').name, 'chica.rar');
    assert.equal(result.kind, 'pmx');
    assert.equal(result.file.name, 'chica.zip');
    assert.equal(result.file.type, 'application/zip');
    assert.equal(await result.file.text(), 'PK-zip');
    assert.equal(result.label, 'モデル_一 1.05');
    assert.deepEqual(status, [PREPARING_MESSAGE]);
});

test('several models are offered as a list and the pick is sent back', async () => {
    const forms = [];
    const replies = [
        json({ status: 'choose', models: [{ id: 'a\\uno.pmx', label: 'uno' }, { id: 'b\\dos.pmx', label: 'dos' }] }),
        binary('PK', { 'x-iris-avatar-kind': 'pmx', 'x-iris-avatar-name': 'variantes-2.zip' }),
    ];
    const fetchImpl = async (url, init) => { forms.push(init.body); return replies.shift(); };
    let offered;
    const result = await convertAvatarArchive(file(RAR, 'variantes.rar'), {
        fetchImpl, FormDataImpl: FakeForm, choose: async models => { offered = models; return models[1].id; },
    });
    assert.deepEqual(offered.map(m => m.label), ['uno', 'dos']);
    assert.equal(forms[0].get('model'), undefined);
    assert.equal(forms[1].get('model'), 'b\\dos.pmx');
    assert.equal(result.file.name, 'variantes-2.zip');
});

test('closing the list cancels without an error', async () => {
    const fetchImpl = async () => json({ status: 'choose', models: [{ id: 'a', label: 'a' }, { id: 'b', label: 'b' }] });
    assert.equal(await convertAvatarArchive(file(RAR, 'x.rar'), { fetchImpl, FormDataImpl: FakeForm, choose: async () => null }), null);
});

test("Core's plain message is shown; split and oversize files never travel", async () => {
    let sent = 0;
    const fetchImpl = async () => { sent += 1; return json({ detail: 'Este archivo está protegido con contraseña.' }, false); };
    await assert.rejects(convertAvatarArchive(file(SEVEN, 'clave.7z'), { fetchImpl, FormDataImpl: FakeForm }), /contraseña/);
    await assert.rejects(convertAvatarArchive(file(RAR, 'a.part1.rar'), { fetchImpl, FormDataImpl: FakeForm }), error => error.message === SPLIT_MESSAGE);
    const huge = { name: 'big.rar', size: AVATAR_ARCHIVE_LIMIT + 1 };
    await assert.rejects(convertAvatarArchive(huge, { fetchImpl, FormDataImpl: FakeForm }), /128 MiB/);
    assert.equal(sent, 1);
    const offline = async () => { throw new TypeError('Failed to fetch'); };
    await assert.rejects(convertAvatarArchive(file(RAR, 'x.rar'), { fetchImpl: offline, FormDataImpl: FakeForm }), /No pude conectar con IRIS/);
});

test('prepareAvatarUpload: a VRM inside goes as a VRM, a ZIP through the PMX check', async () => {
    const vrm = await prepareAvatarUpload(file(SEVEN, 'chica.7z'), {
        convert: async () => ({ file: new File(['glTF'], 'Chica.vrm'), kind: 'vrm', label: 'Chica' }),
        loadPmx: () => assert.fail('a VRM never loads the PMX reader'),
    });
    assert.deepEqual([vrm.file.name, vrm.label, vrm.pmx], ['Chica.vrm', 'Chica', false]);

    const seen = [];
    const loadPmx = async () => ({ preparePmxUpload: async (zip) => { seen.push(zip.name); return { file: zip, label: 'リリィ' }; } });
    const converted = await prepareAvatarUpload(file(RAR, 'chica.rar'), {
        convert: async () => ({ file: new File(['PK'], 'chica.zip'), kind: 'pmx', label: 'x' }), loadPmx,
    });
    assert.deepEqual([converted.file.name, converted.label, converted.pmx], ['chica.zip', 'リリィ', true]);
    // A ZIP that was named .rar is checked and saved as the ZIP it is.
    const renamed = await prepareAvatarUpload(file(ZIP, 'avatar.rar'), { loadPmx, convert: () => assert.fail('no conversion') });
    assert.equal(renamed.file.name, 'avatar.zip');
    assert.deepEqual(seen, ['chica.zip', 'avatar.zip']);
});

test('Quick Configuration saves a RAR that holds a VRM through the normal upload', async () => {
    const calls = [];
    const fetchImpl = async (url, init) => {
        calls.push(url);
        if (url === '/api/avatar/convert') {
            return binary('glTF', { 'content-type': 'model/gltf-binary', 'x-iris-avatar-kind': 'vrm', 'x-iris-avatar-name': 'Chica.vrm' });
        }
        assert.equal(init.body.parts[0][2], 'Chica.vrm');
        return { ok: true, json: async () => ({ status: 'saved', avatar_url: '/avatars/os-Chica.vrm' }) };
    };
    const shown = [];
    const dispatched = [];
    const actions = createAvatarActions({ fetchImpl, dispatch: d => dispatched.push(d), FormDataImpl: FakeForm, onStatus: m => shown.push(m) });
    const result = await actions.upload(file(RAR, 'chica.rar'));
    assert.deepEqual(calls, ['/api/avatar/convert', '/api/avatar/upload']);
    assert.equal(result.url, '/avatars/os-Chica.vrm');
    assert.ok(shown.includes(PREPARING_MESSAGE));
    assert.equal(dispatched[0].reload, undefined);  // a VRM, not a PMX reload
});

test('both surfaces accept ZIP, RAR and 7z and say so', () => {
    const panel = readFileSync(new URL('../../face/js/panel.js', import.meta.url), 'utf8');
    const app = readFileSync(new URL('../../face/js/app.js', import.meta.url), 'utf8');
    assert.match(panel, /id="vrm-file-input" accept="[^"]*\.zip,\.rar,\.7z/);
    assert.match(panel, /ZIP, RAR o 7z/);
    assert.match(panel, /onStatus: message => showAvatarStatus\(message\)/);
    assert.match(app, /new Set\(\['vrm', 'glb', 'gltf', 'zip', 'rar', '7z'\]\)/);
    assert.match(app, /import\('\.\/avatar_archive\.js\?v=1'\)/);
});
