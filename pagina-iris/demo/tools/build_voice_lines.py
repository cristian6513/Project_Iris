"""Cuts and encodes the demo's pre-recorded voice lines (pagina-iris/demo/assets/voice/).

    python pagina-iris/demo/tools/build_voice_lines.py [--voces CARPETA]
    python pagina-iris/demo/tools/build_voice_lines.py --check

Input:  the user's existing Fish Audio takes of IRIS' voice (the same files the published videos
        use), by default in «Videos/IRIS demo/voces». No speech is generated here: no voice
        service is called and no key is read.
Output: one small MP3 per line (mono, 24 kHz, 48 kbit/s; every phone browser plays MP3) and
        voice-lines.json, which the demo reads for the buttons, the words (they shape her mouth
        in lip sync) and where each cut came from.

Cuts sit inside pauses measured on each take (energy 38 dB under its peak for at least 120 ms),
with a 10 ms fade in and a 80 ms fade out so no cut clicks. Needs ffmpeg with libmp3lame.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / 'pagina-iris' / 'demo' / 'assets' / 'voice'
OUT_JSON = OUT_DIR / 'voice-lines.json'
DEFAULT_VOCES = Path.home() / 'Videos' / 'IRIS demo' / 'voces'

# Lines that make sense without any context: a greeting, the room, and two reactions that go
# with «Mimos». Times are seconds in the take; `text` is what she says (checked by ear and with
# an offline transcription).
LINES = [
    {'id': 'hola', 'label': 'Hola', 'emotion': 'feliz', 'take': 'español.mp3', 'start': 0.0, 'end': 3.34,
     'text': 'Hola, soy Iris y vivo en tu escritorio.'},
    {'id': 'habitacion', 'label': 'Mi habitación', 'emotion': 'feliz', 'take': 'esta es mi habitacion.mp3',
     'start': 0.0, 'end': 1.45, 'text': 'Esta es mi habitación.'},
    {'id': 'ya-basta', 'label': '¡Ya basta!', 'emotion': 'enojada', 'take': 'oye ya basta.mp3',
     'start': 0.0, 'end': 4.82, 'text': '¡Oye! ¡Ya basta! Mmm… bueno, así sí.'},
    {'id': 'programa', 'label': '¿Solo un programa?', 'emotion': 'enojada', 'take': 'solo soy un programa.mp3',
     'start': 0.0, 'end': 7.2, 'text': '¿Cómo que solo soy un programa? Un programa no te saluda, ni se pone roja. Retíralo.'},
]
ENCODE = ['-ac', '1', '-ar', '24000', '-c:a', 'libmp3lame', '-b:a', '48k']


def ffmpeg_version() -> str:
    out = subprocess.run(['ffmpeg', '-version'], capture_output=True, text=True, check=True).stdout
    return out.splitlines()[0]


def encode(take: Path, line: dict, out: Path):
    duration = line['end'] - line['start']
    fade = f'afade=t=in:d=0.01,afade=t=out:st={duration - 0.08:.3f}:d=0.08'
    cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', f'{line["start"]:.3f}', '-t', f'{duration:.3f}', '-i', str(take),
           '-af', fade, *ENCODE, '-map_metadata', '-1', '-id3v2_version', '0',
           '-fflags', '+bitexact', '-flags:a', '+bitexact', str(out)]
    subprocess.run(cmd, check=True)
    return out.read_bytes()


def build(voces: Path, work: Path, log=print):
    outputs, report = {}, []
    for line in LINES:
        take = voces / line['take']
        if not take.exists():
            raise SystemExit(f'No encuentro la toma {take}. Pasa --voces CARPETA.')
        name = f'{line["id"]}.mp3'
        data = encode(take, line, work / name)
        outputs[name] = data
        report.append({**line, 'file': name, 'take_sha256': hashlib.sha256(take.read_bytes()).hexdigest(),
                       'seconds': round(line['end'] - line['start'], 2), 'bytes': len(data),
                       'sha256': hashlib.sha256(data).hexdigest()})
        log(f'  {name:16s} {line["end"] - line["start"]:4.1f} s {len(data) // 1024:3d} KB  «{line["text"]}»')
    summary = {'schema': 1, 'source': 'Tomas de Fish Audio de la voz de IRIS, grabadas por Cristian Betancourt',
               'encoder': ffmpeg_version(), 'settings': ENCODE, 'lines': report,
               'bytes': sum(item['bytes'] for item in report)}
    return outputs, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--voces', default=str(DEFAULT_VOCES), help='folder with the Fish Audio takes')
    parser.add_argument('--check', action='store_true', help='rebuild and compare with the saved lines')
    args = parser.parse_args(argv)
    if shutil.which('ffmpeg') is None:
        sys.exit('Falta ffmpeg en el PATH.')
    with tempfile.TemporaryDirectory(prefix='iris-web-voice-') as tmp:
        outputs, summary = build(Path(args.voces), Path(tmp))
    if args.check:
        different = [name for name, data in outputs.items()
                     if not (OUT_DIR / name).exists() or (OUT_DIR / name).read_bytes() != data]
        print('Iguales a las guardadas.' if not different else f'DIFERENTES: {", ".join(different)}')
        return 1 if different else 0
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in outputs.items():
        (OUT_DIR / name).write_bytes(data)
    OUT_JSON.write_bytes((json.dumps(summary, indent=1, ensure_ascii=False) + '\n').encode('utf-8'))  # LF on Windows too
    print(f'Listo: {len(outputs)} frases, {summary["bytes"] // 1024} KB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
