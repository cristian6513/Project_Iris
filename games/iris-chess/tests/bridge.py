"""Puente JSON por líneas: las pruebas de interfaz (Node) llaman al backend real.

Entrada: {"action": ..., "args": {...}, "caller": "ui"|"iris" (opcional)} por línea. Salida: {"ok": true, "result": ...}
o {"ok": false, "error": "NombreDeClase"} (como Core, sin el texto de la excepción).
Uso: python3 tests/bridge.py <carpeta-de-datos>
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from core_emulator import Core, CoreRejected  # noqa: E402


def main():
    core = Core(sys.argv[1])
    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        try:
            out = {'ok': True, 'result': core.call(request['action'], request['args'], request.get('caller'))}
        except CoreRejected as error:
            # Motivo del rechazo de Core (p. ej. «audience»), sin trazas.
            out = {'ok': False, 'error': str(error)}
        except Exception as error:  # noqa: BLE001 - se informa solo la clase
            out = {'ok': False, 'error': type(error).__name__}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + '\n')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
