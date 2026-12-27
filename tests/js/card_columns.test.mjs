import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { CardColumns, chooseColumns } from '../../face/js/card_columns.js';

const ends = (heights, columns, count, gap = 12) => { const out = Array(count).fill(0); heights.forEach((h, i) => { out[columns[i]] += h + gap; }); return out; };

test('the first cards stay side by side and the columns end as level as they can', () => {
    const heights = [256, 146, 132, 349, 146, 509, 240]; // Ajustes at 1440 px
    const columns = chooseColumns(heights, 2);
    assert.deepEqual(columns.slice(0, 2), [0, 1]);
    const [a, b] = ends(heights, columns, 2);
    assert.ok(Math.abs(a - b) <= 60, `${a} and ${b}`);
    assert.deepEqual(chooseColumns(heights, 1), heights.map(() => 0));
    assert.deepEqual(chooseColumns([100], 3), [0]);
    const many = Array.from({ length: 30 }, (_, i) => 100 + (i * 37) % 200), spread = ends(many, chooseColumns(many, 3), 3);
    assert.ok(Math.max(...spread) - Math.min(...spread) < 200);
});

function fakeGrid(width, cards) {
    const classes = new Set(), properties = {}, listeners = {};
    const children = cards.map(([height, wide]) => ({ height, style: {}, offsetParent: {}, get offsetHeight() { return this.height; }, hasAttribute: (name) => name === 'data-card-wide' && !!wide }));
    return { clientWidth: width, children, listeners, classes, properties, addEventListener: (type, run) => { listeners[type] = run; },
        classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) }, style: { setProperty: (k, v) => { properties[k] = v; } } };
}
class Observer { observe() {} disconnect() {} }
const make = (grid, clock) => new CardColumns(grid, { Observer, now: () => clock.t, frame: (run) => run() });
const rows = (card) => { const [, start, span] = card.style.gridRow.match(/^(\d+) \/ span (\d+)$/).map(Number); return [start, start + span]; };

test('no card leaves a hole under it: the next one of its column starts 12 px below', () => {
    const grid = fakeGrid(858, [[158, true], [336], [304], [412], [368], [431], [448], [949, true]]), clock = { t: 0 };
    make(grid, clock).layout();
    assert.ok(grid.classes.has('is-card-columns')); assert.equal(grid.properties['--card-columns'], '2');
    assert.equal(grid.children[0].style.gridColumn, '1 / -1');
    const by = {}; for (const card of grid.children.slice(1, 7)) (by[card.style.gridColumn] ||= []).push(rows(card));
    for (const column of Object.values(by)) for (let i = 1; i < column.length; i++) assert.equal(column[i][0] - column[i - 1][1], 12);
    const last = Math.max(...Object.values(by).flat().map((r) => r[1]));
    assert.equal(rows(grid.children[7])[0], last + 12, 'the wide card closes the page');
});

test('while it is used no card changes column; a detail only pushes the ones below', () => {
    const grid = fakeGrid(858, [[256], [146], [132], [349], [146], [509], [240]]), clock = { t: 0 }, columns = make(grid, clock);
    columns.layout(); const before = grid.children.map((card) => card.style.gridColumn);
    grid.listeners.pointerdown(); grid.children[0].height = 700; clock.t = 500; columns.layout();
    assert.deepEqual(grid.children.map((card) => card.style.gridColumn), before);
    assert.equal(rows(grid.children[0])[1], 701);
    clock.t = 60_000; grid.children[6].height = 900; columns.layout();
    assert.deepEqual(grid.children.map((card) => card.style.gridColumn), before);
});

test('a narrow window goes back to one column and a hidden one is not measured', () => {
    const grid = fakeGrid(858, [[100], [200], [300]]), clock = { t: 0 }, columns = make(grid, clock);
    columns.layout(); grid.clientWidth = 0; columns.layout(); assert.equal(columns.shownAt, null);
    grid.clientWidth = 500; columns.layout();
    assert.ok(!grid.classes.has('is-card-columns'));
    for (const card of grid.children) assert.deepEqual([card.style.gridColumn, card.style.gridRow, card.style.alignSelf], ['', '', '']);
    assert.doesNotThrow(() => new CardColumns(null));
});

test('Theme Studio and Ajustes use the columns, without a side column that ends before', () => {
    const shell = readFileSync(new URL('../../face/js/hermes_activity.js', import.meta.url), 'utf8');
    assert.match(shell, /for \(const cards of \['\.os-theme-main', '\.os-advanced-grid', '\.os-doctor-layout'\]\) new CardColumns/);
    assert.ok(!shell.includes('os-theme-side'));
    assert.match(shell, /os-theme-presets os-theme-card" data-card-wide/);
    assert.match(shell, /id="settings-companion" data-card-wide/);
});
