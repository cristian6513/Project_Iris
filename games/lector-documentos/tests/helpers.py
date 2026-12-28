"""Ayudas comunes de las pruebas: un Core con reloj fijo y carpeta temporal."""
import atexit
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from core_emulator import Core  # noqa: E402

T0 = 1_800_000_000_000  # ms, fijo para que las pruebas sean deterministas
DOC = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'


def make_core(caller='ui', clock=T0):
    tmp = tempfile.mkdtemp(prefix='lector-documentos-test-')
    atexit.register(shutil.rmtree, tmp, True)
    core = Core(tmp, caller=caller)
    core.set_clock(clock)
    return core


def open_doc(core, doc=DOC, nombre='guia.docx', formato='docx', tipo='texto', secciones=40):
    return core.call('abrir_documento', {'doc': doc, 'nombre': nombre, 'formato': formato, 'tipo': tipo,
                                         'secciones': secciones, 'tamano': 18000}, 'ui')


def upload(core, doc=DOC, parts=('Texto del apartado uno.', 'Texto del apartado dos.'), nombre='guia.docx',
           formato='docx', detalle='Documento de Word, 40 párrafos', recortado=False):
    res = None
    for i, t in enumerate(parts):
        res = core.call('subir_texto', {'doc': doc, 'nombre': nombre, 'formato': formato, 'detalle': detalle,
                                        'parte': i, 'total': len(parts), 'etiqueta': 'Parte %d' % (i + 1),
                                        'texto': t, 'recortado': recortado}, 'ui')
    return res


def q(n, correcta=0, **over):
    item = {
        'enunciado': 'Pregunta de prueba número %d sobre el ciclo del agua' % n,
        'opciones': ['Opción A%d' % n, 'Opción B%d' % n, 'Opción C%d' % n, 'Opción D%d' % n],
        'correcta': correcta,
        'explicacion': 'Explicación breve de la pregunta %d.' % n,
    }
    item.update(over)
    return item
