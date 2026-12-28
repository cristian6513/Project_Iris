"""Ayudas comunes de las pruebas: un Core con reloj fijo y carpeta temporal."""
import atexit
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from core_emulator import Core  # noqa: E402

T0 = 1_800_000_000_000  # ms, fijo para que las pruebas sean deterministas


def make_core(caller='ui', clock=T0):
    tmp = tempfile.mkdtemp(prefix='huerto-test-')
    atexit.register(shutil.rmtree, tmp, True)
    core = Core(tmp, caller=caller)
    core.set_clock(clock)
    return core


def plant(core, plot, crop, by=None, caller=None):
    caller = caller or core.caller
    by = by or ('iris' if caller == 'iris' else 'persona')
    return core.call('plant', {'plot': plot, 'crop': crop, 'by': by}, caller)
