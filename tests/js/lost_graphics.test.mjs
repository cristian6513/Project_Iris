import assert from 'node:assert/strict';
import test from 'node:test';
import { setImmediate as turn } from 'node:timers/promises';
import { LostGraphics, RELOAD_AFTER_MS } from '../../face/js/lost_graphics.js';

class Element extends EventTarget {
    constructor(tag) { super(); this.tag = tag; this.style = {}; this.attributes = {}; this.children = []; this.hidden = false; }
    setAttribute(name, value) { this.attributes[name] = value; }
    append(...children) { this.children.push(...children); }
    after(next) { this.next = next; }
    remove() { this.removed = true; }
    classList = { toggle: (name, on) => { this[name] = on; } };
}

function room(t, options = {}) {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const before = globalThis.document;
    globalThis.document = { createElement: tag => new Element(tag) };
    t.after(() => { globalThis.document = before; });
    const canvas = new Element('canvas');
    const graphics = new LostGraphics({ canvas, ...options });
    const tell = name => { const event = new Event(name, { cancelable: true }); canvas.dispatchEvent(event); return event; };
    return { canvas, graphics, tell, wait: ms => t.mock.timers.tick(ms),
        get cover() { return canvas.next; }, get text() { return canvas.next.children[1].textContent; }, get button() { return canvas.next.children[2]; } };
}

test('nothing is on the page until the graphics are lost', t => {
    const page = room(t);
    assert.equal(page.canvas.next, undefined);
    assert.equal(page.graphics.lost, false);
});

test('the white canvas is covered, and shown again once the picture is ready', async t => {
    let ready;
    const page = room(t, { prepare: () => new Promise(done => { ready = done; }) });
    assert.equal(page.tell('webglcontextlost').defaultPrevented, true, 'without this the browser never gives it back');
    assert.equal(page.graphics.lost, true);
    assert.equal(page.canvas.style.visibility, 'hidden');
    assert.match(page.text, /Recuperando/);
    assert.equal(page.button.hidden, true);

    page.tell('webglcontextrestored');
    await turn();
    assert.equal(page.cover.hidden, false, 'still preparing');
    ready();
    await turn();
    assert.equal(page.cover.hidden, true);
    assert.equal(page.canvas.style.visibility, '');
    assert.equal(page.graphics.lost, false);
    page.wait(RELOAD_AFTER_MS * 2);
    assert.equal(page.button.hidden, true, 'the late notice was for the other time');
});

test('if they are late it offers to load again, and reloads only when asked', t => {
    let reloads = 0;
    const page = room(t, { reload: () => { reloads++; } });
    page.tell('webglcontextlost');
    page.wait(RELOAD_AFTER_MS - 1);
    assert.equal(page.button.hidden, true);
    page.wait(1);
    assert.equal(page.button.hidden, false);
    assert.equal(page.button.textContent, 'Volver a cargar');
    assert.match(page.text, /conversación no se pierde/);
    assert.equal(reloads, 0);
    page.button.dispatchEvent(new Event('click'));
    assert.equal(reloads, 1);
});

test('lost again while preparing, it stays covered until the last one is ready', async t => {
    const pending = [];
    const page = room(t, { prepare: () => new Promise(done => pending.push(done)) });
    page.tell('webglcontextlost');
    page.tell('webglcontextrestored');
    page.tell('webglcontextlost');
    pending[0]();
    await turn();
    assert.equal(page.graphics.lost, true);
    assert.equal(page.cover.hidden, false);
    page.tell('webglcontextrestored');
    pending[1]();
    await turn();
    assert.equal(page.graphics.lost, false);
    assert.equal(page.cover.hidden, true);
});

test('a picture that cannot be prepared is shown anyway', async t => {
    t.mock.method(console, 'warn', () => {});
    const page = room(t, { prepare: async () => { throw new Error('no'); } });
    page.tell('webglcontextlost');
    page.tell('webglcontextrestored');
    await turn();
    assert.equal(page.cover.hidden, true);
});

test('disposed, it lets go of the canvas', t => {
    const page = room(t);
    page.graphics.dispose();
    page.tell('webglcontextlost');
    assert.equal(page.canvas.next, undefined);
    assert.equal(page.graphics.lost, false);
});
