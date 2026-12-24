/**
 * Plain texts (audit 2026-12-20): what people read is in Spanish, with its accents and with «tú».
 * This test reads the visible texts of face/, wizard/ui/ and apps/ and fails on:
 *   - a whole label in English («READY», «Port only», «Stop»);
 *   - a common word without its accent («seleccion», «Aun no»);
 *   - voseo («probá», «revisá»): IRIS says «prueba», «revisa».
 * The words live in tests/fixtures/plain_text_rules.json, shared with tests/test_plain_texts.py,
 * which covers the messages written in Python. Names of keys, HTTP verbs, action types, console
 * lines and comments are not visible text. brand_iris_first.test.mjs guards the engine's name.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const SCAN = ['face', 'wizard/ui', 'apps'];
// face/apps is a copy of apps/*/ui made by scripts/build_app_catalog.mjs.
const SKIP_DIRS = new Set(['vendor', 'node_modules', 'public', 'animations', 'avatars', 'tests', 'face/apps']);
const EXTS = new Set(['.js', '.mjs', '.html']);
const RULES = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/plain_text_rules.json'), 'utf8'));

// Exact texts that look wrong and are not, and why.
const ALLOWED = {
    'face/js/app.js': ['Back'], // name of a camera preset, never shown
    'wizard/ui/wizard.js': ['IDLE', 'READY', 'PREVIEW'], // codes that setInstallerStatus() turns into Spanish
};

const EDGE = String.raw`\p{L}\p{N}_./-`;
// Not inside a path or a name («js/rapido.js»), but yes at the end of a sentence («rápido.»).
const AFTER = String.raw`(?![\p{L}\p{N}_/-]|\.[\p{L}\p{N}_])`;
const words = (list, extra = '') => new RegExp(`(?<![${EDGE}])(?:${list.join('|')}${extra})${AFTER}`, 'iu');
const LABELS = new Set(RULES.english_labels.map((label) => label.toLowerCase()));
const ACCENTS = words(RULES.missing_accents, String.raw`|\p{L}{2,}cion`);
const VOSEO = words(RULES.voseo);
// Code around a string that makes it a value, not a text: an action type, a verb, a comparison…
const VALUE = /(?:\b(?:type|code|method|action|case|event\.key|ev\.key)\s*(?:[:=]=*)?\s*|[=!]==?\s*)$/;
const VERBS = new Set(['DELETE', 'GET', 'PATCH', 'POST', 'PUT']);

/** Every string of a script with its line: regular expressions, comments and console calls stay out. */
function strings(source) {
    const out = [];
    let i = 0;
    let line = 1;
    let last = '';
    const calls = []; // for each open parenthesis: is it a console call?
    const quoted = (quote) => {
        const start = i;
        const at = line;
        let text = '';
        for (i += 1; i < source.length && source[i] !== quote && source[i] !== '\n'; i += 1) {
            if (source[i] === '\\') { i += 1; text += source[i] === 'n' ? '\n' : source[i] ?? ''; } else text += source[i];
        }
        i += 1;
        if (!calls.includes(true)) out.push({ line: at, text, before: source.slice(Math.max(0, start - 60), start) });
    };
    const template = () => {
        const start = i;
        const at = line;
        let text = '';
        for (i += 1; i < source.length && source[i] !== '`';) {
            if (source[i] === '\\') { text += source[i + 1] ?? ''; i += 2; continue; }
            if (source[i] === '$' && source[i + 1] === '{') { i += 2; code(true); text += '…'; continue; }
            if (source[i] === '\n') line += 1;
            text += source[i];
            i += 1;
        }
        i += 1;
        if (!calls.includes(true)) out.push({ line: at, text, before: source.slice(Math.max(0, start - 60), start) });
    };
    const regex = () => {
        let inClass = false;
        for (i += 1; i < source.length && source[i] !== '\n' && (inClass || source[i] !== '/'); i += 1) {
            if (source[i] === '\\') i += 1;
            else if (source[i] === '[') inClass = true;
            else if (source[i] === ']') inClass = false;
        }
        i += 1;
    };
    function code(nested) {
        for (let depth = 0; i < source.length;) {
            const c = source[i];
            const next = source[i + 1];
            if (c === '\n') line += 1;
            if (/\s/.test(c)) { i += 1; continue; }
            if (c === '/' && next === '/') { while (i < source.length && source[i] !== '\n') i += 1; continue; }
            if (c === '/' && next === '*') {
                const end = source.indexOf('*/', i + 2);
                const stop = end < 0 ? source.length : end + 2;
                line += source.slice(i, stop).split('\n').length - 1;
                i = stop;
                continue;
            }
            const word = /\b(?:return|typeof|case|in|of)$/.test(source.slice(Math.max(0, i - 12), i).trimEnd());
            if (c === '/' && (!last || word || /[(,=:[!&|?{};+\-*%<>~^]/.test(last))) { regex(); last = '/'; continue; }
            if (c === '"' || c === "'") { quoted(c); last = 'x'; continue; }
            if (c === '`') { template(); last = 'x'; continue; }
            if (c === '(') calls.push(/\bconsole\.\w+\s*$/.test(source.slice(Math.max(0, i - 24), i)));
            if (c === ')') calls.pop();
            if (c === '{') depth += 1;
            if (c === '}') {
                if (nested && !depth) { i += 1; return; }
                depth -= 1;
            }
            last = c;
            i += 1;
        }
    }
    code(false);
    return out;
}

/** The texts a person reads in one string or page: text nodes and the attributes that are read out. */
function pieces(text, page) {
    const markup = page || /<\/?[a-z][^>]*>/i.test(text);
    if (!markup) return [{ text, at: 0, markup }];
    const found = [];
    for (const m of text.matchAll(/(?:^|>)([^<>]+)(?=<|$)/g)) found.push({ text: m[1], at: m.index, markup });
    for (const m of text.matchAll(/\b(?:title|aria-label|placeholder|alt)="([^"]*)"/g)) found.push({ text: m[1], at: m.index, markup });
    return found;
}

function problems(source, name) {
    const page = name.endsWith('.html');
    const blank = (part) => part.replace(/[^\n]/g, ' ');
    const list = page
        ? [{ line: 1, before: '', text: source.replace(/<!--[^]*?-->|<(script|style)\b[^]*?<\/\1>/gi, blank) }]
        : strings(source);
    const found = [];
    for (const { line, text, before } of list) {
        if (/\b(?:querySelector(?:All)?|getElementById|import|from)\s*\(?[^;'"`]*$/.test(before)) continue;
        for (const piece of pieces(text, page)) {
            const said = piece.text.replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
            if (!said || (ALLOWED[name] || []).includes(said)) continue;
            const where = `${name}:${line + text.slice(0, piece.at).split('\n').length - 1}: ${said.slice(0, 120)}`;
            const label = piece.markup || /^\p{Lu}/u.test(said);
            const value = VERBS.has(said) || (!piece.markup && VALUE.test(before));
            if (LABELS.has(said.toLowerCase()) && label && !value) found.push(`inglés · ${where}`);
            // One word in lower case is a name inside the program («sesion», a CSS class): only sentences count.
            if (!label && !/\s/.test(said)) continue;
            if (ACCENTS.test(said)) found.push(`tilde · ${where}`);
            if (VOSEO.test(said)) found.push(`voseo · ${where}`);
        }
    }
    return found;
}

function walk(dir, out = []) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        const rel = path.relative(ROOT, full).replaceAll('\\', '/');
        if (SKIP_DIRS.has(entry.name) || SKIP_DIRS.has(rel)) continue;
        if (entry.isDirectory()) walk(full, out);
        else if (EXTS.has(path.extname(entry.name))) out.push(rel);
    }
    return out;
}

test('visible texts are in Spanish, with accents and «tú»', () => {
    const found = SCAN.flatMap((dir) => walk(path.join(ROOT, dir)))
        .flatMap((rel) => problems(fs.readFileSync(path.join(ROOT, rel), 'utf8'), rel));
    assert.deepEqual(found, [], 'Write what a person understands: «Lista», «Selección», «Prueba de nuevo».');
});

test('the scanner catches each kind of mistake, wherever it is written', () => {
    const kinds = (source, name = 'x.js') => problems(source, name).map((item) => item.split(' · ')[0]);
    assert.deepEqual(kinds("pill.textContent = ready ? 'READY' : 'Listo';"), ['inglés']);
    assert.deepEqual(kinds('el.innerHTML = `<b>${name}</b><button type="button">Delete</button>`;'), ['inglés']);
    assert.deepEqual(kinds('<!-- Stop --><span title="Stop">Limpiar\n seleccion</span>', 'x.html').sort(), ['inglés', 'tilde']);
    assert.deepEqual(kinds("showError(`No hay ${n ? 'conexion con Iris' : ''}`);"), ['tilde']);
    assert.deepEqual(kinds("say('Probá de nuevo en un minuto.');"), ['voseo']);
    assert.deepEqual(kinds("say('El motor abre rapido.');"), ['tilde'], 'also right before the period');
    assert.deepEqual(kinds("say('Falta js/rapido.js en esta copia');"), []);
    assert.match(problems("a();\n\nsay('Configuracion rapida');", 'x.js')[0], /x\.js:3:/);
});

test('names, keys, verbs, comments and console lines are not visible text', () => {
    for (const source of [
        "reduce(state, { type: 'PLAY' }); switch (a) { case 'STOP': }",
        "fetch(url, { method: remove ? 'DELETE' : 'POST' });",
        "if (status.code === 'READY') go();",
        "// Ready\n/* Stop */ console.warn(name + 'Configuracion rota' + `en ${file('la seleccion a')}`);",
        "const word = /seleccion|sesion/; el.classList.add('seleccion');",
        "import x from './seleccion.js';",
        "say('La selección está lista.');",
    ]) assert.deepEqual(problems(source, 'x.js'), [], source);
});

test('every allowed text still exists', () => {
    for (const [rel, texts] of Object.entries(ALLOWED)) {
        const source = fs.readFileSync(path.join(ROOT, rel), 'utf8');
        for (const text of texts) assert.ok(source.includes(`'${text}'`), `${rel}: ${text}`);
    }
});
