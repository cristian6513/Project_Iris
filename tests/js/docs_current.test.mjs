/*
 * The documents people read, against the code and against each other.
 *
 * - docs/guides/capability-permission-center.md: its table is every capability with its real
 *   factory default (core/capability_permissions.py). The owner chooses the defaults: when one
 *   changes, the guide has to follow.
 * - README.md and docs/estado-actual.md name the published beta. Nobody else repeats it: the
 *   index and the master document send people to the state document.
 * - docs/guides/art-credits.md is short on purpose (the owner's choice): only the art that comes
 *   from somewhere else. The gamer chair, the Tripo gestures and the fonts have to be there.
 * - Links between living documents lead somewhere, headings included.
 *
 * node --test tests/js/docs_current.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { posix } from 'node:path';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const exists = (path) => existsSync(new URL(`../../${path}`, import.meta.url));

const LABELS = { deny: 'Bloquear', ask: 'Preguntar', allow: 'Permitir' };

/** id → { label, category, default } from CAPABILITY_DEFINITIONS, in the words of the guide. */
export function realDefaults(python) {
    const start = python.indexOf('\nCAPABILITY_DEFINITIONS');
    const end = python.indexOf('\n)\n', start);
    assert.ok(start > 0 && end > start, 'CAPABILITY_DEFINITIONS moved: update this reader');
    const block = python.slice(start, end);
    const heads = [...block.matchAll(/^        "id": "([a-z_]+\.[a-z_]+)"/gm)];
    assert.equal(heads.length, (block.match(/"default_mode":/g) || []).length, 'a definition is written in another style');
    return new Map(heads.map((head, position) => {
        const entry = block.slice(head.index, heads[position + 1]?.index ?? block.length);
        const value = (key) => entry.match(new RegExp(`"${key}": "([^"]+)"`))?.[1];
        const mode = LABELS[value('default_mode')];
        assert.ok(mode && value('label') && value('category_label'), `${head[1]}: definition not understood`);
        const noAsk = /"modes": NO_ASK_MODES,/.test(entry);
        assert.ok(noAsk || !/"modes":/.test(entry), `${head[1]}: unknown modes`);
        return [head[1], { label: value('label'), category: value('category_label'),
            shown: noAsk ? `${mode} (sin Preguntar)` : mode }];
    }));
}

/** id → { label, category, default } from the table of «Valores de fábrica». */
export function guideDefaults(guide) {
    const section = guide.slice(guide.indexOf('## Valores de fábrica'), guide.indexOf('**Conviene saber:**'));
    const rows = new Map();
    let category = '';
    for (const line of section.split('\n')) {
        const cells = line.startsWith('|') ? line.split('|').slice(1, -1).map((cell) => cell.trim()) : [];
        if (cells.length !== 4) continue;
        const [label, shown, , id] = cells;
        if (/^\*\*.+\*\*$/.test(label) && !shown) { category = label.slice(2, -2); continue; }
        const name = id.match(/^`([a-z_]+\.[a-z_]+)`$/)?.[1];
        if (!name) continue;
        assert.ok(!rows.has(name), `${name} appears twice in the guide`);
        rows.set(name, { label, category, shown });
    }
    return rows;
}

const python = read('core/capability_permissions.py');
const guide = read('docs/guides/capability-permission-center.md');

test('the permissions guide shows every capability with its real factory default', () => {
    const real = realDefaults(python);
    const shown = guideDefaults(guide);
    assert.deepEqual([...shown.keys()].sort(), [...real.keys()].sort(), 'one row per capability');
    for (const [id, expected] of real) assert.deepEqual(shown.get(id), expected, id);
    assert.match(guide, new RegExp(`\\b${real.size} permisos\\b`), 'the guide counts them');
});

test('the guide notices a changed default, a missing row and a renamed permission', () => {
    const changed = python.replace(/("id": "files\.read",[\s\S]*?"default_mode": )"allow"/, '$1"deny"');
    assert.notEqual(changed, python);
    assert.notDeepEqual(guideDefaults(guide).get('files.read'), realDefaults(changed).get('files.read'));
    const shorter = guide.replace(/^.*`browser\.control`.*\n/m, '');
    assert.equal(guideDefaults(shorter).size, realDefaults(python).size - 1);
    const renamed = guide.replace('| Terminal y código |', '| Consola |');
    assert.notDeepEqual(guideDefaults(renamed).get('terminal.execute'), realDefaults(python).get('terminal.execute'));
});

test('README and the state document name the same published beta', () => {
    const release = /releases\/tag\/v(\d+\.\d+\.\d+)-beta/;
    const state = read('docs/estado-actual.md');
    const published = state.match(/\*\*Publicado\*\* \| IRIS OS \*\*(\d+\.\d+\.\d+) beta\*\*/)?.[1];
    assert.ok(published, 'the state document opens with the published beta');
    assert.equal(state.match(release)?.[1], published);
    const readme = read('README.md');
    assert.equal(readme.match(/\*\*Beta publicada: \[(\d+\.\d+\.\d+)\]/)?.[1], published);
    for (const [, version] of readme.matchAll(new RegExp(release.source, 'g'))) assert.equal(version, published);
    assert.match(readme, new RegExp(`badge/beta-${published.replaceAll('.', '\\.')}-`));
});

test('the index and the master document send people to the state document, without a version of their own', () => {
    const opening = (path, end) => { const text = read(path); return text.slice(0, text.indexOf(end)); };
    for (const text of [opening('docs/README.md', '## Registros técnicos'), opening('docs/iris_os_master.md', '### Corte de QA22')]) {
        assert.ok(text.length > 200 && /\(estado-actual\.md\)/.test(text));
        assert.doesNotMatch(text, /\b0\.9\.\d+\b|\bQA\d{2}\b/);
    }
});

/** What the art guide has wrong or lacks about the art that comes from somewhere else. */
function thirdPartyArtProblems(guide) {
    const manifest = JSON.parse(read('face/animations/manifest.json'));
    const tripo = Object.values(manifest._source_mapping).filter((source) => /tripo/i.test(source)).length;
    const shipped = JSON.parse(read('scripts/release_web_assets.json')).files.map(({ path }) => posix.basename(path));
    const fonts = new Set(shipped.map((name) => name.match(/^([a-z-]+?)-latin.*\.woff2$/)?.[1]).filter(Boolean));
    assert.ok(tripo > 0 && fonts.size > 0 && shipped.includes('chair-v1.glb'), 'the sources moved: update this reader');
    const text = guide.toLowerCase();
    return [
        ...(guide.includes('`chair-v1.glb`') ? [] : ['chair-v1.glb']),
        ...(guide.includes(`${tripo} gestos`) ? [] : [`${tripo} gestos`]),
        ...[...fonts].filter((font) => !text.includes(font.replaceAll('-', ' '))),
    ];
}

test('the art guide names the chair, the gestures from Tripo and the fonts that ship', () => {
    const guide = read('docs/guides/art-credits.md');
    assert.deepEqual(thirdPartyArtProblems(guide), []);
    assert.deepEqual(thirdPartyArtProblems(guide.replace('`chair-v1.glb`', '')), ['chair-v1.glb']);
    assert.deepEqual(thirdPartyArtProblems(guide.replace(/\d+ gestos/, '1 gestos')).length, 1);
});

/** GitHub's anchor for a heading. */
const anchor = (heading) => heading.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/[`*]/g, '').trim().toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, '').replace(/\s/g, '-');
const prose = (text) => text.replace(/^(```|~~~)[\s\S]*?^\1/gm, '');

test('links between living documents lead somewhere', () => {
    const guides = readdirSync(new URL('../../docs/guides/', import.meta.url)).filter((name) => name.endsWith('.md'));
    const living = ['README.md', 'docs/README.md', 'docs/estado-actual.md', ...guides.map((name) => `docs/guides/${name}`)];
    const broken = [];
    for (const source of living) {
        for (const [, target] of prose(read(source)).matchAll(/\]\(<?([^)>\s]+)>?\)/g)) {
            if (/^[a-z][a-z0-9+.-]*:/i.test(target)) continue;
            const [path, fragment] = decodeURIComponent(target).split('#');
            const file = path ? posix.normalize(posix.join(posix.dirname(source), path)) : source;
            // Dated reports and evidence stay out of the public copy, which describes them without a link.
            if (/^(artifacts|docs\/audits)\//.test(file) && !exists(file)) continue;
            if (!exists(file)) broken.push(`${source}: ${target}`);
            else if (fragment && file.endsWith('.md')) {
                const headings = [...prose(read(file)).matchAll(/^#+\s+(.+)$/gm)].map(([, text]) => anchor(text));
                if (!headings.includes(fragment)) broken.push(`${source}: ${target} (no such heading)`);
            }
        }
    }
    assert.deepEqual(broken, []);
});
