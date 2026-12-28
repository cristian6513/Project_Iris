// The blur of the room bar and the dock was lost in the installed app: with `backdrop-filter` and
// its -webkit- twin both written, Vite's CSS minifier keeps only the twin, which Chromium ignores.
// Written alone, the compiler adds the twin by itself for Safari and keeps both.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';

// The website's own css/ is served as it is written, without that step, and keeps its twins for older Safari.
const COMPILED = ['face', 'wizard/ui', 'pagina-iris/demo'];

test('no stylesheet that may be compiled writes -webkit-backdrop-filter', () => {
    const sheets = COMPILED.flatMap((folder) => {
        const base = new URL(`../../${folder}/`, import.meta.url);
        return !existsSync(base) ? [] : readdirSync(base, { recursive: true })
            .map((name) => name.replaceAll('\\', '/'))
            .filter((name) => /\.(css|html)$/.test(name) && !/(^|\/)(vendor|dist|node_modules)\//.test(name))
            .map((name) => [`${folder}/${name}`, readFileSync(new URL(name, base), 'utf8')]);
    });
    assert.ok(sheets.some(([name]) => name === 'face/css/styles.css'));
    const wrong = sheets.filter(([, css]) => css.includes('-webkit-backdrop-filter')).map(([name]) => name);
    assert.deepEqual(wrong, [], 'write only backdrop-filter');
});
