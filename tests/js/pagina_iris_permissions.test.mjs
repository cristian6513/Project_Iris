/*
 * What the public site says about permissions against the real defaults.
 *
 * The defaults are read from the code that applies them (core/capability_permissions.py and
 * core/config.py), never copied here: the owner chooses them, and the site has to follow.
 *
 * node --test tests/js/pagina_iris_permissions.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

const python = read('core/capability_permissions.py');
const index = read('pagina-iris/index.html');
const privacy = read('pagina-iris/privacidad/index.html');
const terms = read('pagina-iris/terminos/index.html');

const LABELS = { deny: 'Bloquear', ask: 'Preguntar', allow: 'Permitir' };

/** id → { label, mode, modes } from CAPABILITY_DEFINITIONS. */
function realCapabilities() {
    const start = python.indexOf('\nCAPABILITY_DEFINITIONS');
    const end = python.indexOf('\n)\n', start);
    assert.ok(start > 0 && end > start, 'CAPABILITY_DEFINITIONS moved: update this reader');
    const block = python.slice(start, end);
    const noAsk = python.match(/^NO_ASK_MODES\b[^=\n]*=\s*\(([^)]*)\)/m);
    assert.ok(noAsk && !noAsk[1].includes('"ask"'), 'NO_ASK_MODES no longer means «allow or deny only»');

    const heads = [...block.matchAll(/^        "id": "([a-z_]+\.[a-z_]+)"/gm)];
    const capabilities = new Map();
    heads.forEach((head, position) => {
        const entry = block.slice(head.index, heads[position + 1]?.index ?? block.length);
        const mode = entry.match(/"default_mode": "(allow|ask|deny)"/);
        const label = entry.match(/"label": "([^"]+)"/);
        assert.ok(mode && label, `${head[1]}: no default_mode or label found`);
        const modes = /"modes":/.test(entry) ? ['deny', 'allow'] : ['deny', 'ask', 'allow'];
        if (modes.length === 2) assert.match(entry, /"modes": NO_ASK_MODES,/, `${head[1]}: unknown modes`);
        capabilities.set(head[1], { label: label[1], mode: mode[1], modes });
    });
    // Every definition is read, including one written in a style this reader does not know.
    assert.equal(capabilities.size, (block.match(/"default_mode":/g) || []).length);
    assert.equal(capabilities.size, (block.match(/"id":/g) || []).length);
    assert.ok(capabilities.size >= 27, `only ${capabilities.size} capabilities found`);
    return capabilities;
}

const capabilities = realCapabilities();

/** The rows of the Privacidad window: one or more capabilities each, with the default it shows. */
function siteRows() {
    const window = index.slice(index.indexOf('<article class="app" id="privacidad"'), index.indexOf('<article class="app" id="temas"'));
    return [...window.matchAll(/<div class="policy" data-(capability|setting)="([^"]+)">([\s\S]*?)\n                <\/div>/g)]
        .map(([, kind, names, body]) => ({
            kind,
            names: names.split(' '),
            title: body.match(/<h3>([^<]+)<\/h3>/)[1],
            announced: body.match(/aria-label="Valor de fábrica: ([^"]+)"/)[1],
            marked: [...body.matchAll(/<span class="on[^"]*">([^<]+)<\/span>/g)].map((match) => match[1]),
            offered: [...body.matchAll(/<span(?: class="on[^"]*")?>([^<]+)<\/span>/g)].map((match) => match[1]),
        }));
}

/** Everything a person or a search engine reads: text, meta descriptions, aria labels and JSON-LD. */
const spoken = (html) => html.replace(/<!--[\s\S]*?-->/g, ' ').replace(/<\/?(?:strong|b|em|span|a|code)\b[^>]*>/g, '').replace(/\s+/g, ' ');

test('the Privacidad window shows the real default of every permission, once', () => {
    const rows = siteRows().filter((row) => row.kind === 'capability');
    const shown = rows.flatMap((row) => row.names);
    assert.deepEqual([...shown].sort(), [...capabilities.keys()].sort(), 'each capability appears in exactly one row');
    for (const row of rows) {
        for (const name of row.names) {
            const real = capabilities.get(name);
            const expected = LABELS[real.mode];
            assert.deepEqual(row.marked, [expected], `«${row.title}» (${name}) should show ${expected}`);
            assert.equal(row.announced, expected, `«${row.title}» (${name}) should announce ${expected}`);
            assert.deepEqual(row.offered, real.modes.map((mode) => LABELS[mode]), `«${row.title}» (${name}) offers other options in the app`);
        }
    }
});

test('each group of the window holds only permissions with that default', () => {
    const headings = { 'Encendido desde el primer día': 'allow', 'Te pregunta antes': 'ask', 'Apagado hasta que tú lo permitas': 'deny' };
    const positions = Object.keys(headings).map((heading) => index.indexOf(`<h4>${heading}</h4>`));
    assert.ok(positions.every((position) => position > 0), 'the three groups are there');
    const end = index.indexOf('<article class="app" id="temas"');
    Object.entries(headings).forEach(([heading, mode], number) => {
        const group = index.slice(positions[number], positions[number + 1] ?? end);
        const names = [...group.matchAll(/data-capability="([^"]+)"/g)].flatMap((match) => match[1].split(' '));
        const real = [...capabilities].filter(([, item]) => item.mode === mode).map(([name]) => name);
        assert.deepEqual(names.sort(), real.sort(), `«${heading}»`);
    });
});

test('the privacy page lists exactly what is on from the start, with the names of the app', () => {
    const list = privacy.match(/<ul class="check-list" data-default-mode="allow">([\s\S]*?)<\/ul>/)[1];
    const items = [...list.matchAll(/<li data-capability="([^"]+)"><span><strong>([^<]+)\.<\/strong>/g)].map((match) => [match[1], match[2]]);
    const real = [...capabilities].filter(([, item]) => item.mode === 'allow').map(([name, item]) => [name, item.label]);
    assert.deepEqual(items.sort(), real.sort());
});

test('the local network row matches the configuration default', () => {
    const [row] = siteRows().filter((item) => item.kind === 'setting');
    assert.deepEqual(row.names, ['lan_access']);
    assert.match(read('core/config.py'), /^\s+lan_access: bool = False\b/m);
    assert.deepEqual(row.marked, ['Apagado']);
    assert.equal(row.announced, 'Apagado');
});

test('no page claims that something is off when it starts on', () => {
    const on = (name) => capabilities.get(name).mode === 'allow';
    for (const [page, html] of Object.entries({ index, privacy, terms })) {
        const text = spoken(html);
        if ([...capabilities.values()].some((item) => item.mode === 'allow')) {
            assert.doesNotMatch(text, /nada se enciende sin ti|todo (?:viene|empieza) (?:apagado|bloqueado)/i, `${page}: some tools start on`);
        }
        if (on('network.remote')) {
            assert.doesNotMatch(text, /(?:cámara|micrófono)[^.]{0,20} y (?:la )?(?:red|web) (?:vienen )?(?:apagad|bloquead|desactivad)/i, `${page}: the web starts on`);
            assert.doesNotMatch(text, /(?<!acceso desde la )\bred (?:viene )?(?:apagada|bloqueada|desactivada)/i, `${page}: the web starts on`);
        }
        // «Fotos que Iris decide pedir» can be set to «Permitir»: photos are not «never» sent.
        assert.doesNotMatch(text, /nunca se envían imágenes/i, `${page}: a photo can be sent`);
        // The engine reviews dangerous commands, but its default lets low-risk ones through.
        assert.doesNotMatch(text, /siempre (?:te )?pregunta(?:rá)? antes de (?:ejecutar|cada orden)/i, `${page}: commands are not always asked`);
    }
});

test('microphone and camera are only announced as off while they really are', () => {
    const claims = [
        index.match(/<meta name="description" content="([^"]+)"/)[1],
        index.match(/<meta property="og:description" content="([^"]+)"/)[1],
        index.match(/<aside class="profile"[\s\S]*?<\/aside>/)[0],
        index.match(/"featureList": \[([^\]]+)\]/)[1],
        privacy.match(/<div class="in-short">([\s\S]*?)<\/div>/)[1],
    ];
    for (const claim of claims) {
        assert.match(claim, /(?:micrófono|cámara)[^.]*apagad/i);
        assert.equal(capabilities.get('camera.capture').mode, 'deny');
        assert.equal(capabilities.get('microphone.capture').mode, 'deny');
    }
});

test('the site explains where to turn a permission off, with a profile that blocks everything', () => {
    for (const html of [index, privacy, terms]) assert.match(spoken(html), /Aplicaciones → Permisos/);
    for (const html of [index, privacy]) assert.match(spoken(html), /El perfil «Privado» lo bloquea todo/);
    assert.match(python, /"strict": \{item\["id"\]: "deny" for item in CAPABILITY_DEFINITIONS\}/);
    assert.match(read('face/js/capability_center.js'), /strict: 'Privado'/);
});
