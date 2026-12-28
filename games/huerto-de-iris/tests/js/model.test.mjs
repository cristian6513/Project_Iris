// node --test tests/js — reglas de la ventana: navigate(), askIris y resumen del widget.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseNavigate, buildAsk, widgetSummary, formatRemaining, formatGrow, liveRemaining, liveProgress,
  counts, CROP_IDS, CROP_COLORS, CROP_NAMES,
  askOutcome, askErrorOutcome, missingNotices, missingNoticeText, ASK_OFFLINE_TEXT,
} from '../../ui/model.js';
import { askProblem, sdkJsonBytes } from '../../ui/sdk.js';
import { backendState } from './state.mjs';

const P = (plot, crop = 'chispa', by = 'persona') => ['plant', { plot, crop, by }];

test('parseNavigate: {}, { plot }, { section } o ambos; lo demás se ignora', () => {
  assert.deepEqual(parseNavigate(undefined), {});
  assert.deepEqual(parseNavigate({}), {});
  assert.deepEqual(parseNavigate({ plot: 3 }), { plot: 3 });
  assert.deepEqual(parseNavigate({ section: 'tienda' }), { section: 'tienda' });
  assert.deepEqual(parseNavigate({ plot: 6, section: 'mejoras' }), { plot: 6, section: 'mejoras' });
  for (const bad of ['x', 1, [], { plot: 0 }, { plot: 7 }, { plot: '2' }, { plot: 1.5 }, { section: 'jardin' },
    { plot: 1, extra: true }, Object.create({ plot: 1 })]) {
    assert.equal(parseNavigate(bad), null, JSON.stringify(bad));
  }
});

test('formatos de tiempo en español', () => {
  assert.equal(formatRemaining(0), 'lista');
  assert.equal(formatRemaining(30), 'menos de 1 min');
  assert.equal(formatRemaining(61), '2 min');
  assert.equal(formatRemaining(3600), '1 h');
  assert.equal(formatRemaining(3900), '1 h 05 min');
  assert.equal(formatGrow(120), '2 min');
  assert.equal(formatGrow(6 * 3600), '6 h');
});

test('cultivos: mismos ids, nombres y colores que el backend', () => {
  const st = backendState();
  assert.deepEqual(st.crops.map((c) => c.id), [...CROP_IDS]);
  for (const c of st.crops) {
    assert.equal(CROP_NAMES[c.id], c.name);
    assert.match(CROP_COLORS[c.id], /^#[0-9a-f]{6}$/);
  }
});

test('tiempo local con desfase de reloj', () => {
  const st = backendState([P(1)]);
  const p = st.plots[0];
  const offset = st.now_ms - 1000; // el reloj local va «1000 ms» en este ejemplo
  assert.equal(liveRemaining(p, offset, 1000), 120);
  assert.equal(liveRemaining(p, offset, 61000), 60);
  assert.ok(Math.abs(liveProgress(p, offset, 61000) - 0.5) < 0.01);
  assert.equal(liveRemaining(p, offset, 999999), 0);
  assert.equal(liveProgress(p, offset, 999999), 1);
  assert.equal(liveRemaining(st.plots[1], offset, 1000), 0);
});

test('buildAsk: texto y datos válidos para askIris', () => {
  const st = backendState([P(1), P(2), ['advance', 200], P(3)]);
  assert.deepEqual(counts(st), { ready: 2, growing: 1, empty: 3 });
  const a = buildAsk(st);
  assert.equal(askProblem(a), null);
  assert.match(a.text, /^Mira mi Huerto de Iris: 2 listas para cosechar, 1 creciendo, 3 vacías\./);
  assert.match(a.text, /cuidado diario/);
  assert.ok(a.text.length <= 300 && !a.text.startsWith('/'));
  assert.equal(a.data.app, 'huerto-de-iris');
  assert.equal(a.data.parcelas.length, 6);
  assert.deepEqual(a.data.parcelas[2], { n: 3, cultivo: 'chispa', etapa: 'semilla', faltan_min: 2, regada: false });
  assert.ok(sdkJsonBytes(a.data) <= 4096);
  assert.equal(buildAsk(null), null);
  assert.equal(buildAsk({}), null);
});

test('buildAsk recorta datos si un estado raro pasa de 4096 bytes', () => {
  const st = backendState();
  const huge = { ...st, seeds: Object.fromEntries(CROP_IDS.map((c) => [c, 1])), basket: {} };
  // Forzamos un estado enorme con nombres de mejoras muy largos.
  huge.upgrades = Object.fromEntries(Array.from({ length: 60 }, (_, i) => [`m${i}${'ñ'.repeat(40)}`, true]));
  const a = buildAsk(huge);
  assert.ok(a === null || sdkJsonBytes(a.data) <= 4096);
});

test('widgetSummary: firma estable si nada cambia y distinta si algo cambia', () => {
  const a = backendState([P(1)]);
  const off = a.now_ms - 1000;
  const w1 = widgetSummary(a, off, 1000);
  const w2 = widgetSummary(JSON.parse(JSON.stringify(a)), off, 1500);
  assert.equal(w1.sig, w2.sig);
  assert.equal(w1.nextText, 'Chispa de rocío en 2 min');
  assert.equal(w1.firstReady, 0);
  const b = backendState([P(1), ['advance', 200]]);
  const w3 = widgetSummary(b, b.now_ms, 0);
  assert.notEqual(w3.sig, w1.sig);
  assert.equal(w3.ready, 1);
  assert.equal(w3.firstReady, 1);
});

test('askOutcome: enviado, cancelado, offline y el motivo que da IRIS', () => {
  assert.equal(askOutcome({ sent: true }).kind, 'sent');
  assert.deepEqual(askOutcome({ sent: false, reason: 'cancelled' }), { kind: 'cancelled', text: 'Envío cancelado.' });
  const off = askOutcome({ sent: false, reason: 'offline' });
  assert.equal(off.kind, 'offline');
  assert.equal(off.text, ASK_OFFLINE_TEXT);
  assert.doesNotMatch(off.text, /no se pudo|error|fall/i);
  // IRIS explica el rechazo: se muestra su texto, no «(refused)»
  for (const field of ['message', 'detail', 'error', 'reason_text']) {
    const out = askOutcome({ sent: false, reason: 'refused', [field]: '  Has enviado muchos mensajes seguidos.  ' });
    assert.deepEqual(out, { kind: 'error', text: 'Iris no lo aceptó: Has enviado muchos mensajes seguidos.' }, field);
  }
  const bare = askOutcome({ sent: false, reason: 'refused' });
  assert.doesNotMatch(bare.text, /\(refused\)/);
  assert.match(bare.text, /no aceptó/);
  assert.match(askOutcome({ sent: false, reason: 'raro_nuevo' }).text, /raro_nuevo/);
  assert.equal(askOutcome(null).text, 'No se pudo enviar.');
  assert.ok(askOutcome({ sent: false, reason: 'refused', message: 'x'.repeat(500) }).text.length < 200);
  assert.equal(askErrorOutcome(new Error('Hace falta un gesto')).text, 'No se pudo enviar: Hace falta un gesto');
  assert.equal(askErrorOutcome(undefined).text, 'No se pudo enviar.');
});

test('missingNotices: avisos pedidos que IRIS no tiene en scheduledNotices()', () => {
  const s = backendState([['buy_seeds', { crop: 'nubecilla', amount: 1 }], P(1, 'nubecilla'), P(2, 'chispa')]);
  assert.equal(s.plots[0].notice, true);
  assert.equal(s.plots[1].notice, false);   // Chispa: sin aviso, a propósito
  const now = s.now_ms;
  assert.deepEqual(missingNotices(s, new Map([['parcela_1', s.plots[0].ready_at_ms]]), 0, now), []);
  assert.deepEqual(missingNotices(s, new Map(), 0, now), [1]);
  // a punto de madurar ya no se avisa de nada
  assert.deepEqual(missingNotices(s, new Map(), 0, s.plots[0].ready_at_ms - 3000), []);
  assert.deepEqual(missingNotices(null, new Map()), []);
  assert.match(missingNoticeText([1]), /aviso de la parcela 1 /);
  assert.match(missingNoticeText([2, 4, 5]), /parcelas 2, 4 y 5/);
  assert.equal(missingNoticeText([]), '');
});
