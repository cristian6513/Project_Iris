// Genera los PDF de ejemplo de las pruebas (ui/sample.js, con pdf-lib incluido en ui/).
// Uso: node tests/fixtures/make-sample.mjs → tests/fixtures/ejemplo.pdf, anexo.pdf, roto.pdf
// protegido.pdf no se genera aquí: ver TESTING.md.
import { writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { sample, anexo } from '../../ui/sample.js';

const here = path.dirname(fileURLToPath(import.meta.url));

await writeFile(path.join(here, 'ejemplo.pdf'), await sample());
await writeFile(path.join(here, 'anexo.pdf'), await anexo());
// Un archivo que dice ser PDF pero está roto (para el mensaje de error).
await writeFile(path.join(here, 'roto.pdf'), '%PDF-1.7\n1 0 obj << /Type /Catalog >>\ngarbage without xref\n');
console.log('ok: ejemplo.pdf, anexo.pdf, roto.pdf');
