// The wizard's «?» with the keyboard: reached, opened, closed, and one at a time.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { setupHelpTips } from '../../wizard/ui/help_tips.js';
import { miniDocument } from './mini_dom.mjs';

let doc, view, buttons, tip;
beforeEach(() => {
    doc = miniDocument(); view = { innerWidth: 1000, innerHeight: 700 };
    const make = (title, text) => doc.el('span.help-tip', { onclick: "this.classList.toggle('active')" }, '?', doc.el('div.tip-content', {}, doc.el('strong.tip-title', {}, title), text));
    doc.body.append(make('Voz', 'Cómo suena.'), doc.el('label.option-card', {}, make('Modo', 'Cuál elegir.')), doc.el('button#next'));
    setupHelpTips(doc, view);
    buttons = doc.querySelectorAll('.help-tip-button'); tip = (i) => buttons[i].parentElement;
});
const open = (i) => buttons[i].getAttribute('aria-expanded') === 'true' && tip(i).classList.contains('active');

test('each «?» is a real button, named by its title and tied to its text', () => {
    assert.equal(buttons.length, 2);
    for (const [i, button] of buttons.entries()) {
        assert.equal(button.tagName, 'BUTTON');
        const names = button.getAttribute('aria-labelledby').split(' ').map((id) => doc.getElementById(id));
        assert.equal(names[0], button);
        assert.equal(names[1].textContent, ['Voz', 'Modo'][i]);
        assert.equal(doc.getElementById(button.getAttribute('aria-controls')), tip(i).querySelector('.tip-content'));
        assert.equal(tip(i).getAttribute('onclick'), null, 'one handler only: two would cancel out');
    }
});

test('Enter and Space open and close it, and its text is said when it opens', () => {
    for (const key of ['Enter', ' ']) {
        buttons[0].press(key); assert.ok(open(0));
        assert.match(doc.getElementById('help-tip-live').textContent, /Cómo suena/);
        buttons[0].press(key); assert.ok(!open(0));
        assert.equal(doc.getElementById('help-tip-live').textContent, '');
    }
});

test('Escape closes it, keeps the focus on the «?» and reaches nobody else', () => {
    let escapes = 0; doc.addEventListener('keydown', () => { escapes += 1; });
    buttons[0].focus(); buttons[0].press('Enter');
    escapes = 0; buttons[0].press('Escape');
    assert.ok(!open(0)); assert.equal(doc.activeElement, buttons[0]); assert.equal(escapes, 0);
    buttons[0].press('Escape'); assert.equal(escapes, 1, 'with nothing open, Escape is for the rest of the page');
});

test('one at a time, and moving on or clicking elsewhere closes it', () => {
    buttons[0].press('Enter'); buttons[1].press('Enter');
    assert.ok(!open(0) && open(1));
    doc.getElementById('next').focus(); assert.ok(!open(1));
    buttons[0].press('Enter'); doc.body.click(); assert.ok(!open(0));
});

test('asking for help inside an option does not choose that option', () => {
    let chosen = 0; doc.querySelector('.option-card').addEventListener('click', () => { chosen += 1; });
    assert.ok(buttons[1].click().defaultPrevented);
    assert.equal(chosen, 0);
});

test('a tip with no room above opens below, and scrolls when neither side is enough', () => {
    const content = tip(0).querySelector('.tip-content');
    content.box = { left: 100, right: 400, top: 0, bottom: 200, width: 300, height: 200 };
    tip(0).box = { left: 100, right: 118, top: 40, bottom: 58, width: 18, height: 18 };
    buttons[0].press('Enter');
    assert.ok(tip(0).classList.contains('tip-below') && !tip(0).classList.contains('tip-scroll'));
    buttons[0].press('Enter');
    content.box.height = 900; content.currentCSSZoom = 1.5; buttons[0].press('Enter');
    assert.ok(tip(0).classList.contains('tip-scroll'));
    // Room below: 700 - 58 - 18 = 624 screen pixels, 416 of its own at 150 %.
    assert.equal(content.style.getPropertyValue('--tip-height'), '416px');
});

test('every tip written in the wizard has a title to be named by', () => {
    const html = readFileSync(new URL('../../wizard/ui/index.html', import.meta.url), 'utf8');
    const tips = html.split('class="help-tip').slice(1);
    assert.ok(tips.length > 0);
    for (const text of tips) assert.match(text.slice(0, 400), /class="tip-title"[^>]*>\s*[^<\s]/);
    assert.match(html, /<script type="module" src="\/ui\/help_tips\.js\?v=\d+">/);
});
