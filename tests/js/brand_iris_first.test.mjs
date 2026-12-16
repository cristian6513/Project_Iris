/**
 * Branding rule (audit 2026-12-08): screens and messages say «IRIS» / «Iris» or «el motor de IA».
 * The engine's own name stays only where it has to: «Acerca de», licences and credits, the
 * security notice that links to the engine's own guide, the wake phrase «Hey Hermes» (the voice
 * engine's phrase) and Diagnóstico. This test fails when the name appears in any other visible text
 * of face/ or wizard/ui/. Comments, identifiers, routes and file names are not visible text.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SCAN = ['face', 'wizard/ui'];
const SKIP_DIRS = new Set(['vendor', 'node_modules', 'public', 'animations', 'avatars']);
const EXTS = new Set(['.js', '.mjs', '.html']);
const NAME = /\bHermes\b|\bHERMES\b/;

// The short allowlist: exact snippets that may keep the name, and why.
const ALLOWED = {
    'face/js/hermes_activity.js': [
        // «Acerca de»: credit and licence of the engine.
        'Integra <strong>Hermes Agent</strong>, desarrollado por <strong>Nous Research</strong>',
        '<p>Hermes Agent conserva su copyright y licencia MIT.',
        // The wake phrase is the voice engine's own words; the user may choose another.
        'Hey Hermes · la frase del motor de voz',
        '«Hey Hermes» es la frase que trae el motor de voz.',
        // Diagnóstico.
        'IRIS<br><span>×</span><br>HERMES',
    ],
    'wizard/ui/help.html': [
        // Manual: the wake phrase, the licences and the engine's official guide.
        '<strong>Hey Hermes</strong> es la frase que trae el motor de voz',
        'Hermes Agent pertenece a Nous Research',
        '<span>HERMES</span><strong>Documentación oficial',
    ],
    'wizard/ui/index.html': [
        // Security notice: names the engine and links to its own security guide.
        'IRIS OS integra un agente de IA en beta (Hermes Agent).',
        'Seguridad de Hermes Agent',
    ],
};

function walk(dir, out = []) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        if (SKIP_DIRS.has(entry.name)) continue;
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full, out);
        else if (EXTS.has(path.extname(entry.name))) out.push(full);
    }
    return out;
}

/** Blank out comments (keeping line numbers); strings and markup stay. */
function stripComments(text, ext) {
    const code = ext !== '.html';
    let out = '';
    let quote = null;
    for (let i = 0; i < text.length;) {
        const c = text[i];
        const next = text[i + 1];
        if (quote) {
            out += c;
            if (c === '\\') { out += next ?? ''; i += 2; continue; }
            if (c === quote || (c === '\n' && quote !== '`')) quote = null;
            i += 1;
            continue;
        }
        let end = -1;
        if (code && (c === '"' || c === "'" || c === '`')) { quote = c; out += c; i += 1; continue; }
        if (c === '/' && next === '*') end = (text.indexOf('*/', i + 2) + 1 || text.length - 1) + 1;
        else if (code && c === '/' && next === '/' && text[i - 1] !== ':') end = text.indexOf('\n', i) < 0 ? text.length : text.indexOf('\n', i);
        else if (!code && text.startsWith('<!--', i)) end = (text.indexOf('-->', i + 4) + 1 || text.length - 2) + 2;
        if (end > i) {
            out += text.slice(i, end).replace(/[^\n]/g, ' ');
            i = end;
            continue;
        }
        out += c;
        i += 1;
    }
    return out;
}

function visibleNames() {
    const found = [];
    for (const dir of SCAN) {
        for (const file of walk(path.join(ROOT, dir))) {
            const rel = path.relative(ROOT, file).replaceAll('\\', '/');
            const lines = stripComments(fs.readFileSync(file, 'utf8'), path.extname(file)).split('\n');
            lines.forEach((line, index) => {
                if (!NAME.test(line)) return;
                let rest = line;
                for (const snippet of ALLOWED[rel] || []) rest = rest.split(snippet).join('');
                if (NAME.test(rest)) found.push(`${rel}:${index + 1}: ${line.trim().slice(0, 160)}`);
            });
        }
    }
    return found;
}

test('the comment stripper keeps strings and URLs, and blanks comments', () => {
    const js = "const a = 'Hermes'; // Hermes\nconst b = 'https://x.test/a'; /* Hermes */ const c = `Hermes`;";
    const clean = stripComments(js, '.js');
    assert.equal(clean.split('\n').length, 2);
    assert.equal((clean.match(/Hermes/g) || []).length, 2);
    assert.ok(clean.includes('https://x.test/a'));
    const html = '<p>IRIS</p><!-- Hermes --><b>Hermes</b>';
    assert.equal((stripComments(html, '.html').match(/Hermes/g) || []).length, 1);
});

test('visible texts in face/ and wizard/ui/ say IRIS or «el motor de IA», not Hermes', () => {
    assert.deepEqual(visibleNames(), [],
        'Use «Iris», «IRIS» or «el motor de IA». The name stays only in «Acerca de», licences, the '
        + 'security notice, the wake phrase and Diagnóstico (add an exact snippet to ALLOWED only for those).');
});

test('every allowlisted snippet still exists, so the allowlist stays short and true', () => {
    for (const [rel, snippets] of Object.entries(ALLOWED)) {
        const text = fs.readFileSync(path.join(ROOT, rel), 'utf8');
        for (const snippet of snippets) assert.ok(text.includes(snippet), `${rel}: ${snippet}`);
    }
});
