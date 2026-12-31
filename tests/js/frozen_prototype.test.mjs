// The IRIS window runs with Object.prototype frozen (freezePrototype in Tauri), and a normal
// browser does not: a library that assigns `x.prototype.toString = …` works in every other test
// and fails only in the installed app. Lector PDF could not open any file for that reason.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));

test('the desktop window freezes Object.prototype', () => {
  const conf = JSON.parse(readFileSync(join(root, 'desktop/src-tauri/tauri.conf.json'), 'utf8'));
  assert.equal(conf.app.security.freezePrototype, true);
});

test('the scripts of the included apps load with Object.prototype frozen', () => {
  const files = readdirSync(join(root, 'games'), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .flatMap((entry) => readdirSync(join(root, 'games', entry.name, 'ui'), { recursive: true })
      .filter((name) => name.endsWith('.js'))
      .map((name) => pathToFileURL(join(root, 'games', entry.name, 'ui', name)).href));
  assert.ok(files.some((file) => file.endsWith('/pdf-lib.min.js')));
  const code = `Object.freeze(Object.prototype);
    for (const file of ${JSON.stringify(files)}) {
      try { await import(file); }
      catch (error) { if (/read only property|not extensible/.test(error.message)) console.log(file, error.message); }
    }
    process.exit(0);`;
  const run = spawnSync(process.execPath, ['--input-type=module', '-e', code], { encoding: 'utf8', timeout: 60000 });
  assert.equal(run.status, 0, run.stderr);
  assert.equal(run.stdout, '');
});
