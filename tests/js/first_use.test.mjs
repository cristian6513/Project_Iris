// The first minutes of a person without a technical background: what the home, the drawer and
// «Estado de IRIS» tell them, and the voice offered when the online one is silent.
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';
import { ADVANCED_APPS, CHAT_APP, drawerGroups, homeApp } from '../../face/js/os_desktop_home.js';
import { OS_APP_CATALOG } from '../../face/js/os_app_catalog.js';
import { BRAIN_HINT, brainSummary } from '../../face/js/brain_state.js';
import { desktopStatus } from '../../face/js/os_desktop_status.js';

const read = path => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');

test('the drawer keeps every app: daily ones first, technical ones under «Avanzado»', () => {
    const { everyday, advanced } = drawerGroups(OS_APP_CATALOG);
    assert.equal(everyday.length + advanced.length, OS_APP_CATALOG.length);
    assert.deepEqual(advanced.map(app => app.id).sort(), [...ADVANCED_APPS].sort(), 'each advanced ID is a real app');
    for (const id of ['calendar', 'mail', 'player', 'store', 'settings', 'permissions']) {
        assert.ok(everyday.some(app => app.id === id), `${id} is used every day`);
    }
});

test('a search looks in both groups at once', () => {
    const { everyday, advanced } = drawerGroups(OS_APP_CATALOG, true);
    assert.equal(everyday.length, OS_APP_CATALOG.length);
    assert.deepEqual(advanced, []);
});

test('the chat is a shortcut of the desktop, not an app of the catalog', () => {
    const registry = { get: id => ({ id }) };
    assert.equal(homeApp(registry, 'chat'), CHAT_APP);
    assert.deepEqual(homeApp(registry, 'mail'), { id: 'mail' });
    assert.ok(!OS_APP_CATALOG.some(app => app.id === 'chat'));
});

test('«Estado de IRIS» speaks to a person and never shows data', () => {
    assert.deepEqual(brainSummary(), { reply: '', mood: '', hint: BRAIN_HINT });
    assert.deepEqual(brainSummary(' Hola. ', 'feliz'), { reply: 'Hola.', mood: 'Ánimo: feliz', hint: '' });
    assert.equal(brainSummary('Hola.', 'inventada').mood, 'Ánimo: neutral');
    assert.doesNotMatch(read('face/index.html'), /waiting\.\.\.|"status":/);
});

test('the top of the home says the AI is missing instead of «En espera»', () => {
    const connected = { runtimeChecked: true, runtimeReady: true, state: 'idle' };
    assert.equal(desktopStatus(connected).text, 'En espera');
    assert.match(desktopStatus({ ...connected, engine: 'ai' }).text, /IA/);
});

// ── «Usar la voz de Windows» in the setup ──

const wizard = read('wizard/ui/wizard.js');
const code = wizard.slice(wizard.indexOf('function offerWindowsVoice('), wizard.indexOf('function _escapeHtml('));

async function pressed(sounds) {
    const said = [];
    const context = vm.createContext({
        testTTS: async provider => { said.push(`test ${provider}`); return sounds; },
        markVoiceDraftChanged: () => said.push('draft'),
        document: {
            createElement: tag => ({ tag, addEventListener(type, fn) { this[type] = fn; } }),
            querySelector: selector => ({ click: () => said.push(selector) }),
        },
    });
    vm.runInContext(code, context);
    const shown = [];
    context.offerWindowsVoice({ append: (...nodes) => shown.push(...nodes) });
    assert.deepEqual(said, [], 'the offer alone changes nothing');
    assert.equal(shown[1].textContent, 'Usar la voz de Windows');
    await shown[1].click();
    return said;
}

test('one click plays the voice of Windows and only then chooses it', async () => {
    assert.deepEqual(await pressed(true), ['test windows', '.radio-card[data-value="windows"]', 'draft']);
});

test('when it cannot speak either, the voice the person had stays', async () => {
    assert.deepEqual(await pressed(undefined), ['test windows']);
});

test('the setup offers it only when the server says this PC has one', () => {
    assert.match(wizard, /if \(d\.offer === 'windows'\) offerWindowsVoice\(result\);/);
    assert.match(read('wizard/ui/index.html'), /<input type="radio" name="tts" value="windows">/);
});
