// Aspecto del widget: botón del mismo tamaño que el resto y turno en español completo.
import test from 'node:test'; import assert from 'node:assert/strict'; import { readFileSync } from 'node:fs';
const read = (n) => readFileSync(new URL(`../../ui/${n}`, import.meta.url), 'utf8');
test('el botón «Abrir» no es más grande que el texto del widget', () => {
  assert.match(read('widget.css').match(/\.icw-root button \{[^}]*\}/)[0], /font-size: 12px/);
});
test('el turno se lee igual que en la ventana', () => {
  assert.match(read('widget.js'), /'Turno de las blancas' : 'Turno de las negras'/);
  assert.match(read('model.js'), /'Turno de las blancas' : 'Turno de las negras'/);
});
