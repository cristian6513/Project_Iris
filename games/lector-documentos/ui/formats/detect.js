/**
 * Lector de documentos — reconoce el tipo de archivo y elige el lector.
 * Errores claros: protegido con contraseña, formato antiguo, dañado o no compatible.
 */
import { openZip, isZip, ZipError } from './zip.js';
import { DocError, extOf } from './common.js';
import { parseDocx, parseXlsx, parsePptx } from './ooxml.js';
import { parseOdt, parseOds, parseOdp, odfEncrypted, odfKind } from './odf.js';
import { parseTxt, parseCsv, parseMd, parseRtf } from './plain.js';

export const MAX_FILE_BYTES = 100 * 1024 * 1024;

const WORD = ['docx', 'docm', 'dotx', 'dotm'];
const EXCEL = ['xlsx', 'xlsm', 'xltx', 'xltm'];
const PPT = ['pptx', 'pptm', 'ppsx', 'ppsm', 'potx', 'potm'];
const ODT = ['odt', 'ott'], ODS = ['ods', 'ots'], ODP = ['odp', 'otp'];
const TXT = ['txt', 'text', 'log'], MD = ['md', 'markdown'], CSV = ['csv', 'tsv'];
export const LEGACY = { doc: 'Word 97-2003 (.doc)', xls: 'Excel 97-2003 (.xls)', ppt: 'PowerPoint 97-2003 (.ppt)', pps: 'PowerPoint 97-2003 (.pps)', xlsb: 'Excel binario (.xlsb)', wps: 'Works (.wps)' };
export const MODERN_FOR = { doc: '.docx', xls: '.xlsx', ppt: '.pptx', pps: '.pptx', xlsb: '.xlsx', wps: '.docx' };

/** Formato canónico (el que se guarda en recientes). */
export function canonical(ext) {
  if (WORD.includes(ext)) return 'docx';
  if (EXCEL.includes(ext)) return 'xlsx';
  if (PPT.includes(ext)) return 'pptx';
  if (ODT.includes(ext)) return 'odt';
  if (ODS.includes(ext)) return 'ods';
  if (ODP.includes(ext)) return 'odp';
  if (TXT.includes(ext)) return 'txt';
  if (MD.includes(ext)) return 'md';
  if (CSV.includes(ext)) return 'csv';
  if (ext === 'rtf') return 'rtf';
  return null;
}
export const tipoOf = (formato) => (['xlsx', 'ods', 'csv'].includes(formato) ? 'hoja' : ['pptx', 'odp'].includes(formato) ? 'diapos' : 'texto');

const isCfb = (b) => b.length >= 8 && b[0] === 0xd0 && b[1] === 0xcf && b[2] === 0x11 && b[3] === 0xe0 && b[4] === 0xa1 && b[5] === 0xb1 && b[6] === 0x1a && b[7] === 0xe1;

function hasUtf16(b, word) {
  const pat = [];
  for (const ch of word) pat.push(ch.charCodeAt(0), 0);
  outer: for (let i = 0; i + pat.length <= b.length; i++) {
    for (let k = 0; k < pat.length; k++) if (b[i + k] !== pat[k]) continue outer;
    return true;
  }
  return false;
}

const legacyMessage = (ext) => 'Este archivo es ' + (LEGACY[ext] || 'de un formato antiguo') + ', un formato antiguo que este lector no abre. '
  + 'Ábrelo en Word, Excel, PowerPoint o LibreOffice y guárdalo como ' + (MODERN_FOR[ext] || 'formato moderno') + ' (o en OpenDocument) para leerlo aquí.';

/** Abre un documento. bytes: Uint8Array. Devuelve el modelo neutro (ver common.js). */
export async function openDocument(bytes, name) {
  const ext = extOf(name);
  if (!bytes || !bytes.length) throw new DocError('vacio', 'El archivo está vacío.');
  if (bytes.length > MAX_FILE_BYTES) throw new DocError('grande', 'El archivo es demasiado grande (máximo 100 MB).');
  if (LEGACY[ext] && !isZip(bytes)) {
    if (isCfb(bytes) || ext === 'xlsb') throw new DocError('legacy', legacyMessage(ext));
  }
  if (isCfb(bytes)) {
    if (hasUtf16(bytes, 'EncryptionInfo') || hasUtf16(bytes, 'EncryptedPackage')) throw new DocError('cifrado', 'El documento está protegido con contraseña. Quita la contraseña en Office (Archivo › Información › Proteger) y vuelve a abrirlo; este lector no descifra archivos.');
    throw new DocError('legacy', legacyMessage(LEGACY[ext] ? ext : ({ docx: 'doc', xlsx: 'xls', pptx: 'ppt' })[canonical(ext)] || 'doc'));
  }
  if (isZip(bytes)) {
    let zip;
    try { zip = openZip(bytes); } catch (e) { throw asDocError(e); }
    try {
      if (zip.has('mimetype') || zip.has('content.xml')) {
        if (await odfEncrypted(zip)) throw new DocError('cifrado', 'El documento está protegido con contraseña. Quita la contraseña en LibreOffice (Guardar como, sin «Guardar con contraseña») y vuelve a abrirlo.');
        const kind = (await odfKind(zip)) || canonical(ext);
        if (kind === 'odt') return await parseOdt(zip);
        if (kind === 'ods') return await parseOds(zip);
        if (kind === 'odp') return await parseOdp(zip);
        throw new DocError('formato', 'Este archivo OpenDocument no es de texto, hoja ni presentación (p. ej. un dibujo o una fórmula).');
      }
      if (zip.has('[Content_Types].xml')) {
        if (zip.has('word/document.xml') || WORD.includes(ext)) return await parseDocx(zip);
        if (zip.has('xl/workbook.xml') || EXCEL.includes(ext)) {
          if (zip.has('xl/workbook.bin')) throw new DocError('legacy', legacyMessage('xlsb'));
          return await parseXlsx(zip);
        }
        if (zip.has('ppt/presentation.xml') || PPT.includes(ext)) return await parsePptx(zip);
        if (zip.has('xl/workbook.bin')) throw new DocError('legacy', legacyMessage('xlsb'));
        // buscar por relación principal
        return await parseDocx(zip);
      }
    } catch (e) { throw asDocError(e); }
    throw new DocError('formato', 'Este archivo es un ZIP, pero no un documento de Office ni OpenDocument.');
  }
  const fmt = canonical(ext);
  if (fmt === 'docx' || fmt === 'xlsx' || fmt === 'pptx' || fmt === 'odt' || fmt === 'ods' || fmt === 'odp') {
    // ¿un .docx que en realidad es RTF o HTML? (pasa con exportadores viejos)
    if (bytes[0] === 0x7b && bytes[1] === 0x5c && bytes[2] === 0x72) return parseRtf(bytes);
    throw new DocError('danado', 'El archivo está dañado o no es un documento ' + ext.toUpperCase() + ' válido.');
  }
  if (bytes[0] === 0x7b && bytes[1] === 0x5c && bytes[2] === 0x72 && bytes[3] === 0x74 && bytes[4] === 0x66) return parseRtf(bytes);
  if (fmt === 'rtf') throw new DocError('danado', 'El archivo RTF está dañado.');
  if (bytes[0] === 0x25 && bytes[1] === 0x50 && bytes[2] === 0x44 && bytes[3] === 0x46) throw new DocError('formato', 'Es un PDF: ábrelo con la app Lector PDF.');
  if (fmt === 'md') return parseMd(bytes);
  if (fmt === 'csv') return parseCsv(bytes, ext === 'tsv' ? 'tsv' : 'csv', name);
  if (fmt === 'txt') return parseTxt(bytes);
  if (LEGACY[ext]) throw new DocError('legacy', legacyMessage(ext));
  throw new DocError('formato', 'Este tipo de archivo (' + (ext ? '.' + ext : 'sin extensión') + ') no es compatible. Abre Word, Excel, PowerPoint, OpenDocument, RTF, TXT, CSV o Markdown.');
}

function asDocError(e) {
  if (e instanceof DocError) return e;
  if (e instanceof ZipError) return new DocError(e.code === 'cifrado' ? 'cifrado' : e.code === 'grande' ? 'grande' : e.code === 'navegador' ? 'navegador' : 'danado',
    e.code === 'danado' ? 'El archivo está dañado o incompleto y no se puede abrir. Prueba con otra copia.' : e.message);
  return new DocError('danado', 'El archivo está dañado o tiene un formato inesperado.');
}
