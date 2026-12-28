// node --test tests/js — textos de «Avisar a Iris» según la respuesta de askIris.
import test from 'node:test';
import assert from 'node:assert/strict';
import { askOutcome, askErrorOutcome, ASK_SENT_TEXT, ASK_OFFLINE_TEXT } from '../../ui/model.js';

test('askOutcome: enviado, cancelado y sin conexión', () => {
  assert.deepEqual(askOutcome({ sent: true }), { kind: 'sent', text: ASK_SENT_TEXT });
  assert.deepEqual(askOutcome({ sent: false, reason: 'cancelled' }), { kind: 'cancelled', text: 'Envío cancelado.' });
  assert.deepEqual(askOutcome({ sent: false, reason: 'offline' }), { kind: 'offline', text: ASK_OFFLINE_TEXT });
  assert.equal(ASK_OFFLINE_TEXT, 'Iris no está conectada ahora; revisa el chat.');
});

test('askOutcome: muestra el motivo de IRIS y nunca «(refused)»', () => {
  for (const field of ['message', 'detail', 'error', 'reason_text']) {
    const r = askOutcome({ sent: false, reason: 'refused', [field]: '  Espera   un poco. ' });
    assert.deepEqual(r, { kind: 'error', text: 'Iris no lo aceptó: Espera un poco.' }, field);
  }
  const plain = askOutcome({ sent: false, reason: 'refused' });
  assert.equal(plain.kind, 'error');
  assert.doesNotMatch(plain.text, /\(refused\)|refused/);
  assert.match(plain.text, /mira el chat/);
  for (const reason of ['gesture', 'disabled', 'busy']) {
    assert.doesNotMatch(askOutcome({ sent: false, reason }).text, new RegExp(`\\(${reason}\\)`));
  }
  const long = askOutcome({ sent: false, reason: 'refused', message: 'x'.repeat(400) });
  assert.ok(long.text.length <= 'Iris no lo aceptó: '.length + 160);
  assert.equal(askOutcome({ sent: false, reason: 'raro' }).text, 'No se pudo enviar (raro).');
  assert.equal(askOutcome(undefined).text, 'No se pudo enviar.');
  assert.equal(askOutcome({ sent: false, reason: 'refused', message: 42 }).text,
    'Iris no aceptó el mensaje; mira el chat para saber por qué.');
});

test('askErrorOutcome: prefijo «No se pudo enviar:»', () => {
  assert.deepEqual(askErrorOutcome(new Error('Iris no está disponible.')), { kind: 'error', text: 'No se pudo enviar: Iris no está disponible.' });
  assert.equal(askErrorOutcome('texto').text, 'No se pudo enviar: texto');
  assert.equal(askErrorOutcome(undefined).text, 'No se pudo enviar.');
});
