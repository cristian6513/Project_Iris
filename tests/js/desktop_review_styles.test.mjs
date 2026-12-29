// The desktop as the review of 2026-12-28 found it, and what must not come back: a darker box inside
// each window that ended before the scroll bar, a Skills list that left half its window empty, menu
// sections too dim to read, letters instead of icons on the window buttons, white system check boxes.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { OS_ICON_PATHS } from '../../face/js/os_icons.js';
import { usableFirst } from '../../face/js/command_palette.js';

const read = (path) => readFileSync(new URL(`../../face/${path}`, import.meta.url), 'utf8');
const css = read('css/styles.css').replace(/\/\*[^]*?\*\//g, '');
const shell = read('js/hermes_activity.js');
/** The bodies of the rules whose selector is exactly this one, in order. */
const rules = (selector) => [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter((match) => match[1].split(/,\s*\n/).some((part) => part.trim() === selector)).map((match) => match[2]);

test('a section inside a window paints no second box: the window\'s own view carries the shade', () => {
    const [section] = rules('.os-window-body > .workbench-view > .os-section');
    assert.match(section, /background:\s*none !important/);
    assert.match(section, /border:\s*0/);
    assert.match(rules('.os-window-body > .workbench-view:has(> .os-section)')[0], /--iris-card-opacity/);
});

test('the Skills list takes the height of its window', () => {
    assert.ok(!rules('.os-skills-list').some((body) => /max-height/.test(body)));
    assert.match(rules('.os-window-body .os-skills-section > .os-skills-list')[0], /flex:\s*1 1 0/);
});

test('the sections of the menu are read when they are not the open one', () => {
    const color = rules('.workbench-tabs button:not(.active)').map((body) => /(?:^|[\s;])color:\s*rgba\([^)]*,\s*([\d.]+)\)/.exec(body)?.[1]).filter(Boolean).at(-1);
    assert.ok(Number(color) >= 0.84, `opacity ${color}`);
});

test('the buttons of a window are drawings, and Inicio and Panel have different ones', () => {
    for (const name of ['minimize', 'dock', 'maximize', 'restore', 'close']) {
        assert.ok(OS_ICON_PATHS[name], name);
    }
    const bar = /data-window-action="minimize"[^]*?data-window-action="close"[^]*?<\/button>/.exec(shell)[0];
    for (const name of ['minimize', 'dock', 'close']) assert.match(bar, new RegExp(`osIcon\\('${name}'\\)`));
    assert.doesNotMatch(bar, />\s*[_×□xX]\s*</);
    const dock = (label) => new RegExp(`osIcon\\('([a-z]+)'\\)[^\\n]{0,80}\\n?[^\\n]{0,80}${label}<`).exec(shell.slice(shell.indexOf('os-home-dock')))?.[1];
    assert.ok(dock('Inicio') && dock('Panel'));
    assert.notEqual(dock('Inicio'), dock('Panel'));
});

test('check boxes take the colour of the theme, and Theme Studio keeps its switches', () => {
    const box = [...css.matchAll(/:where\([^)]*\) input\[type="checkbox"\] \{([^}]*)\}/g)][0][1];
    assert.match(box, /appearance:\s*none/);
    assert.match(box, /--iris-theme-accent/);
    assert.match(rules('.os-theme-options input[type="checkbox"]::before')[0], /content:\s*none/);
});

test('the command palette offers what IRIS can do; the engine\'s own terminal commands only when nothing else matches', () => {
    const chat = { name: 'chat', available: true }, yolo = { name: 'yolo', available: false };
    assert.deepEqual(usableFirst([yolo, chat]), [chat]);
    assert.deepEqual(usableFirst([yolo]), [yolo]);
    assert.deepEqual(usableFirst([]), []);
});

test('a hidden part of Diagnóstico leaves no empty box', () => {
    assert.match(rules('.os-doctor-actions[hidden]')[0], /display:\s*none/);
});
