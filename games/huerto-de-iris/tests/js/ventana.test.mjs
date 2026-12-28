// El diseño estrecho depende del ancho de la ventana de la app. Con @media (max-width) dependía
// del monitor: una ventana pequeña en una pantalla grande no se adaptaba nunca.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const css = readFileSync(new URL('../../ui/style.css', import.meta.url), 'utf8');

test('la ventana estrecha se mide con el contenedor de la app', () => {
  assert.doesNotMatch(css, /@media[^{]*\((max|min)-width/);
  assert.match(css, /@container[^{]*max-width/);
  const root = [...css.matchAll(/(^|\n)\.hi-root \{([^}]*)\}/g)].map((m) => m[2]).join('\n');
  assert.match(root, /container(-type)?:[^;]*inline-size/);
});

test('«Copias y datos» se lee: fondo opaco', () => {
  const panel = css.match(/\.iris-data-panel \{([^}]*)\}/)[1];
  assert.doesNotMatch(panel, /background:\s*var\(--os-panel/); // en IRIS es vidrio translúcido
  assert.match(panel, /background:color-mix\(in srgb,#120d1a/);
});
