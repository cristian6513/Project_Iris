// The games that come with IRIS on the desktop: what Core says about them (os_app_sources.js), their
// group in «Aplicaciones» (os_desktop_home.js) and how the list catches up without a reload.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DesktopHome, drawerApps, drawerGroups } from '../../face/js/os_desktop_home.js';
import { readIncludedGames } from '../../face/js/os_app_sources.js';
import { homeDocument } from '../fixtures/home_dom.mjs';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const game = (id, state, changes = {}) => ({ id, name: id, version: '1.0.0', description: 'Un juego', icon: 'sparkle', accent: 'cyan', state, ...changes });
const APPS = [{ id: 'calendar', name: 'Calendario', description: 'Tus días', icon: 'calendar' },
    { id: 'iris-chess', name: 'Iris Chess', description: 'Ajedrez 3D', icon: 'sparkle' },
    { id: 'tools', name: 'Herramientas', description: 'Las del motor', icon: 'tools' }];

function drawer(included, apps = APPS) {
    const doc = homeDocument(), make = (tag, cls, parent) => { const n = doc.createElement(tag); n.className = cls; parent.append(n); return n; };
    const panel = make('main', 'hermes-workbench', doc.body), root = make('section', 'os-widgets', panel);
    const box = make('aside', 'os-home-launcher', panel); make('header', '', box); make('div', 'os-launcher-grid', box);
    const opened = [], list = make('div', 'list', root);
    const model = { layout: { shortcuts: [], hidden_apps: [], order: [] }, subscribe: () => () => {}, load: async () => {} };
    const home = new DesktopHome({ root, drawer: box, model, documentLike: doc, icon: () => '<svg></svg>', openApp: (id) => opened.push(id),
        widgets: { list, layout: null, addButton: null, syncVisibility() {} }, registry: { get: (id) => apps.find((app) => app.id === id), launcher: () => apps },
        includedGames: () => ({ games: included }) });
    home.renderDrawer();
    return { home, box, opened, group: () => box.querySelector('.os-drawer-games') };
}

test('Core\'s list is checked before anything is drawn from it', () => {
    assert.deepEqual(readIncludedGames(undefined), { working: false, unread: false, games: [] }, 'an older Core says nothing');
    const read = readIncludedGames({ working: true, games: [game('iris-chess', 'coming'), game('x', 'otro'), { id: 'y' }, null] });
    assert.equal(read.working, true);
    assert.deepEqual(read.games.map((item) => item.id), ['iris-chess']);
});

test('the games have their own group between the daily apps and «Avanzado»', () => {
    const { everyday, games, advanced } = drawerGroups(APPS, false, ['iris-chess']);
    assert.deepEqual([everyday, games, advanced].map((group) => group.map((app) => app.id)), [['calendar'], ['iris-chess'], ['tools']]);
    const h = drawer([game('iris-chess', 'installed')]);
    assert.equal(h.group().getAttribute('aria-label'), 'Juegos');
    assert.ok(h.group().querySelector('[data-home-open="iris-chess"]'));
    const order = h.box.querySelector('.os-launcher-grid').children;
    assert.ok(order.indexOf(h.group()) < order.indexOf(h.box.querySelector('.os-drawer-advanced')));
    assert.equal(h.group().querySelector('.os-drawer-games-more'), null, 'nothing to recover');
});

test('«Ir a Juegos», the first thing under the search, takes there', () => {
    const h = drawer([game('iris-chess', 'installed')]);
    const [first] = h.box.querySelector('.os-launcher-grid').children;
    assert.equal(first.textContent, 'Ir a Juegos');
    let shown = false; h.group().scrollIntoView = () => { shown = true; };
    first.click();
    assert.ok(shown); assert.equal(h.box.document.activeElement.dataset.homeOpen, 'iris-chess');
    assert.equal(drawer([]).box.querySelector('.os-drawer-games-jump'), null, 'no games, no way to them');
});

test('the readers that come with IRIS are everyday apps, not games', () => {
    const reader = { id: 'lector-pdf', name: 'Lector PDF', description: 'Lee', icon: 'notes' };
    const h = drawer([game('iris-chess', 'installed'), game('lector-pdf', 'installed', { kind: 'app' })], [...APPS, reader]);
    assert.equal(h.group().querySelector('[data-home-open="lector-pdf"]'), null);
    assert.ok(h.box.querySelector('[data-home-open="lector-pdf"]'));
    const away = drawer([game('iris-chess', 'installed'), game('lector-pdf', 'removed', { kind: 'app' })]);
    assert.equal(away.group().querySelector('.os-drawer-games-more'), null, 'a removed reader is not a game to recover');
    assert.equal(drawer([game('lector-pdf', 'coming', { kind: 'app' })], APPS).group()?.querySelector('.os-drawer-games-note') ?? null, null);
});

test('writing «juegos» finds them, whatever their description says', () => {
    const registry = { launcher: () => APPS };
    assert.deepEqual(drawerApps(registry, {}, 'Juegos', ['iris-chess']).map((app) => app.id), ['iris-chess']);
    assert.deepEqual(drawerApps(registry, {}, 'juego', []).map((app) => app.id), []);
});

test('while Core prepares them it says so; a removed game leaves one way back, and none at all leaves no group', () => {
    const none = APPS.filter((app) => app.id !== 'iris-chess');
    assert.match(drawer([game('iris-chess', 'coming')], none).group().querySelector('.os-drawer-games-note').textContent, /Preparando los juegos/);
    const h = drawer([game('iris-chess', 'installed'), game('iris-corre', 'removed')]);
    h.group().querySelector('.os-drawer-games-more').click();
    assert.deepEqual(h.opened, ['store']);
    assert.equal(drawer([game('iris-chess', 'removed')], none).group(), null, 'whoever removed them all does not see them again');
    assert.equal(drawer([], none).group(), null);
});

test('the desktop reads the list again when Core says so, and on connecting if the first read was incomplete', () => {
    const app = read('face/js/app.js'), desktop = read('face/js/hermes_activity.js');
    assert.match(app, /case 'desktop_apps_changed':[\s\S]{0,160}refreshInstalledApps/);
    assert.match(app, /if \(connected\) this\.activityCanvas\?\.catchUpInstalledApps\?\.\(\);/);
    assert.match(desktop, /catchUpInstalledApps\(\) \{\s*if \(INCLUDED_GAMES\.unread \|\| INCLUDED_GAMES\.working\)/);
    assert.match(read('core/websocket_server.py'), /"desktop_apps_changed"/);
    assert.match(app, /_firstFrameShown\?\.then\(\(\) => this\.ws\.send\('room_shown', \{\}\)\)/, 'Core installs them after the first image');
    assert.match(read('core/websocket_server.py'), /msg_type == "room_shown"/);
});
