/**
 * Lector PDF — PDF de ejemplo generados con pdf-lib (textos propios de esta app,
 * sin contenido de terceros). Lo usa el botón «Probar con un PDF de ejemplo» y
 * tests/fixtures/make-sample.mjs. Se carga solo cuando hace falta.
 */
import { PDFDocument, StandardFonts, rgb } from './pdf-lib.min.js';

const FIXED = new Date('2026-10-31T12:00:00Z');

const PAGES = [
  ['El ciclo del agua', [
    'El agua de la Tierra está siempre en movimiento. Pasa del mar al aire,',
    'del aire a las montañas y de las montañas otra vez al mar. A ese viaje',
    'sin fin lo llamamos ciclo del agua. En esta guía de ejemplo verás sus',
    'cuatro etapas principales: evaporación, condensación, precipitación y',
    'escorrentía. Cada etapa depende de la energía del Sol y de la gravedad.',
    '',
    'Idea clave: el agua no se crea ni se pierde; cambia de estado y de lugar.',
  ]],
  ['1. Evaporación', [
    'El Sol calienta la superficie de mares, lagos y ríos. Parte del agua',
    'líquida se convierte en vapor y sube a la atmósfera. Las plantas también',
    'liberan vapor por sus hojas: a eso se le llama transpiración.',
    '',
    'Dato: los océanos aportan la mayor parte del vapor del planeta.',
  ]],
  ['2. Condensación y nubes', [
    'Al subir, el vapor se enfría. Cuando el aire no puede guardar más vapor,',
    'este se condensa en gotas diminutas alrededor de partículas de polvo.',
    'Millones de esas gotas juntas forman las nubes y la niebla.',
    '',
    'Dato: una nube pequeña puede contener cientos de toneladas de agua.',
  ]],
  ['3. Precipitación y escorrentía', [
    'Las gotas chocan, se unen y crecen. Cuando pesan demasiado, caen como',
    'lluvia, nieve o granizo. Una parte del agua corre por la superficie',
    'hasta los ríos (escorrentía) y otra se filtra en el suelo y alimenta',
    'los acuíferos. Tarde o temprano, el agua vuelve al mar y el ciclo sigue.',
    '',
    'Para pensar: ¿qué etapa ves más a menudo desde tu ventana?',
  ]],
];

export async function sample() {
  const doc = await PDFDocument.create();
  doc.setTitle('Guía de ejemplo: el ciclo del agua');
  doc.setAuthor('Lector PDF (ejemplo de pruebas)');
  doc.setCreationDate(FIXED);
  doc.setModificationDate(FIXED);
  const font = await doc.embedFont(StandardFonts.Helvetica);
  const bold = await doc.embedFont(StandardFonts.HelveticaBold);
  PAGES.forEach(([title, lines], i) => {
    const page = doc.addPage([595, 842]);
    page.drawRectangle({ x: 0, y: 792, width: 595, height: 50, color: rgb(0.11, 0.55, 0.62) });
    page.drawText('Lector PDF · documento de ejemplo', { x: 40, y: 810, size: 12, font: bold, color: rgb(1, 1, 1) });
    page.drawText(title, { x: 50, y: 730, size: 24, font: bold, color: rgb(0.1, 0.12, 0.18) });
    lines.forEach((line, j) => page.drawText(line, { x: 50, y: 690 - j * 20, size: 12, font, color: rgb(0.15, 0.17, 0.22) }));
    // Ilustración sencilla: olas, nube y gotas dibujadas con formas.
    const cy = 380;
    page.drawEllipse({ x: 300, y: cy + 90, xScale: 90, yScale: 36, color: rgb(0.86, 0.9, 0.95), borderColor: rgb(0.5, 0.6, 0.7), borderWidth: 1 });
    for (let k = 0; k < 5; k++) page.drawCircle({ x: 250 + k * 25, y: cy + 30 - (k % 2) * 12, size: 5, color: rgb(0.25, 0.55, 0.9) });
    page.drawRectangle({ x: 120, y: cy - 60, width: 360, height: 40, color: rgb(0.2, 0.5, 0.8), opacity: 0.8 });
    page.drawCircle({ x: 470, y: cy + 160, size: 28, color: rgb(0.98, 0.8, 0.2) });
    page.drawText(`Página ${i + 1} de ${PAGES.length + 1}`, { x: 260, y: 40, size: 10, font, color: rgb(0.35, 0.38, 0.45) });
  });
  // Página con formulario (AcroForm)
  const page = doc.addPage([595, 842]);
  page.drawText('Ficha de lectura', { x: 50, y: 760, size: 24, font: bold, color: rgb(0.1, 0.12, 0.18) });
  page.drawText('Rellena esta ficha para practicar con los campos de formulario.', { x: 50, y: 730, size: 12, font });
  const form = doc.getForm();
  page.drawText('Nombre:', { x: 50, y: 680, size: 12, font });
  const name = form.createTextField('nombre');
  name.addToPage(page, { x: 150, y: 670, width: 300, height: 24 });
  page.drawText('Curso:', { x: 50, y: 630, size: 12, font });
  const curso = form.createDropdown('curso');
  curso.addOptions(['Primero', 'Segundo', 'Tercero']);
  curso.addToPage(page, { x: 150, y: 620, width: 160, height: 24 });
  page.drawText('Terminé la lectura', { x: 80, y: 585, size: 12, font });
  const done = form.createCheckBox('terminado');
  done.addToPage(page, { x: 50, y: 580, width: 18, height: 18 });
  page.drawText('Me pareció:', { x: 50, y: 540, size: 12, font });
  const nivel = form.createRadioGroup('nivel');
  ['facil', 'normal', 'dificil'].forEach((v, k) => {
    nivel.addOptionToPage(v, page, { x: 150 + k * 110, y: 535, width: 16, height: 16 });
    page.drawText(['Fácil', 'Normal', 'Difícil'][k], { x: 172 + k * 110, y: 538, size: 12, font });
  });
  page.drawText('Comentario:', { x: 50, y: 495, size: 12, font });
  const nota = form.createTextField('comentario');
  nota.enableMultiline();
  nota.addToPage(page, { x: 150, y: 420, width: 380, height: 90 });
  page.drawText(`Página ${PAGES.length + 1} de ${PAGES.length + 1}`, { x: 260, y: 40, size: 10, font, color: rgb(0.35, 0.38, 0.45) });
  return doc.save({ useObjectStreams: false });
}

export async function anexo() {
  const doc = await PDFDocument.create();
  doc.setTitle('Anexo de ejemplo: glosario');
  doc.setCreationDate(FIXED);
  doc.setModificationDate(FIXED);
  const font = await doc.embedFont(StandardFonts.Helvetica);
  const bold = await doc.embedFont(StandardFonts.HelveticaBold);
  const words = [['Acuífero', 'agua guardada bajo tierra, entre rocas y arena.'], ['Vapor', 'agua en estado gaseoso.'], ['Granizo', 'bolitas de hielo que caen de algunas nubes.']];
  for (let i = 0; i < 2; i++) {
    const page = doc.addPage([595, 842]);
    page.drawText(`Anexo · glosario (${i + 1}/2)`, { x: 50, y: 760, size: 22, font: bold, color: rgb(0.45, 0.2, 0.5) });
    words.forEach(([w, d], j) => page.drawText(`${w}: ${d}`, { x: 50, y: 710 - j * 24, size: 12, font }));
  }
  return doc.save({ useObjectStreams: false });
}

