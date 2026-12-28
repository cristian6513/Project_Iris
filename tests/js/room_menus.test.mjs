// Audit 2026-12-23: Escape closes the Poses menu, the room's buttons are announced with the name they
// show, and the texts that were in English or in jargon are plain Spanish.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const html = read('face/index.html');

function posesMenu() {
    const handlers = {}, state = { hidden: true, inert: false, focused: null, expanded: 'false' };
    const node = (parents = []) => ({ closest: (selector) => parents.find(name => selector.includes(name)) || null, focus() { state.focused = this; } });
    const toggle = Object.assign(node(), {
        closest: (selector) => (selector === '[inert]' && state.inert ? toggle : null),
        addEventListener: (_type, run) => { handlers.click = run; }, setAttribute: (_name, value) => { state.expanded = value; },
    });
    const pose = node(), chat = node(['.side-panel']), body = node();
    const items = {
        classList: { contains: () => state.hidden, add: () => { state.hidden = true; }, toggle: () => (state.hidden = !state.hidden) },
        contains: (one) => one === pose,
    };
    const document = {
        getElementById: (id) => ({ 'pose-menu-toggle': toggle, 'pose-menu-items': items })[id],
        addEventListener: (type, run, capture) => { handlers[type] = run; state.capture = capture; },
        get activeElement() { return state.focused; }, body,
    };
    const start = html.indexOf("const toggle = document.getElementById('pose-menu-toggle');");
    vm.runInNewContext(html.slice(start, html.indexOf('// Keep the Poses · Explorar', start)), { document });
    const press = (key, focused) => {
        state.focused = focused;
        let stopped = false;
        handlers.keydown({ key, stopPropagation() { stopped = true; } });
        return stopped;
    };
    return { state, press, open: () => handlers.click(), toggle, pose, chat, body };
}

test('Escape closes the Poses menu and gives the focus back to its button', () => {
    const menu = posesMenu();
    assert.equal(menu.press('Escape', menu.body), false, 'closed: the key goes on');
    menu.open();
    assert.equal(menu.state.expanded, 'true');
    assert.equal(menu.press('Enter', menu.pose), false);
    assert.equal(menu.state.hidden, false, 'only Escape');
    assert.equal(menu.press('Escape', menu.pose), true, 'it closes this and nothing else');
    assert.deepEqual([menu.state.hidden, menu.state.expanded, menu.state.focused === menu.toggle], [true, 'false', true]);
    menu.open();
    menu.press('Escape', menu.body);
    assert.deepEqual([menu.state.hidden, menu.state.focused === menu.body], [true, true], 'the mouse opened it: the focus stays');
    assert.equal(menu.state.capture, true, 'before the panel hears the key');
});

test('Escape in the chat or behind a window is not for the Poses menu', () => {
    const menu = posesMenu();
    menu.open();
    assert.equal(menu.press('Escape', menu.chat), false);
    menu.state.inert = true;
    assert.equal(menu.press('Escape', menu.body), false);
    assert.equal(menu.state.hidden, false);
});

test('a room button is announced with the name it shows', () => {
    const labels = read('face/js/room_labels.js');
    for (const id of ['inspect-top-toggle', 'touch-top-toggle', 'btn-inspector']) {
        const [, tag, inside] = html.match(new RegExp(`(<button[^>]*id="${id}"[^>]*>)([\\s\\S]*?)</button>`));
        const shown = labels.match(new RegExp(`'#${id}(?: \\.btn-label)?': '([^']+)'`))?.[1] || inside.replace(/<[^>]+>/g, '').trim();
        const announced = tag.match(/aria-label="([^"]+)"/)?.[1] || shown;
        assert.ok(announced.includes(shown), `«${shown}» is announced as «${announced}»`);
    }
});

test('no loose English or jargon in the places the audit named', () => {
    const gone = {
        'wizard/ui/wizard.js': /Catálogo bundled|Endpoint OpenAI/,
        'wizard/ui/index.html': /loading visual profile|syncing Theme Studio|ready_/,
        'wizard/ui/help.html': /Acceso LAN|>OpenAI-compatible</,
        'wizard/providers.py': /[Ee]ndpoint OpenAI-compatible/,
        'core/asset_uploads.py': /Draco, meshopt/,
        'face/js/command_palette.js': /COMMAND DECK/,
        'face/js/hermes_activity.js': /<strong>Skills<\/strong><em class="os-service/,
        'face/js/panel.js': /Acceso LAN|red LAN/,
        'face/js/webrtc_remote.js': /por LAN/,
    };
    for (const [path, words] of Object.entries(gone)) assert.doesNotMatch(read(path), words, path);
});
