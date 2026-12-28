"""Genera los archivos de prueba de tests/fixtures (todos propios, sin derechos de terceros).

Requiere python-docx, openpyxl, python-pptx y LibreOffice (soffice) para los ODF/RTF y
los formatos antiguos. Los archivos generados ya están en el paquete; esto solo hace
falta para regenerarlos:  python tests/make_fixtures.py
"""
import datetime
import io
import pathlib
import shutil
import struct
import subprocess
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / 'fixtures'


def png(w=40, h=24, rgb=(40, 120, 200)):
    import zlib
    raw = b''.join(b'\x00' + bytes(rgb) * w for _ in range(h))
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def make_docx(path):
    from docx import Document
    from docx.shared import Inches
    d = Document()
    d.core_properties.title = 'Informe de prueba'
    d.add_heading('Informe del huerto escolar', 0)
    p = d.add_paragraph('Este informe resume la ')
    p.add_run('cosecha de otoño').bold = True
    p.add_run(' y las ')
    p.add_run('lecciones aprendidas').italic = True
    p.add_run('. La palabra clave es girasol.')
    d.add_heading('Resultados', 1)
    d.add_paragraph('Tomates: 12 kg', style='List Bullet')
    d.add_paragraph('Lechugas: 30 unidades', style='List Bullet')
    d.add_paragraph('Regar por la mañana', style='List Number')
    d.add_paragraph('Abonar cada mes', style='List Number')
    t = d.add_table(rows=3, cols=3)
    t.style = 'Table Grid'
    for r, row in enumerate([('Cultivo', 'Kg', 'Notas'), ('Tomate', '12', 'Muy bien'), ('Calabaza', '8', 'Tardía')]):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    d.add_heading('Fotos', 2)
    d.add_picture(io.BytesIO(png()), width=Inches(1.5))
    d.add_paragraph('Texto con acentos: ñandú, cigüeña, «comillas» y €.')
    d.save(path)


def make_xlsx(path):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Ventas'
    ws.append(['Mes', 'Unidades', 'Precio', 'Total', 'Fecha', 'Margen'])
    for c in ws[1]:
        c.font = Font(bold=True)
    rows = [('Enero', 10, 2.5), ('Febrero', 14, 2.5), ('Marzo', 9, 3.0), ('Abril', 20, 3.0)]
    for i, (m, u, p) in enumerate(rows, start=2):
        ws.append([m, u, p, None, datetime.date(2026, i - 1, 15), 0.25])
        ws.cell(i, 4).value = '=B%d*C%d' % (i, i)
        ws.cell(i, 4).number_format = '0.00'
        ws.cell(i, 5).number_format = 'dd/mm/yyyy'
        ws.cell(i, 6).number_format = '0%'
    ws.append(['Total', '=SUM(B2:B5)'])
    ws.merge_cells('A8:C8')
    ws['A8'] = 'Celda combinada con la palabra girasol'
    s2 = wb.create_sheet('Costes')
    s2.append(['Concepto', 'Importe'])
    for i in range(1, 121):
        s2.append(['Gasto %d' % i, i * 1.5])
    s3 = wb.create_sheet('Notas')
    s3['B3'] = 'Texto suelto en B3'
    s3['C5'] = True
    wb.save(path)
    # openpyxl no calcula fórmulas: ponemos valores en caché a mano para probar <v>
    tmp = path.with_suffix('.tmp')
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == 'xl/worksheets/sheet1.xml':
                s = data.decode('utf-8')
                for i, (m, u, p) in enumerate(rows, start=2):
                    s = s.replace('<f>B%d*C%d</f><v></v>' % (i, i), '<f>B%d*C%d</f><v>%s</v>' % (i, i, u * p))
                    s = s.replace('<f>B%d*C%d</f></c>' % (i, i), '<f>B%d*C%d</f><v>%s</v></c>' % (i, i, u * p))
                s = s.replace('<f>SUM(B2:B5)</f><v></v>', '<f>SUM(B2:B5)</f><v>53</v>')
                s = s.replace('<f>SUM(B2:B5)</f></c>', '<f>SUM(B2:B5)</f><v>53</v></c>')
                data = s.encode('utf-8')
            zout.writestr(item, data)
    tmp.replace(path)


def make_pptx(path):
    from pptx import Presentation
    from pptx.util import Inches
    pr = Presentation()
    pr.slide_width, pr.slide_height = Inches(13.333), Inches(7.5)
    s = pr.slides.add_slide(pr.slide_layouts[0])
    s.shapes.title.text = 'Clase de ciencias'
    s.placeholders[1].text = 'El ciclo del agua'
    s.notes_slide.notes_text_frame.text = 'Nota del orador: empezar con una pregunta.'
    s = pr.slides.add_slide(pr.slide_layouts[1])
    s.shapes.title.text = 'Fases'
    body = s.placeholders[1].text_frame
    body.text = 'Evaporación'
    for t in ('Condensación', 'Precipitación con girasol'):
        body.add_paragraph().text = t
    s = pr.slides.add_slide(pr.slide_layouts[5])
    s.shapes.title.text = 'Datos e imagen'
    s.shapes.add_picture(io.BytesIO(png(64, 40, (220, 120, 30))), Inches(1), Inches(2), Inches(3))
    tb = s.shapes.add_table(2, 2, Inches(6), Inches(2), Inches(5), Inches(1.5)).table
    for r, row in enumerate([('Fase', 'Lugar'), ('Lluvia', 'Nubes')]):
        for c, v in enumerate(row):
            tb.cell(r, c).text = v
    box = s.shapes.add_textbox(Inches(1), Inches(5.5), Inches(8), Inches(1))
    box.text_frame.text = 'Cuadro de texto libre'
    pr.save(path)


def soffice(src, ext, outdir):
    subprocess.run(['soffice', '--headless', '--convert-to', ext, '--outdir', str(outdir), str(src)],
                   check=True, capture_output=True, timeout=180)


def cfb_stub(path, with_encryption):
    """Cabecera de un archivo compuesto (CFB) con el nombre de flujo «EncryptionInfo»."""
    data = bytearray(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 504)
    data += b'\x00' * 512
    if with_encryption:
        data += 'EncryptionInfo'.encode('utf-16-le') + b'\x00' * 100 + 'EncryptedPackage'.encode('utf-16-le')
    data += b'\x00' * (2048 - len(data) % 512)
    path.write_bytes(bytes(data))


def main():
    OUT.mkdir(exist_ok=True)
    make_docx(OUT / 'informe.docx')
    make_xlsx(OUT / 'ventas.xlsx')
    make_pptx(OUT / 'clase.pptx')
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        for src, ext in (('informe.docx', 'odt'), ('informe.docx', 'rtf'), ('ventas.xlsx', 'ods'), ('clase.pptx', 'odp')):
            soffice(OUT / src, ext, tmp)
            shutil.copy(tmp / (pathlib.Path(src).stem + '.' + ext), OUT / (pathlib.Path(src).stem + '.' + ext))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cfb_stub(OUT / 'protegido.docx', True)
    for name in ('informe.doc', 'ventas.xls', 'clase.ppt'):  # formatos antiguos: basta la cabecera CFB
        cfb_stub(OUT / name, False)
    (OUT / 'danado.docx').write_bytes(b'PK\x03\x04' + b'\x00' * 200)
    (OUT / 'notas.txt').write_bytes('Línea uno con acentos: canción\r\nLínea dos\r\n\r\nGirasol al final.\r\n'.encode('cp1252'))
    (OUT / 'datos.csv').write_bytes('\ufeffNombre;Edad;Ciudad\n"Ana; la de arriba";31;Bogotá\nLuis;28;"Cali\nnorte"\n'.encode('utf-8'))
    (OUT / 'guia.md').write_text(
        '# Guía rápida\n\nTexto con **negrita**, *cursiva* y `código`.\n\n## Lista\n\n- uno\n- dos\n  - anidado\n\n1. primero\n2. segundo\n\n'
        '> Una cita con girasol\n\n```\ncodigo <script>alert(1)</script>\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n'
        '[enlace](https://example.com) y <b>html crudo</b> e ![img](https://example.com/x.png)\n\n---\n\nFin.\n', encoding='utf-8')
    print('ok', sorted(p.name for p in OUT.iterdir()))


if __name__ == '__main__':
    main()
