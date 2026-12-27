// El diseño estrecho depende del ancho de la ventana de la app. Con @media (max-width) dependía
// del monitor: una ventana pequeña en una pantalla grande no se adaptaba nunca.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import { openDocument } from '../../ui/formats/detect.js';
import { buildAsk } from '../../ui/model.js';

const css = readFileSync(new URL('../../ui/style.css', import.meta.url), 'utf8');

test('la ventana estrecha se mide con el contenedor de la app', () => {
  assert.doesNotMatch(css, /@media[^{]*\((max|min)-width/);
  assert.match(css, /@container[^{]*max-width/);
  const root = [...css.matchAll(/(^|\n)\.ld-root \{([^}]*)\}/g)].map((m) => m[2]).join('\n');
  assert.match(root, /container(-type)?:[^;]*inline-size/);
});

test('«Copias y datos» se lee: fondo opaco', () => {
  const panel = css.match(/\.iris-data-panel \{([^}]*)\}/)[1];
  assert.doesNotMatch(panel, /background:\s*var\(--os-panel/); // en IRIS es vidrio translúcido
  assert.match(panel, /background:color-mix\(in srgb,#120d1a/);
});

test('«Lectura sin distracciones» se lee encima de una página blanca', () => {
  const pill = css.match(/\.ld-root \.ld-reading-focus \{([^}]*)\}/)[1];
  assert.doesNotMatch(pill, /background: var\(--ld-panel\)/); // en IRIS es vidrio: texto claro sobre papel blanco
});

test('las notas del orador llevan el color de texto de la app, no el de la diapositiva', () => {
  assert.match(css.match(/\.ld-notes \{([^}]*)\}/)[1], /color: var\(--ld-text\)/);
});

test('un documento dañado se explica sin palabras técnicas', async () => {
  const bytes = new Uint8Array(readFileSync(new URL('../fixtures/danado.docx', import.meta.url)));
  await assert.rejects(() => openDocument(bytes, 'danado.docx'), (e) => {
    assert.match(e.message, /dañado o incompleto/); assert.doesNotMatch(e.message, /ZIP|directorio/); return true;
  });
});

test('lo que ve la persona al avisar a Iris no lleva nombres técnicos', () => {
  for (const tipo of ['resumen', 'explicacion', 'quiz']) {
    const ask = buildAsk(tipo, { pedido: 'p1', doc: 'd1', nombre: 'Tema.txt', paginas: 3, pagina: 2, donde: 'párrafo 2', formato: 'txt', seleccion: 'Un texto', cantidad: 5 });
    assert.ok(ask, tipo);
    assert.doesNotMatch(ask.text, /guardar_|leer_|pedido|los datos/);
    assert.match(ask.text, /en la app/);
    assert.match(JSON.stringify(ask.data), /guardar_/);
    assert.equal(ask.data.pedido, 'p1');
  }
});

test('el botón flotante no tapa el final de las respuestas de Iris', () => {
  const css = readFileSync(new URL('../../ui/style.css', import.meta.url), 'utf8');
  assert.match(css, /\.ld-side \{ padding-bottom: 7\dpx; \}/);
});
