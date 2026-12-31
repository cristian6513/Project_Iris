// The reply over the room: a long one can be scrolled and stays while it is read.
import { test, mock } from 'node:test';
import assert from 'node:assert/strict';
import { SubtitleManager } from '../../face/js/subtitles.js';

function box({ content = 400, height = 190 } = {}) {
    const classes = new Set();
    const listeners = {};
    return {
        scrollHeight: content, clientHeight: height, scrollTop: 60, hovered: false, textContent: '',
        classList: {
            add: (name) => classes.add(name), remove: (name) => classes.delete(name), contains: (name) => classes.has(name),
            toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)),
        },
        replaceChildren() {}, matches() { return this.hovered; },
        addEventListener(type, fn) { listeners[type] = fn; }, scroll() { listeners.scroll(); },
        get shown() { return classes.has('visible'); }, get scrollable() { return classes.has('scrollable'); },
    };
}

function open(element) {
    mock.timers.enable({ apis: ['setTimeout'] });
    let now = 0;
    const clock = mock.method(performance, 'now', () => now);
    globalThis.document = { getElementById: () => element, createElement: () => ({}), createTextNode: (text) => text };
    return {
        subtitles: new SubtitleManager(),
        advance(ms) { for (let left = ms; left > 0; left -= 100) { now += 100; mock.timers.tick(100); } },
        close() { clock.mock.restore(); mock.timers.reset(); delete globalThis.document; },
    };
}

test('only a text that does not fit takes the mouse, and a new one starts at the top', () => {
    const long = box(), short = box({ content: 60, height: 60 });
    const a = open(long); a.subtitles.show('x'.repeat(600)); a.close();
    assert.deepEqual([long.scrollable, long.scrollTop], [true, 0]);
    const b = open(short); b.subtitles.show('Hola.'); b.close();
    assert.equal(short.scrollable, false);
});

test('a long reply waits for who is reading it, and then goes', () => {
    const element = box();
    const page = open(element);
    page.subtitles.show('x'.repeat(100));
    element.hovered = true;
    page.subtitles.hide();                 // the voice ended
    page.advance(20000);
    assert.equal(element.shown, true, 'the mouse is still on it');
    element.hovered = false;
    page.advance(1000);
    assert.equal(element.shown, false);
    // Dragging the bar takes the mouse out of the box: a recent scroll also counts.
    page.subtitles.show('x'.repeat(100));
    element.scroll();
    page.subtitles.hide();
    page.advance(1000);
    assert.equal(element.shown, true);
    page.advance(3000);
    assert.equal(element.shown, false);
    page.close();
});

test('a short one hides at once even with the mouse where it is', () => {
    const element = box({ content: 60, height: 60 });
    const page = open(element);
    page.subtitles.show('Hola.');
    element.hovered = true;
    page.subtitles.hide();
    assert.equal(element.shown, false);
    page.close();
});

test('every window has the IRIS scrollbar where nothing else sets one', async () => {
    const { readFile } = await import('node:fs/promises');
    for (const file of ['face/css/styles.css', 'face/companion/companion.css', 'wizard/ui/wizard.css', 'wizard/ui/desktop.css']) {
        const css = await readFile(new URL(`../../${file}`, import.meta.url), 'utf8');
        assert.match(css, /^::-webkit-scrollbar \{/m, file);
        assert.match(css, /^::-webkit-scrollbar-thumb \{/m, file);
    }
});
