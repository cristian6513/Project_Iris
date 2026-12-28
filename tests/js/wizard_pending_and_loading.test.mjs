// Audit 2026-12-23. N06: the AI step said «Catálogo no disponible» while the models were only loading,
// and its bar died half way. N11: «Siguiente» said nothing when the provider was not saved. Point 10:
// the header said «IRIS detenida» through the whole first setup, and the welcome started again.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';
import '../../wizard/ui/llm_setup.js';

const { normalize, pending } = globalThis.IrisLlmSetup;
const source = readFileSync(new URL('../../wizard/ui/wizard.js', import.meta.url), 'utf8');
const html = readFileSync(new URL('../../wizard/ui/index.html', import.meta.url), 'utf8');
const between = (a, b) => source.slice(source.indexOf(a), source.indexOf(b, source.indexOf(a) + a.length));
const fn = (name) => { const start = source.search(new RegExp(`(async )?function ${name}\\(`)); return source.slice(start, source.indexOf('\n}\n', start) + 3); };
const settle = () => new Promise(resolve => setTimeout(resolve, 0));

const EMPTY_PROFILE = normalize({ primary: null });
const READY = normalize({ primary: { provider: 'openai', name: 'ChatGPT', model: 'm', ready: true } });
const NOT_READY = normalize({ primary: { provider: 'openai', name: 'ChatGPT', ready: false, message: 'Falta la clave.' } });

test('N11: only what the person would lose by going on is pending', () => {
    assert.equal(pending(normalize(null), '', { provider: 'openai', touched: true }), '', 'an unknown state never stops anyone');
    assert.equal(pending(EMPTY_PROFILE, '', { provider: '' }), 'none');
    assert.equal(pending(EMPTY_PROFILE, '', { provider: 'openai', touched: true }), 'unsaved');
    assert.equal(pending(NOT_READY, '', { provider: 'openai', touched: false }), 'not-ready');
    assert.equal(pending(NOT_READY, '', { provider: 'google', touched: true }), 'unsaved');
    assert.equal(pending(READY, '', { provider: 'openai', touched: false }), '', 'saved and ready: straight on');
    assert.equal(pending(READY, 'change', { provider: 'openai', touched: false }), '', 'looking is not changing');
    assert.equal(pending(READY, 'change', { provider: 'google', touched: true }), 'change');
    assert.equal(pending(READY, 'add', { provider: '' }), '');
    assert.equal(pending(READY, 'add', { provider: 'google', touched: true }), 'add');
});

function providerStep({ state = EMPTY_PROFILE, view = '', provider = '', answer = null, save = true, mode = 'full' }) {
    const calls = [], asked = [];
    const active = { dataset: { step: '3' } };
    const ctx = vm.createContext({
        IrisLlmSetup: globalThis.IrisLlmSetup, llmSetup: state, llmView: view, currentStep: 3,
        wizardState: { hermes_mode: mode }, LLM_PROVIDERS: { openai: { name: 'ChatGPT' }, google: { name: 'Gemini' } },
        selectedLLMProvider: () => provider,
        document: {
            getElementById: (id) => (id === 'llm-save-status' ? { scrollIntoView() { calls.push('show the reason'); } } : null),
            querySelector: (q) => (q === '.wizard-step.active' ? active : q.includes(':checked') && provider ? { value: provider } : null),
        },
        validateIdentityStep: () => true,
        cancelLlmEdit: async () => { calls.push('discard'); },
        test_ask: async (question) => { asked.push(question); return answer; },
        test_save: async () => { calls.push('save'); return save; },
        test_leave: (step) => { calls.push(`leave ${step}`); },
    });
    vm.runInContext(`${fn('nextStep')}
${between("let _llmFormAtChange = '';", '// True once the provider is saved')}
_askChoice = test_ask; _saveLlmProvider = test_save; _leaveStep = test_leave;`, ctx);
    return { ctx, calls, asked };
}

test('N11: without a provider «Siguiente» says so and stays until the person decides', async () => {
    const stay = providerStep({ answer: null });
    stay.ctx.nextStep(); await settle();
    assert.equal(stay.asked[0].title, 'Todavía no has elegido tu IA');
    assert.deepEqual(stay.calls, [], '«Elegir mi IA» or Escape stays here');
    const go = providerStep({ answer: 'go' });
    go.ctx.nextStep(); await settle();
    assert.deepEqual(go.calls, ['leave 3'], 'going on is the person\'s choice');
});

test('N11: a provider chosen and not saved can be saved on the way; a failed save shows why and stays', async () => {
    const good = providerStep({ provider: 'google', answer: 'save' });
    good.ctx.nextStep(); await settle(); await settle();
    assert.match(good.asked[0].message, /Elegiste Gemini, pero falta guardarlo/);
    assert.equal(good.asked[0].choices.map(choice => choice.value).join(), 'save,go');
    assert.deepEqual(good.calls, ['save', 'leave 3']);
    const bad = providerStep({ provider: 'google', answer: 'save', save: false });
    bad.ctx.nextStep(); await settle(); await settle();
    assert.deepEqual(bad.calls, ['save', 'show the reason']);
    const repair = providerStep({ provider: 'google', answer: 'go', mode: 'repair' });
    repair.ctx.nextStep(); await settle();
    assert.doesNotMatch(repair.asked[0].message, /final/, 'only the complete route saves the form at the end');
});

test('N11: a change or an addition left half way keeps the saved provider', async () => {
    for (const view of ['change', 'add']) {
        const step = providerStep({ state: READY, view, provider: 'google', answer: 'discard' });
        step.ctx.nextStep(); await settle(); await settle();
        assert.match(step.asked[0].message, /ChatGPT/);
        assert.deepEqual(step.calls, ['discard', 'leave 3']);
    }
});

test('N11: a saved provider asks nothing', () => {
    const step = providerStep({ state: READY, provider: 'openai', answer: null });
    step.ctx.nextStep();
    assert.deepEqual([step.asked.length, step.calls], [0, ['leave 3']]);
});

function pillPage() {
    const nodes = {};
    const node = (id) => (nodes[id] ||= { textContent: '', title: '', className: '', hidden: false, style: {}, dataset: {},
        classList: { list: new Set(), add(name) { this.list.add(name); }, remove() {}, toggle() {} }, querySelector: () => null });
    const ctx = vm.createContext({
        window: {}, document: { getElementById: node }, setIconText: (element, text) => { element.textContent = text; },
        _catalogSnapshotNeedsRefresh: () => true, clearInterval() {}, setTimeout: () => 0, clearTimeout() {},
    });
    vm.runInContext(`let _catalogAutoRefreshAttempted = false; let _catalogRefreshProblem = ''; let _latestProviderCatalogPayload = null;
        ${fn('_formatSnapshotDate')} ${fn('_catalogIsLoading')} ${fn('_renderProviderSyncPill')}
        const attempted = (value) => { _catalogAutoRefreshAttempted = value; };`, ctx);
    return { ctx, node };
}

test('N06: while the models load the pill says so; «no disponible» is only for a failure', () => {
    const { ctx, node } = pillPage();
    const payload = { degraded: true, snapshot: {}, providers: [] };
    ctx._renderProviderSyncPill(payload);
    assert.match(node('provider-sync-pill').textContent, /Cargando la lista de modelos/, 'about to be asked for');
    vm.runInContext('attempted(true); window._catalogRefreshState = { inFlight: true };', ctx);
    ctx._renderProviderSyncPill(payload);
    assert.match(node('provider-sync-pill').textContent, /Cargando la lista de modelos/, 'being asked for');
    vm.runInContext('window._catalogRefreshState = null;', ctx);
    ctx._renderProviderSyncPill(payload);
    assert.match(node('provider-sync-pill').textContent, /Catálogo no disponible/, 'it failed');
});

test('N06: the bar ends full, and its clock stops', () => {
    const done = fn('_onCatalogRefreshDone');
    const full = done.indexOf("bar.style.width = '100%'");
    assert.ok(full > 0 && done.indexOf('clearInterval(run.timer)') > 0);
    assert.ok(full < done.indexOf("panel.querySelector('.refresh-panel-title')"), 'before «listo» shows');
});

test('point 10: a first setup says that IRIS opens at the end, never that it stopped', () => {
    const badge = { classList: { add() {}, remove() {} }, innerHTML: '', title: '' };
    const body = { dataset: { configured: 'false' } };
    const ctx = vm.createContext({ document: { body } });
    vm.runInContext(fn('renderIrisStatusBadge'), ctx);
    ctx.renderIrisStatusBadge(badge, { running: false });
    assert.match(badge.innerHTML, /IRIS se abre al terminar/);
    body.dataset.configured = 'true';
    ctx.renderIrisStatusBadge(badge, { running: false });
    assert.match(badge.innerHTML, /IRIS detenida/);
    assert.doesNotMatch(html.slice(html.indexOf('id="iris-status-badge"'), html.indexOf('id="manual-link"')), /detenida/);
});

test('point 10: after choosing the appearance the welcome goes on instead of starting again', () => {
    const update = fn('updateUI');
    const block = update.slice(update.indexOf('theme_chosen_first'), update.indexOf('const configured'));
    assert.match(block, /Apariencia lista\. Sigamos\./);
    assert.match(block, /Continuar/);
    // The nodes it rewrites exist, and only a chosen appearance rewrites them.
    assert.match(html, /<div class="installer-hero">[\s\S]*?<h2>Preparar IRIS OS<\/h2>[\s\S]*?data-runtime-text="hero-copy"/);
    assert.match(html, /<div class="setup-welcome-actions">\s*<button class="btn-primary btn-gold"/);
});
