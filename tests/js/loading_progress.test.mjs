import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { publishDesktopFaceProgress } from '../../face/js/desktop_host.js';
import { LOADING_STEPS, LoadingProgress, applyStoredReducedMotion } from '../../face/js/loading_progress.js';

function page() {
    const bar = { attributes: {}, setAttribute(name, value) { this.attributes[name] = value; },
        style: { values: {}, setProperty(name, value) { this.values[name] = value; } } };
    const elements = { 'loading-text': { textContent: 'Iniciando IRIS…' }, 'loading-bar': bar };
    return { ...elements, bar, root: { getElementById: id => elements[id] ?? null } };
}

test('the steps fill the bar one after another, from nothing to all', () => {
    let end = 0;
    for (const { text, from, to } of Object.values(LOADING_STEPS)) {
        assert.equal(from, end);
        assert.ok(to > from);
        assert.match(text, /…$/);
        end = to;
    }
    assert.equal(end, 100);
});

test('it says the step and how far, and never goes back', () => {
    const { root, bar, 'loading-text': text } = page(), told = [];
    const progress = new LoadingProgress({ root, publish: (...news) => told.push(news) });
    progress.report('room');
    assert.equal(text.textContent, LOADING_STEPS.room.text);
    progress.report('avatar', 0.5);
    progress.report('room', 1);        // furniture that arrives late
    progress.report('avatar', 0.5);    // nothing new
    progress.report('image', 7);       // no part is over the whole
    assert.equal(text.textContent, LOADING_STEPS.image.text);
    assert.equal(bar.attributes['aria-valuenow'], '100');
    assert.equal(bar.style.values['--loaded'], '1');
    assert.deepEqual(told, [['room', 0], ['avatar', 35], ['image', 100]]);
});

test('a page without a loading screen, as in the web demo, does not mind', () => {
    const progress = new LoadingProgress({ root: { getElementById: () => null }, publish() {} });
    progress.report('avatar', Number.NaN);
    assert.equal(progress.percent, LOADING_STEPS.avatar.from);
});

test('the window in front hears about its own load only', () => {
    const messages = [];
    const host = {
        location: { href: 'http://127.0.0.1:8766/face/?desktop_origin=http%3A%2F%2F127.0.0.1%3A9210' },
        parent: { postMessage: (...args) => messages.push(args) },
    };
    assert.equal(publishDesktopFaceProgress('room', 3, host), false);
    host.location.href += '&desktop_load=one';
    assert.equal(publishDesktopFaceProgress('room', 3, host), true);
    assert.deepEqual(messages, [[{ type: 'iris.desktop.face-progress', step: 'room', percent: 3, id: 'one' }, 'http://127.0.0.1:9210']]);
});

test('the window in front says the same as the page', () => {
    const shell = readFileSync(new URL('../../wizard/ui/desktop.js', import.meta.url), 'utf8');
    const said = Object.entries(LOADING_STEPS).map(([step, { text }]) => `${step}: '${text}'`).join(', ');
    assert.ok(shell.includes(`{\n    ${said},\n}`), said);
});

test('«Reducir movimiento» counts from the first instant', () => {
    const applied = stored => {
        const root = { dataset: {} };
        applyStoredReducedMotion(root, { getItem: key => (key === 'irisOsTheme.v1' ? stored : null) });
        return root.dataset.irisReducedMotion;
    };
    assert.equal(applied('{"reducedMotion":true}'), 'true');
    for (const stored of ['{"reducedMotion":false}', '{}', 'null', '{broken', null]) assert.equal(applied(stored), undefined);
    const panel = readFileSync(new URL('../../face/js/hermes_activity.js', import.meta.url), 'utf8');
    assert.match(panel, /OS_THEME_STORAGE_KEY = 'irisOsTheme\.v1'/, 'the panel keeps the theme under this name');
    const css = readFileSync(new URL('../../face/css/styles.css', import.meta.url), 'utf8');
    for (const part of ['.loader-ring', '.loader-text', '.loader-bar::before']) {
        assert.ok(css.includes(`:root[data-iris-reduced-motion="true"] ${part}`), part);
    }
});
