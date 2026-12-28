// The «?v=N» of Face's modules: who imports each one, and which changed since the last release.
//
// The baseline (tests/fixtures/module_versions.json) holds the version and the content of every
// numbered module in the last published release. Nobody edits it while working: one bump per
// release is enough however many times a module changes, and two branches never fight over it.
// After publishing a release, from the tree it was built from:
//
//     node scripts/module_versions.mjs --write 0.9.14
//
// Forgetting it is harmless: the comparison just goes on against the older release.
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
export const BASELINE = join(ROOT, 'tests', 'fixtures', 'module_versions.json');
const SKIP = /^(node_modules|vendor|lib|dist|build)$/;
const SPECIFIER = /(["'`])((?:\.\.?\/|js\/)[^"'`?\s]+\.m?js)\?v=([0-9A-Za-z]+)\1/g;

function sources(dir, out = []) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const full = join(dir, entry.name);
        if (entry.isDirectory()) { if (!SKIP.test(entry.name)) sources(full, out); }
        else if (/\.(m?js|html)$/.test(entry.name)) out.push(full);
    }
    return out;
}

/** module → version → importers, with paths from `root`. */
export function versionsByModule(root = ROOT) {
    const fromRoot = (path) => relative(root, path).split(sep).join('/');
    const modules = new Map();
    for (const file of ['face', 'apps'].map((folder) => join(root, folder)).filter(existsSync).flatMap((folder) => sources(folder))) {
        for (const [, , specifier, version] of readFileSync(file, 'utf8').matchAll(SPECIFIER)) {
            const target = fromRoot(resolve(dirname(file), specifier));
            if (!modules.has(target)) modules.set(target, new Map());
            const importers = modules.get(target);
            if (!importers.has(version)) importers.set(version, new Set());
            importers.get(version).add(fromRoot(file));
        }
    }
    return modules;
}

/** module → [version, content]. The app catalog's digests are content already: only numbers count. */
export function numberedModules(root = ROOT) {
    const found = {};
    for (const [target, versions] of [...versionsByModule(root)].sort(([a], [b]) => (a < b ? -1 : 1))) {
        const [version] = versions.keys();
        const path = join(root, target);
        if (!/^\d+$/.test(version) || !existsSync(path)) continue;
        const text = readFileSync(path, 'utf8').replace(/\r\n/g, '\n');
        found[target] = [version, createHash('sha256').update(text).digest('hex').slice(0, 16)];
    }
    return found;
}

/** Modules whose content is not the released one but are still asked for with its version. */
export function changedWithoutANewVersion(released, current) {
    return Object.keys(current).filter((target) => released[target]
        && released[target][0] === current[target][0] && released[target][1] !== current[target][1]);
}

function main(args) {
    if (args[0] !== '--write' || !/^\d+\.\d+\.\d+$/.test(args[1] ?? '') || args.length > 3) {
        throw new Error('Use: node scripts/module_versions.mjs --write <release> [folder with its face/]');
    }
    const modules = numberedModules(args[2] ? resolve(args[2]) : ROOT);
    const lines = Object.entries(modules).map(([target, entry]) => `    ${JSON.stringify(target)}: ${JSON.stringify(entry)}`);
    if (lines.length < 100) throw new Error(`Only ${lines.length} numbered modules found: wrong folder?`);
    writeFileSync(BASELINE, `{\n  "release": ${JSON.stringify(args[1])},\n  "modules": {\n${lines.join(',\n')}\n  }\n}\n`);
    console.log(`${lines.length} modules of ${args[1]} written.`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main(process.argv.slice(2));
