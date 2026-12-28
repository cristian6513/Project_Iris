// Memoria and Habilidades with the keyboard: in, around and back out.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { modalFocus } from '../../face/js/modal_focus.js';
import { miniDocument } from './mini_dom.mjs';

test('focus goes in, Tab goes round inside, and it returns to the button that opened it', () => {
    const doc = miniDocument();
    const opener = doc.el('button#open'), close = doc.el('button'), search = doc.el('input'), off = doc.el('button'), hidden = doc.el('button'), last = doc.el('button');
    off.disabled = true; hidden.shown = false;
    const modal = doc.el('div', { role: 'dialog' }, close, search, off, last, hidden);
    doc.body.append(opener, modal);
    const focus = modalFocus(modal, { doc });
    opener.focus(); focus.opened();
    assert.equal(doc.activeElement, close);
    assert.ok(close.press('Tab', { shiftKey: true }).defaultPrevented); assert.equal(doc.activeElement, last);
    assert.ok(last.press('Tab').defaultPrevented); assert.equal(doc.activeElement, close);
    assert.ok(!close.press('Tab').defaultPrevented, 'in the middle the browser moves it');
    focus.closed();
    assert.equal(doc.activeElement, opener);
    // The opener is gone: nothing to return to, and nothing breaks.
    focus.opened(); opener.remove(); focus.closed();
});
