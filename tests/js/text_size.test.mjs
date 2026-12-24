// «Tamaño del texto»: chosen in one place, shown in all, and never left showing what was not saved.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { TEXT_SIZE_EVENT, TextSizeControl, applyTextSize, currentTextScale, currentTextSize, saveTextSize } from '../../face/js/text_size.js';
import { miniDocument } from './mini_dom.mjs';

let doc, target, root;
beforeEach(() => { doc = miniDocument(); target = new EventTarget(); root = doc.documentElement; });
const control = (save) => { const host = doc.el('div'); doc.body.append(host); return new TextSizeControl(host, { save, doc, target }); };
const chosen = (c) => c.inputs.filter((i) => i.checked).map((i) => i.value).join();
const pick = (c, value) => { const input = c.inputs.find((i) => i.value === value); input.checked = true; input.dispatchEvent({ type: 'change' }); };
const settled = () => new Promise((resolve) => setTimeout(resolve, 5));

test('«Normal» leaves the page as it is; the others mark it and give the scale', () => {
    applyTextSize('xlarge', { root, target });
    assert.equal(root.dataset.textSize, 'xlarge');
    assert.equal(Number(root.style.getPropertyValue('--iris-text-scale')), currentTextScale(root));
    assert.ok(currentTextScale(root) > 1);
    applyTextSize('normal', { root, target });
    assert.equal(root.dataset.textSize, undefined);
    assert.equal(root.style.getPropertyValue('--iris-text-scale'), '');
    for (const odd of [undefined, null, 'huge', 'constructor', 7]) assert.equal(applyTextSize(odd, { root, target }), 'normal');
});

test('three options in one named group, and a change shows in every control at once', async () => {
    const saved = []; const save = async (size) => { saved.push(size); return size; };
    const panel = control(save), settings = control(save);
    const field = panel.inputs[0].closest('fieldset');
    assert.ok(field.querySelector('legend').textContent.trim());
    assert.equal(new Set(panel.inputs.map((i) => i.name)).size, 1);
    assert.notEqual(panel.inputs[0].name, settings.inputs[0].name, 'two groups on one page');
    for (const input of panel.inputs) assert.ok(input.closest('label').textContent.trim());
    pick(panel, 'large'); await settled();
    assert.deepEqual(saved, ['large']);
    assert.deepEqual([chosen(panel), chosen(settings), currentTextSize(root)], ['large', 'large', 'large']);
});

test('if it cannot be saved the last saved size comes back, and it is said', async () => {
    let works = true;
    const c = control(async (size) => { if (!works) throw new Error('offline'); return size; });
    pick(c, 'large'); await settled(); works = false;
    pick(c, 'xlarge'); assert.equal(currentTextSize(root), 'xlarge', 'shown at once');
    await settled();
    assert.equal(currentTextSize(root), 'large'); assert.equal(chosen(c), 'large');
    assert.equal(c.status.getAttribute('role'), 'status'); assert.match(c.status.textContent, /Grande/);
    works = true; pick(c, 'xlarge'); await settled(); assert.equal(currentTextSize(root), 'xlarge');
});

test('going through the options fast saves the last one, in order', async () => {
    const saved = [];
    const c = control(async (size) => { await settled(); saved.push(size); return size; });
    pick(c, 'large'); pick(c, 'xlarge'); pick(c, 'normal'); pick(c, 'xlarge');
    await new Promise((resolve) => setTimeout(resolve, 60));
    assert.equal(saved.at(-1), 'xlarge'); assert.ok(saved.length <= 2);
    assert.equal(currentTextSize(root), 'xlarge');
});

test('a size that arrives from another window is what a later failure returns to', async () => {
    const c = control(async () => { throw new Error('offline'); });
    let events = 0; target.addEventListener(TEXT_SIZE_EVENT, () => { events += 1; });
    applyTextSize('large', { root, target }); applyTextSize('large', { root, target });
    assert.equal(events, 1); assert.equal(chosen(c), 'large');
    pick(c, 'normal'); await settled();
    assert.equal(chosen(c), 'large');
});

test('the reason that IRIS gives for not saving it is what the person reads', async () => {
    const reason = 'No pude guardar el tamaño del texto. El archivo config.json es de solo lectura.';
    const answer = (body) => () => Promise.resolve({ ok: false, json: async () => { if (body === undefined) throw new Error('html'); return body; } });
    for (const [body, expected] of [[{ detail: reason }, reason], [{ message: reason }, reason],
        [{ detail: [{ loc: [] }] }, 'No pude guardar el tamaño del texto.'], [null, 'No pude guardar el tamaño del texto.'],
        [undefined, 'No pude guardar el tamaño del texto.']]) {
        const c = control((size) => saveTextSize(size, answer(body)));
        pick(c, 'large'); await settled();
        assert.ok(c.status.textContent.startsWith(`${expected} Sigue en Normal`), c.status.textContent);
    }
});

test('the voice notice never covers the box where the person writes, in either chat', () => {
    const css = (path) => readFileSync(new URL(`../../face/${path}`, import.meta.url), 'utf8');
    assert.match(css('css/manual_voice.css'), /body:has\(#side-panel\.open\) \.voice-conversation-bar \{\s*left: calc\(\(100vw - var\(--command-center-width/);
    assert.match(css('companion/companion.css'), /body:has\(#companion-chat:not\(\[hidden\]\)\) > \.voice-conversation-bar \{\s*top: /);
});
