// IRIS OS' dialog for a desktop action Iris asked for (core.desktop_actions).
import test from 'node:test';
import assert from 'node:assert/strict';
import { DesktopActionRequests, desktopActionNotice } from '../../face/js/desktop_actions.js';

const flush = async () => { for (let i = 0; i < 30; i += 1) await Promise.resolve(); };
const request = (id, extra = {}) => ({
    request_id: id, title: 'Iris quiere minimizar una ventana',
    message: 'Iris quiere minimizar «Sin título: Bloc de notas» (Notepad).', confirm_label: 'Permitir una vez',
    cancel_label: 'No', icon: 'desktop', tone: 'default', timeout_s: 60, ...extra,
});

function harness(confirm = async () => true) {
    const sent = [];
    const asked = [];
    const requests = new DesktopActionRequests({
        send: (answer) => sent.push(answer),
        confirm: async (options) => { asked.push(options); return confirm(options); },
        doc: null,
    });
    return { requests, sent, asked };
}

test('Core writes the dialog; one answer per request, a duplicate is ignored', async () => {
    const h = harness();
    await h.requests.handle(request('d-1'));
    assert.deepEqual(h.sent, [{ request_id: 'd-1', confirmed: true }]);
    const [options] = h.asked;
    assert.equal(options.title, 'Iris quiere minimizar una ventana');
    assert.equal(options.message, 'Iris quiere minimizar «Sin título: Bloc de notas» (Notepad).');
    assert.equal(options.confirmLabel, 'Permitir una vez');
    assert.equal(options.cancelLabel, 'No');
    assert.equal(options.icon, 'desktop');
    await h.requests.handle(request('d-1'));
    assert.equal(h.sent.length, 1);
});

test('a «No», a closed dialog or an error answers false, never true', async () => {
    for (const confirm of [async () => false, async () => undefined, async () => { throw new Error('x'); }]) {
        const h = harness(confirm);
        await h.requests.handle(request('d-2'));
        assert.deepEqual(h.sent, [{ request_id: 'd-2', confirmed: false }]);
    }
});

test('a dialog Core cancelled sends nothing, even if the person clicks later', async () => {
    let finish;
    const h = harness(() => new Promise((resolve) => { finish = resolve; }));
    const running = h.requests.handle(request('d-3'));
    await flush();
    h.requests.cancel('d-3');
    finish(true);
    await running;
    assert.deepEqual(h.sent, []);
    assert.equal(h.asked[0].signal.aborted, true);
});

test('a new request replaces the open one; cancelling another id leaves it alone', async () => {
    const pending = [];
    const h = harness(() => new Promise((resolve) => pending.push(resolve)));
    const first = h.requests.handle(request('d-4'));
    await flush();
    h.requests.cancel('otro');
    assert.equal(h.asked[0].signal.aborted, false);
    const second = h.requests.handle(request('d-5'));
    await flush();
    assert.equal(h.asked[0].signal.aborted, true);
    pending.forEach((resolve) => resolve(true));
    await Promise.all([first, second]);
    assert.deepEqual(h.sent, [{ request_id: 'd-5', confirmed: true }]);
});

test('incomplete requests show nothing; unknown icons and tones fall back', async () => {
    const h = harness();
    await h.requests.handle({ request_id: 'd-6', title: '', message: 'x' });
    await h.requests.handle({ title: 't', message: 'm' });
    assert.deepEqual(h.asked, []);
    await h.requests.handle(request('d-7', { icon: '<img src=x>', tone: 'loud', confirm_label: '', cancel_label: '' }));
    assert.equal(h.asked[0].icon, 'permissions');
    assert.equal(h.asked[0].tone, 'default');
    assert.equal(h.asked[0].confirmLabel, 'Permitir una vez');
    assert.equal(h.asked[0].cancelLabel, 'No');
    await h.requests.handle(request('d-8', { tone: 'danger', icon: 'player' }));
    assert.equal(h.asked[1].tone, 'danger');
    assert.equal(h.asked[1].icon, 'player');
});

test('the notice is Core\'s line, trimmed', () => {
    assert.equal(desktopActionNotice({ text: '  Iris pulsó la tecla\nde silenciar. ' }), 'Iris pulsó la tecla de silenciar.');
    assert.equal(desktopActionNotice({}), '');
    assert.equal(desktopActionNotice({ text: 'x'.repeat(900) }).length, 400);
});
