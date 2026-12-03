import test, { mock } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { BackgroundApprovalRequests, BackgroundTaskBar, normalizeBackgroundTasks }
    from '../../face/js/background_task_bar.js';

class Node {
    constructor(tag) { Object.assign(this, { tagName: tag.toUpperCase(), children: [], listeners: {}, attributes: {},
        dataset: {}, textContent: '', className: '', disabled: false, parentNode: null }); }
    append(...nodes) { for (const node of nodes) { node.parentNode = this; this.children.push(node); } }
    insertBefore(node, before) { node.parentNode = this; this.children.splice(this.children.indexOf(before), 0, node); }
    remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(c => c !== this); this.parentNode = null; }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    click() { if (!this.disabled) (this.listeners.click || []).forEach(fn => fn({})); }
}
const doc = { createElement: tag => new Node(tag) };
const ID = 'a'.repeat(32);
const task = (state = 'running', extra = {}) => ({ tasks: [{ id: ID, title: 'revisar noticias', state, ...extra }] });

test('only well-formed active tasks are shown, without request or result text', () => {
    assert.deepEqual(normalizeBackgroundTasks({ tasks: [
        { id: ID, title: ' revisar noticias ', state: 'running', request: 'privado', result: 'x' },
        { id: 'no-hex', title: 't', state: 'running' }, { id: 'b'.repeat(32), title: 't', state: 'completed' },
        { id: 'c'.repeat(32), title: '', state: 'running' }] }),
    [{ id: ID, title: 'revisar noticias', state: 'running' }]);
    assert.deepEqual(normalizeBackgroundTasks(null), []);
});

test('the bar says what Iris is working on, goes above the input and leaves when it ends', () => {
    const host = new Node('div'), input = new Node('div');
    host.append(input);
    const bar = new BackgroundTaskBar({ host, before: input, doc });
    bar.update(task());
    assert.equal(host.children[0], bar.node);
    assert.equal(bar.text.textContent, 'Trabajando en: revisar noticias');
    assert.equal(bar.node.attributes.role, 'status');
    assert.equal(bar.button.attributes['aria-label'], 'Cancelar la tarea en segundo plano «revisar noticias»');
    bar.update({ tasks: [] });
    assert.equal(bar.node, null);
    assert.deepEqual(host.children, [input]);
});

test('Cancelar asks Core once for that task and shows it is stopping', () => {
    const asked = [], host = new Node('div');
    const bar = new BackgroundTaskBar({ host, doc, onCancel: id => asked.push(id) });
    bar.update(task());
    bar.button.click();
    bar.button.click();
    assert.deepEqual(asked, [ID]);
    assert.equal(bar.button.disabled, true);
    assert.equal(bar.text.textContent, 'Cancelando: revisar noticias…');
    bar.update(task('running'));  // a refresh before Core answers keeps the stopping look
    assert.equal(bar.node.dataset.state, 'stopping');
    bar.update(task('stopping'));
    assert.equal(bar.text.textContent, 'Cancelando: revisar noticias…');
});

test('titles are text, never markup', () => {
    const bar = new BackgroundTaskBar({ host: new Node('div'), doc });
    bar.update({ tasks: [{ id: ID, title: '<img src=x onerror=alert(1)>', state: 'running' }] });
    assert.equal(bar.text.textContent, 'Trabajando en: <img src=x onerror=alert(1)>');
    assert.equal(bar.text.children.length, 0);
});

test('a start still being confirmed says so and can be cancelled', () => {
    const asked = [];
    const bar = new BackgroundTaskBar({ host: new Node('div'), doc, onCancel: id => asked.push(id) });
    bar.update(task('uncertain'));
    assert.equal(bar.text.textContent, 'Comprobando si empezó: revisar noticias');
    bar.button.click();
    assert.deepEqual(asked, [ID]);
    assert.equal(bar.text.textContent, 'Cancelando: revisar noticias…');
});

test('an unresolved start is released only after a second, explained click', () => {
    const released = [], cancelled = [];
    const bar = new BackgroundTaskBar({ host: new Node('div'), doc, onRelease: id => released.push(id),
        onCancel: id => cancelled.push(id) });
    bar.update(task('unresolved'));
    assert.equal(bar.text.textContent, 'Sin confirmar: «revisar noticias» puede seguir en el motor de IA');
    assert.equal(bar.button.textContent, 'Liberar');
    bar.button.click();
    assert.deepEqual(released, []);
    assert.equal(bar.text.textContent,
        'Si «revisar noticias» empezó, puede seguir en el motor de IA. ¿Liberar para otras tareas?');
    assert.equal(bar.button.textContent, 'Sí, liberar');
    bar.update(task('unresolved'));  // a refresh keeps the question open
    bar.button.click();
    assert.deepEqual(released, [ID]);
    assert.deepEqual(cancelled, []);
});

// ── QA 2026-12-02: the step the task is on, and IRIS OS' approval dialog ──

test('the step the task is on shows under its title, as text, and goes when it stops', () => {
    const bar = new BackgroundTaskBar({ host: new Node('div'), doc });
    bar.update(task('running', { step: '  Usando la consola:\n steamcmd +app_update 376030 <b>x</b>' }));
    assert.equal(bar.text.textContent, 'Trabajando en: revisar noticias');
    assert.equal(bar.stepText.textContent, 'Usando la consola: steamcmd +app_update 376030 <b>x</b>');
    assert.equal(bar.stepText.hidden, false);
    assert.equal(bar.stepText.children.length, 0);
    assert.equal(bar.stepText.className, 'background-task-step');
    bar.update(task('running'));  // no step yet
    assert.equal(bar.stepText.hidden, true);
    assert.equal(bar.stepText.textContent, '');
    bar.update(task('running', { step: 'Buscando en la web: precios' }));
    bar.button.click();
    assert.equal(bar.stepText.hidden, true);  // a task being cancelled shows no step
});

test('a step is clipped and only text steps are kept', () => {
    assert.equal(normalizeBackgroundTasks(task('running', { step: 'a'.repeat(200) }))[0].step.length, 90);
    assert.deepEqual(normalizeBackgroundTasks(task('running', { step: 42 }))[0],
        { id: ID, title: 'revisar noticias', state: 'running' });
    assert.equal('step' in normalizeBackgroundTasks(task('running', { step: '   ' }))[0], false);
});

test('a task waiting for an approval says so and can still be cancelled', () => {
    const asked = [];
    const bar = new BackgroundTaskBar({ host: new Node('div'), doc, onCancel: id => asked.push(id) });
    bar.update(task('approval', { step: 'Usando la consola: rm -rf build' }));
    assert.equal(bar.node.dataset.state, 'approval');
    assert.equal(bar.text.textContent, 'Esperando tu permiso: revisar noticias');
    assert.equal(bar.stepText.textContent, 'Responde el aviso de IRIS OS para seguir');
    assert.equal(bar.button.disabled, false);
    bar.button.click();
    assert.deepEqual(asked, [ID]);
    assert.equal(bar.text.textContent, 'Cancelando: revisar noticias…');
});

function dialogs({ fail = false } = {}) {
    const calls = [];
    const confirm = options => new Promise((resolve, reject) => {
        calls.push({ options, resolve, reject });
        options.signal?.addEventListener('abort', () => resolve(false), { once: true });
        if (fail) reject(new Error('no DOM'));
    });
    return { calls, confirm };
}
const REQUEST = {
    request_id: 'r1', title: 'Permiso para una tarea en segundo plano',
    message: 'Para la tarea «servidor de ARK», el agente de apoyo quiere ejecutar algo que el motor de IA marcó '
        + 'para pedir permiso: «steamcmd +app_update 376030».',
    icon: 'permissions', tone: 'danger', confirm_label: 'Permitir una vez', cancel_label: 'No', timeout_s: 180,
};

test('an approval opens one IRIS OS dialog and sends one answer', async () => {
    const sent = [], { calls, confirm } = dialogs();
    const approvals = new BackgroundApprovalRequests({ send: answer => sent.push(answer), confirm, doc: null });
    const done = approvals.handle(REQUEST);
    approvals.handle(REQUEST);  // the same request again: no second dialog
    assert.equal(calls.length, 1);
    const { options } = calls[0];
    assert.equal(options.title, 'Permiso para una tarea en segundo plano');
    assert.match(options.message, /«steamcmd \+app_update 376030»/);
    assert.equal(options.confirmLabel, 'Permitir una vez');
    assert.equal(options.cancelLabel, 'No');
    assert.equal(options.tone, 'danger');
    assert.equal(options.icon, 'permissions');
    assert.equal(options.details, undefined);
    assert.ok(options.signal instanceof AbortSignal);
    calls[0].resolve(true);
    await done;
    assert.deepEqual(sent, [{ request_id: 'r1', confirmed: true }]);
    assert.equal(approvals.active.size, 0);
});

test('«No» is sent as no; a dialog Core closed sends nothing', async () => {
    const sent = [], { calls, confirm } = dialogs();
    const approvals = new BackgroundApprovalRequests({ send: answer => sent.push(answer), confirm, doc: null });
    const no = approvals.handle({ ...REQUEST, request_id: 'r2' });
    calls[0].resolve(false);
    await no;
    const moved = approvals.handle({ ...REQUEST, request_id: 'r3' });
    approvals.cancel('r3');  // the run no longer waits for it
    await moved;
    const first = approvals.handle({ ...REQUEST, request_id: 'r4' });
    const second = approvals.handle({ ...REQUEST, request_id: 'r5' });
    approvals.cancel();  // disconnected: every dialog closes
    await Promise.all([first, second]);
    calls[2].resolve(true);  // a late click after closing changes nothing
    assert.deepEqual(sent, [{ request_id: 'r2', confirmed: false }]);
    assert.ok(calls.slice(1).every(call => call.options.signal.aborted));
});

test('the whole command is under «Ver el comando completo», line breaks kept', () => {
    const { calls, confirm } = dialogs();
    const approvals = new BackgroundApprovalRequests({ send: () => {}, confirm, doc: null });
    approvals.handle({ ...REQUEST, request_id: 'd1',
        details: { label: 'Ver el comando completo', text: 'Expand-Archive server.zip\nStart-Process ark.exe' } });
    assert.deepEqual(calls[0].options.details,
        { label: 'Ver el comando completo', text: 'Expand-Archive server.zip\nStart-Process ark.exe' });
    approvals.handle({ ...REQUEST, request_id: 'd2', tone: 'default', details: { text: 'x'.repeat(5000) } });
    assert.equal(calls[1].options.details.text.length, 4000);
    assert.equal(calls[1].options.details.label, 'Ver el comando completo');
    assert.equal(calls[1].options.tone, 'default');
    approvals.cancel();
});

test('a dialog nobody answers closes on its own, never later than five minutes', async () => {
    mock.timers.enable({ apis: ['setTimeout'] });
    try {
        const sent = [], { calls, confirm } = dialogs();
        const approvals = new BackgroundApprovalRequests({ send: answer => sent.push(answer), confirm, doc: null });
        const quick = approvals.handle({ ...REQUEST, request_id: 't1', timeout_s: 2 });
        const long = approvals.handle({ ...REQUEST, request_id: 't2', timeout_s: 99999 });
        mock.timers.tick(1999);
        assert.equal(calls[0].options.signal.aborted, false);
        mock.timers.tick(1);
        await quick;
        assert.equal(calls[0].options.signal.aborted, true);
        mock.timers.tick(300000 - 2001);
        assert.equal(calls[1].options.signal.aborted, false);
        mock.timers.tick(1);
        await long;
        assert.equal(calls[1].options.signal.aborted, true);
        assert.deepEqual(sent, []);  // Core decides what an unanswered dialog means
    } finally {
        mock.timers.reset();
    }
});

test('a malformed request opens nothing, and a failed dialog answers no', async () => {
    const sent = [], { calls, confirm } = dialogs();
    const approvals = new BackgroundApprovalRequests({ send: answer => sent.push(answer), confirm, doc: null });
    for (const broken of [null, { ...REQUEST, request_id: '' }, { ...REQUEST, title: ' ' }, { ...REQUEST, message: '' }]) {
        await approvals.handle(broken);
    }
    assert.equal(calls.length, 0);
    const failing = dialogs({ fail: true });
    const other = new BackgroundApprovalRequests({ send: answer => sent.push(answer), confirm: failing.confirm, doc: null });
    await other.handle({ ...REQUEST, request_id: 'f1' });
    assert.deepEqual(sent, [{ request_id: 'f1', confirmed: false }]);
});

test('the desktop and the Companion show the dialog and say they can', () => {
    for (const path of ['../../face/js/app.js', '../../face/companion/companion.js']) {
        const source = readFileSync(new URL(path, import.meta.url), 'utf8');
        assert.match(source, /confirms_background_approvals: true/, path);
        assert.match(source, /case 'background_approval_request'/, path);
        assert.match(source, /case 'background_approval_cancel'/, path);
        assert.match(source, /'background_approval_answer'/, path);
        assert.match(source, /background_task_bar\.js\?v=4/, path);
    }
    const protocol = readFileSync(new URL('../../face/js/surface_protocol.js', import.meta.url), 'utf8');
    assert.match(protocol, /'confirms_background_approvals'/);
});
