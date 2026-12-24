// Every importer of a module asks for the same «?v=».
//
// The version is how Face busts the browser cache, and the browser keys modules
// by full URL: «./x.js?v=4» and «./x.js?v=5» are two separate copies of x.js,
// each with its own module state, and the older one may come from the cache.
// On 2026-11-17 nine modules were imported with two or three versions (the
// audit of that day). Paths are resolved, so «./x.js» from face/js and
// «../js/x.js» from face/companion count as the same module. The app catalog
// versions its imports with a content digest instead of a number; that is a
// version too, so a module imported both ways would be two copies as well.
//
// The number must also change when the module does: with the old one, the browser may go on using
// the copy it kept from the last release (scripts/module_versions.mjs).
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { BASELINE, changedWithoutANewVersion, numberedModules, versionsByModule } from '../../scripts/module_versions.mjs';

test('each versioned module is imported with a single version', () => {
    const modules = versionsByModule();
    assert.ok(modules.size > 100, `found only ${modules.size} versioned modules; the scan is broken`);
    const mixed = [...modules]
        .filter(([, versions]) => versions.size > 1)
        .map(([target, versions]) => `${target}: ${[...versions]
            .map(([version, importers]) => `v=${version} (${[...importers].join(', ')})`).join(' / ')}`);
    assert.deepEqual(mixed, [], `give these importers the same version:\n${mixed.join('\n')}`);
});

test('the scan resolves paths, so a module imported from two folders counts once', () => {
    const modules = versionsByModule();
    const player = modules.get('face/js/tts_audio_player.js');
    assert.ok(player, 'tts_audio_player.js should be found through its importers');
    const importers = [...player.values()].flatMap((set) => [...set]);
    assert.ok(importers.includes('face/js/app.js') && importers.includes('face/companion/companion.js'),
        `expected the room and Companion among its importers, got ${importers.join(', ')}`);
});

test('a module that changed since the last release has a new version', () => {
    const { release, modules: released } = JSON.parse(readFileSync(BASELINE, 'utf8'));
    assert.ok(Object.keys(released).length > 100, 'the baseline is incomplete');
    const importers = versionsByModule();
    const stale = changedWithoutANewVersion(released, numberedModules()).map((target) => {
        const [[version, files]] = importers.get(target);
        return `${target} changed since ${release} and is still v=${version}: write v=${Number(version) + 1} in ${[...files].join(', ')}`;
    });
    assert.deepEqual(stale, [], stale.join('\n'));
});

test('a new version is asked for once per release, and importers of a bumped module need theirs', () => {
    const root = mkdtempSync(join(tmpdir(), 'iris-module-versions-'));
    const write = (name, text) => writeFileSync(join(root, 'face', 'js', name), text);
    try {
        mkdirSync(join(root, 'face', 'js'), { recursive: true });
        write('app.js', "import './a.js?v=1';\r\n");
        write('a.js', "import './b.js?v=1';\n");
        write('b.js', 'export const b = 1;\r\n');
        const released = numberedModules(root);
        assert.deepEqual(Object.keys(released), ['face/js/a.js', 'face/js/b.js']);  // app.js has no version

        write('b.js', 'export const b = 1;\n');
        assert.deepEqual(changedWithoutANewVersion(released, numberedModules(root)), [], 'line endings are not a change');
        write('b.js', 'export const b = 2;\n');
        assert.deepEqual(changedWithoutANewVersion(released, numberedModules(root)), ['face/js/b.js']);
        write('a.js', "import './b.js?v=2';\n");  // a kept copy of a.js would still ask for v=1
        assert.deepEqual(changedWithoutANewVersion(released, numberedModules(root)), ['face/js/a.js']);
        write('app.js', "import './a.js?v=2';\n");
        write('b.js', 'export const b = 3;\n');  // more work before the release: nothing else to do
        assert.deepEqual(changedWithoutANewVersion(released, numberedModules(root)), []);
    } finally { rmSync(root, { recursive: true, force: true }); }
});
