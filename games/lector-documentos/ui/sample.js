/**
 * Documento de ejemplo (Word .docx) creado al vuelo con texto propio,
 * para probar el lector sin tener un archivo a mano. Sin recursos externos.
 */
import { writeZip } from './formats/zip.js';

const W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main';
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const run = (t, b = false) => `<w:r>${b ? '<w:rPr><w:b/></w:rPr>' : ''}<w:t xml:space="preserve">${esc(t)}</w:t></w:r>`;
const para = (t, lvl = 0) => `<w:p>${lvl ? `<w:pPr><w:outlineLvl w:val="${lvl - 1}"/></w:pPr>` : ''}${Array.isArray(t) ? t.join('') : run(t)}</w:p>`;
const cell = (t, b = false) => `<w:tc><w:p>${run(t, b)}</w:p></w:tc>`;
const row = (cells, b = false) => `<w:tr>${cells.map((c) => cell(c, b)).join('')}</w:tr>`;

export const SAMPLE_NAME = 'ejemplo-ciclo-del-agua.docx';

export function sample() {
  const body = [
    para('El ciclo del agua', 1),
    para([run('Este es un documento de ejemplo creado por '), run('Lector de documentos', true), run('. Prueba a seleccionar una frase y pulsar «Explícame esto», o abre el panel de Iris para pedir un resumen o un quiz.')]),
    para('Las cuatro etapas', 2),
    para([run('Evaporación: ', true), run('el calor del sol convierte en vapor el agua de mares, ríos y lagos. Las plantas también aportan vapor por transpiración.')]),
    para([run('Condensación: ', true), run('al subir, el vapor se enfría y forma gotas diminutas que se agrupan en nubes.')]),
    para([run('Precipitación: ', true), run('cuando las gotas pesan demasiado, caen como lluvia, nieve o granizo.')]),
    para([run('Escorrentía e infiltración: ', true), run('el agua corre por la superficie hacia ríos y mares o se filtra en el suelo y forma acuíferos.')]),
    para('Dónde está el agua de la Tierra', 2),
    `<w:tbl>${row(['Depósito', 'Parte aproximada'], true)}${row(['Océanos', '97 %'])}${row(['Hielo y glaciares', '2 %'])}${row(['Aguas subterráneas', 'menos del 1 %'])}${row(['Ríos, lagos y atmósfera', 'una fracción muy pequeña'])}</w:tbl>`,
    para('Por qué importa', 2),
    para('El ciclo del agua reparte calor por el planeta, limpia el agua de forma natural y hace posible la agricultura. Cuidar los bosques y los acuíferos ayuda a que el ciclo siga funcionando.'),
  ].join('');
  const files = [
    ['[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'],
    ['_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'],
    ['word/document.xml', `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="${W}"><w:body>${body}<w:sectPr/></w:body></w:document>`],
  ];
  return writeZip(files);
}
