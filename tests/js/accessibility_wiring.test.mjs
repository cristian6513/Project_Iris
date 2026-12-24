// The accessible behaviour where it is used: what app.js and Companion do with a reply, the saved
// text size and the keyboard, run from their own source.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { miniDocument } from './mini_dom.mjs';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const method = (file, name) => read(file).match(new RegExp(`^    (?:async )?${name}\\([^]*?^    \\}`, 'm'))[0];
const build = (file, name, scope = {}) => new Function(...Object.keys(scope), `return ({${method(file, name)}}).${name}`)(...Object.values(scope));

for (const file of ['face/js/app.js', 'face/companion/companion.js']) {
    test(`${file}: a size chosen in another window shows at once, and a late config does not undo it`, async () => {
        const applied = []; let answer;
        const reply = new Promise((resolve) => { answer = resolve; });
        const app = {
            config: { text_size: 'normal' }, bridge: { apiFetch: () => reply }, _frameLimiter: { setLimit() {} },
            _setTextSize: build(file, '_setTextSize', { applyTextSize: (size) => { applied.push(size); return size; }, layoutGameBubble() {} }),
        };
        const loading = build(file, '_fetchConfig', { fetch: () => reply }).call(app);
        build(file, '_handleMessage').call(app, 'text_size', { text_size: 'xlarge' });
        assert.equal(app.config.text_size, 'xlarge');
        answer({ ok: true, json: async () => ({ text_size: 'normal' }) }); await loading;
        assert.equal(app.config.text_size, 'xlarge');
        assert.equal(applied.at(-1), 'xlarge');
    });
}

test('with the app drawer open, Tab cannot reach the home icons behind it', () => {
    const doc = miniDocument();
    const home = doc.el('section.os-widgets'); const panel = doc.el('div', {}, home, doc.el('div.os-home-launcher'));
    const activity = new Proxy({ panel, _desktopLauncherOpen: true }, {
        get: (own, key) => (key in own ? own[key] : undefined),
    });
    // Only the lines about the drawer: the rest of the method draws the home.
    const source = method('face/js/hermes_activity.js', '_renderDesktopHome');
    const lines = source.slice(source.indexOf("this.panel.querySelector('.os-home-launcher')?.classList"));
    const run = new Function(lines.slice(0, lines.indexOf('_desktopLauncherOpen;', lines.indexOf('inert')) + '_desktopLauncherOpen;'.length));
    run.call(activity); assert.equal(home.inert, true);
    activity._desktopLauncherOpen = false; run.call(activity); assert.equal(home.inert, false);
});

test('closing Companion\'s chat with the focus inside gives it back to its button', () => {
    const doc = miniDocument();
    const toggle = doc.el('button#chat-toggle'), input = doc.el('input#chat-input'), other = doc.el('button#other');
    const panel = doc.el('section', {}, input); doc.body.append(toggle, panel, other);
    const setOpen = build('face/companion/companion.js', '_setChatOpen', { document: doc, requestAnimationFrame: (fn) => fn() });
    const app = { chatPanel: panel, chatInput: input, _markInteraction() {} };
    setOpen.call(app, true); assert.equal(doc.activeElement, input); assert.equal(toggle.getAttribute('aria-expanded'), 'true');
    setOpen.call(app, false); assert.equal(doc.activeElement, toggle); assert.equal(panel.hidden, true);
    setOpen.call(app, true); other.focus(); setOpen.call(app, false);
    assert.equal(doc.activeElement, other, 'the focus is only moved when it would be lost');
});

test('the chat and the subtitles are not live regions: the announcer is the only one that speaks', () => {
    for (const file of ['face/index.html', 'face/companion/index.html']) {
        const html = read(file);
        for (const [tag] of html.matchAll(/<[^>]*(?:id="(?:chat-messages|subtitle[\w-]*|speech-bubble)"|role="log")[^>]*>/g)) {
            assert.doesNotMatch(tag, /aria-live="(?:polite|assertive)"/);
            if (tag.includes('role="log"')) assert.match(tag, /aria-live="off"/);
        }
        assert.match(html, /role="log"/);
    }
});
