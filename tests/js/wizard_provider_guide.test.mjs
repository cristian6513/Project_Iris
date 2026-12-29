// The provider step for somebody new: many connected an account, never chose a model or never saved, and
// IRIS did not answer. The two providers with free models go first, the list can show only those, and a bar
// says what is left. Nothing is chosen for the person.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const read = path => readFileSync(new URL(`../../wizard/ui/${path}`, import.meta.url), 'utf8');
const [html, css, wizard, setup, login, catalog] = ['index.html', 'wizard.css', 'wizard.js', 'llm_setup.js',
    'provider_login_ui.js', 'provider_catalog_ui.js'].map(read);
const between = (a, b) => wizard.slice(wizard.indexOf(a), wizard.indexOf(b, wizard.indexOf(a) + a.length));

const context = vm.createContext({});
vm.runInContext(setup, context);
const S = context.IrisLlmSetup;
const empty = S.normalize({ primary: null, additional: [], addable: [] });
const main = S.normalize({ primary: { provider: 'nous', name: 'Nous Portal', model: 'm', auth: 'oauth', ready: true }, additional: [], addable: ['openai'] });
const account = { provider: 'openrouter', signIn: true, needsList: true, list: 'idle' };
const next = (form, engine) => S.guide(empty, '', form, engine);

test('the bar names each step in order for an account', () => {
    assert.match(next({}).text, /modelos gratuitos/);
    assert.equal(next(account).step, 0);
    assert.match(next(account).text, /«Conectar cuenta»/);
    assert.match(next({ ...account, waiting: true }).text, /Entra en la página del proveedor/);
    assert.equal(next({ ...account, connected: true, list: 'loading' }).text, 'Buscando tus modelos…');
    const connected = next({ ...account, connected: true, list: 'ready' });
    assert.equal(connected.text, 'Cuenta conectada. Ahora elige un modelo.');
    assert.equal(connected.steps.map(({ state }) => state).join(), 'done,now,next,next');
    const chosen = next({ ...account, connected: true, list: 'ready', model: 'x' });
    assert.equal(chosen.text, 'Modelo elegido. Ahora pulsa «Guardar proveedor».');
    assert.equal(chosen.steps.map(({ label }) => label).join(' · '), 'Conecta tu cuenta · Elige un modelo · Guarda · Inicia IRIS');
    assert.equal(next({ ...account, model: 'x' }, 'running').steps[3].label, 'Reinicia IRIS');
});

test('a list that did not load is not called done, and a key has its own words', () => {
    assert.match(next({ ...account, connected: true, list: 'error' }).text, /no se cargaron los modelos. Pulsa «Cargar modelos»/);
    const key = { provider: 'openrouter', needsList: true, list: 'idle' };
    assert.match(next(key).text, /Pega tu clave/);
    assert.equal(next({ ...key, hasKey: true }).text, 'Ahora pulsa «Cargar modelos».');
    assert.equal(next({ ...key, hasKey: true, list: 'ready' }).text, 'Lista cargada. Ahora elige un modelo.');
    assert.equal(next({ provider: 'local' }).text, 'Ahora elige un modelo.');
});

test('the bar is there while the main provider is being set, not when it is folded or adding another', () => {
    assert.equal(S.guide(main, '', account), null);
    assert.equal(S.guide(main, 'add', account), null);
    assert.equal(S.guide(main, 'change', account).step, 0);
});

test('the first cards are the two that can be tried for free, with their limits said', () => {
    const cards = vm.runInNewContext(`${between('const QUICK_SIGN_IN', '\ndocument.addEventListener')}; QUICK_SIGN_IN`);
    assert.equal(Object.keys(cards).join(), 'nous,openrouter,openai,xai');
    assert.equal(Object.keys(cards).filter(id => cards[id].free).join(), 'nous,openrouter');
    assert.match(wizard, /Tiene modelos gratuitos<\/b> Tienen límites y la lista cambia\./);
    assert.match(wizard, /updateLLMProviderUI\(radio\.value, \{ preferSignIn: featuredIds\.has\(radio\.value\) \}\)/);
});

function list(provider, models, locked = []) {
    const row = { hidden: true };
    const nodes = {
        'llm-model': {
            innerHTML: '', value: '',
            get options() { return [...this.innerHTML.matchAll(/<option value="([^"]+)"/g)].map(m => ({ value: m[1] })); },
        },
        'llm-free-only': { checked: false, dataset: {}, closest: () => row },
    };
    const page = vm.createContext({
        document: { getElementById: id => nodes[id] || null },
        LLM_MODELS: { [provider]: models }, LLM_OAUTH_MODELS: {}, LLM_OAUTH_CATALOG: {},
        MODEL_META: Object.fromEntries(locked.map(id => [`${provider}::${id}`, { locked: true }])), escapeHtml: String,
    });
    vm.runInContext(between('const MODEL_FILTER_MIN', 'function filterModelOptions()'), page);
    const render = () => {
        page._setProviderModelOptions(provider);
        return [...nodes['llm-model'].innerHTML.matchAll(/<option value="([^"_]+)"/g)].map(m => m[1]);
    };
    return { row, only: nodes['llm-free-only'], select: nodes['llm-model'], render };
}
const mixed = [{ value: 'a:free', label: 'A · Gratis' }, { value: 'b', label: 'B', free: true }, { value: 'c', label: 'C', free: false }];

test('«Solo gratuitos» leaves only the free ones and keeps the chosen model', () => {
    const p = list('openrouter', mixed);
    assert.deepEqual(p.render(), ['a:free', 'b', 'c']);
    assert.equal(p.row.hidden, false);
    p.only.checked = true;
    assert.deepEqual(p.render(), ['a:free', 'b']);
    p.only.checked = false;
    p.render();
    p.select.value = 'c';
    p.only.checked = true;
    assert.deepEqual(p.render(), ['a:free', 'b', 'c']);
});

test('the filter is offered only where it helps', () => {
    for (const [provider, models, locked] of [
        ['openrouter', mixed.slice(0, 2), []], ['openrouter', mixed.slice(2), []],
        ['opencode-zen', mixed, []],  // its free models only work inside OpenCode
        ['nous', mixed, ['a:free', 'b']],  // the free ones are not available to this account
    ]) {
        const p = list(provider, models, locked);
        p.render();
        assert.equal(p.row.hidden, true, provider);
    }
});

test('saving without a model says what is missing instead of «modelo válido»', () => {
    const save = between('async function _persistLLMSelectionBeforeGateway()', '\n}\n');
    assert.match(save, /code: provider \? 'missing_model' : ''/);
    assert.match(save, /todavía falta el modelo/);
});

test('the bar stays in sight, and a connected account no longer asks to connect again', () => {
    assert.match(css, /#llm-editor \.llm-editor-actions \{\s+position: sticky;/);
    // Before a provider is chosen the bar would cover the cards of a small window.
    assert.match(css, /#llm-editor:not\(:has\(input\[name="llm_provider"\]:checked\)\) \.llm-editor-actions \{ position: static; \}/);
    assert.match(css, /wizard-step\.active:is\(\[data-step="3"\], \[data-step="4"\]\)\) \{ overflow: clip; \}/);
    assert.match(html, /id="llm-guide"[\s\S]{0,260}id="llm-next" role="status"[\s\S]{0,160}id="btn-save-llm"/);
    assert.match(login, /connected \? 'Volver a conectar'/);
    assert.match(catalog, /scrollIntoView\?\.\(\{ behavior: 'smooth', block: 'center' \}\)/);
});
