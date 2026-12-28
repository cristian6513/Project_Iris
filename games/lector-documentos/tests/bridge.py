"""Puente JSON por líneas: las pruebas de interfaz (Node) llaman al backend real.

Entrada por línea:
  {"action": ..., "args": {...}, "caller": "ui"|"iris"}   → llama al backend como Core
  {"cmd": "advance", "seconds": N}                          → adelanta el reloj del backend (sigue corriendo)
  {"cmd": "clock", "ms": N|null}                            → fija (o suelta) el reloj
  {"cmd": "notices"}                                        → avisos guardados (at en ms) y registro
  {"cmd": "quota", "limit": N}                              → cambia la cuota de avisos nuevos por hora
Salida: {"ok": true, "result": ...} o {"ok": false, "error": "..."} (sin trazas).
Uso: python3 tests/bridge.py <carpeta-de-datos>
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from core_emulator import Core, CoreRejected  # noqa: E402


def notices(core):
    return [{'key': k, 'title': v['title'], 'text': v['text'], 'at': v['at'] * 1000}
            for k, v in sorted(core.notices.items())]


def main():
    core = Core(sys.argv[1])
    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        try:
            cmd = request.get('cmd')
            if cmd == 'advance':
                core.advance(float(request['seconds']))
                out = {'ok': True, 'result': {'now_ms': core.now_ms()}}
            elif cmd == 'clock':
                core.set_clock(request.get('ms'))
                out = {'ok': True, 'result': {'now_ms': core.now_ms()}}
            elif cmd == 'quota':
                core.notice_quota = int(request['limit'])
                out = {'ok': True, 'result': {'limit': core.notice_quota}}
            elif cmd == 'notices':
                out = {'ok': True, 'result': {'pending': notices(core), 'log': core.notice_log[-40:]}}
            else:
                out = {'ok': True, 'result': core.call(request['action'], request['args'], request.get('caller'))}
        except CoreRejected as error:
            out = {'ok': False, 'error': str(error)}
        except Exception as error:  # noqa: BLE001 - se informa solo la clase
            out = {'ok': False, 'error': type(error).__name__}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + '\n')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
