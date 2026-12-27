import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { REPORT_FORM, connectReportButtons, reportCard, reportFormReady, reportUrl, windowsName } from '../../face/js/problem_report.js';

const FORM = { id: `1FAIpQL${'x'.repeat(40)}`, technical: '123456789' };
const nav = (platform, platformVersion) => ({ userAgentData: { getHighEntropyValues: async () => ({ platform, platformVersion }) } });

test('the form opens with the version and Windows in its field, and nothing else', () => {
    const url = new URL(reportUrl({ version: '0.9.16', windows: 'Windows 11' }, FORM));
    assert.equal(url.origin + url.pathname, `https://docs.google.com/forms/d/e/${FORM.id}/viewform`);
    assert.deepEqual([...url.searchParams], [['usp', 'pp_url'], ['entry.123456789', 'IRIS 0.9.16 · Windows 11']]);
    assert.equal(new URL(reportUrl({}, FORM)).searchParams.get('entry.123456789'), 'IRIS sin versión');
});

test('Windows 10 and 11 are told apart; another browser is not guessed', async () => {
    assert.equal(await windowsName(nav('Windows', '19.0.0')), 'Windows 11');
    assert.equal(await windowsName(nav('Windows', '10.0.0')), 'Windows 10');
    for (const other of [nav('Linux', '6.8'), nav('Windows', ''), {}, undefined]) assert.equal(await windowsName(other), '');
});

test('without a form, or with a wrong one, there is no card, no address and no listener', () => {
    for (const form of [{}, { id: '', technical: '' }, { ...FORM, id: 'https://example.test/x' }, { ...FORM, technical: 'entry.1' }]) {
        assert.equal(reportFormReady(form), false);
        assert.equal(reportCard('x', form), '');
        assert.equal(reportUrl({ version: '1' }, form), '');
        connectReportButtons({ addEventListener: () => assert.fail('no listener') }, { form });
    }
});

test('the card says where it goes and one click opens it once', async () => {
    const html = reportCard('settings-report', FORM);
    assert.match(html, /formulario de Google/); assert.match(html, /tú lo envías/); assert.match(html, /No añade tus conversaciones, archivos ni claves/);
    let click; const opened = [];
    connectReportButtons({ addEventListener: (type, run) => { assert.equal(type, 'click'); click = run; } },
        { version: () => '0.9.16', open: (url) => opened.push(url), nav: nav('Windows', '15.0.0'), form: FORM });
    await new Promise((resolve) => setTimeout(resolve, 0));
    click({ target: { closest: () => null } }); assert.equal(opened.length, 0);
    click({ target: { closest: (selector) => selector === '[data-report-problem]' } });
    assert.deepEqual(opened, [reportUrl({ version: '0.9.16', windows: 'Windows 11' }, FORM)]);
});

test('Ajustes and Diagnóstico show it, and the privacy page tells it when there is a form', () => {
    const shell = readFileSync(new URL('../../face/js/hermes_activity.js', import.meta.url), 'utf8');
    assert.match(shell, /\$\{reportCard\('settings-report'\)\}/); assert.match(shell, /\$\{reportCard\('doctor-report'\)\}/);
    const page = readFileSync(new URL('../../pagina-iris/privacidad/index.html', import.meta.url), 'utf8');
    if (reportFormReady(REPORT_FORM)) assert.match(page, /Reportar un problema/);
});
