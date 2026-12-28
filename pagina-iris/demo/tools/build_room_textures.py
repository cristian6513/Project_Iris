"""Builds the room pictures of the browser demo (pagina-iris/demo/) as small KTX2 files.

    python pagina-iris/demo/tools/build_room_textures.py            # writes the pictures
    python pagina-iris/demo/tools/build_room_textures.py --check    # rebuilds, compares

Input:  the room's PNG pictures in face/public/assets/room/ (only read).
Output: pagina-iris/demo/assets/room/*.ktx2 and room-web.json (sizes, settings, hashes).

The app ships these pictures as UASTC KTX2 (1.3-2.9 MB each) or PNG (2-3 MB). The demo uses
ETC1S (Basis LZ) at 1024 (floor, rug) or 2048 x 1024 (wall, windows): about 0.2-0.5 MB each.
The circular rug gets the same «muted outer ring» pass room.js draws on a canvas for a PNG
(_makeOuterMagentaMutedTexture), because a compressed picture skips that pass.

Needs: Python 3.10+ with numpy and Pillow, and KTX-Software 4.4 (`ktx create`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gltf_web as gw  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
SOURCE_DIR = ROOT / 'face' / 'public' / 'assets' / 'room'
OUT_DIR = ROOT / 'pagina-iris' / 'demo' / 'assets' / 'room'
OUT_JSON = OUT_DIR / 'room-web.json'
DEFAULT_KTX = r'C:\Program Files\KTX-Software\bin\ktx.exe' if sys.platform == 'win32' else 'ktx'

# output name -> (source PNG, size, extra pass). Sizes are powers of two, so every GPU format
# the transcoder can pick (ASTC, BC7, ETC2, PVRTC) takes them.
PICTURES = {
    'cyber-floor-panels.ktx2': ('cyber-floor-panels-v1.png', (1024, 1024), None),
    'cyber-circular-rug.ktx2': ('cyber-circular-rug-muted-v2.png', (1024, 1024), 'mute_outer_ring'),
    'cyber-wall-complete.ktx2': ('cyber-wall-complete-v1.png', (2048, 1024), None),
    # One window per room theme; only the shown theme's picture is downloaded.
    'cyber-window-city.ktx2': ('cyber-window-city-v2.png', (2048, 1024), None),
    'sakura-window-city.ktx2': ('sakura-window-city-v1.png', (2048, 1024), None),
    'hacker-window-city.ktx2': ('hacker-window-city-v1.png', (2048, 1024), None),
    'classic-window-city.ktx2': ('classic-window-city-v1.png', (2048, 1024), None),
}


def mute_outer_ring(pic: Image.Image) -> Image.Image:
    """room.js _makeOuterMagentaMutedTexture, pixel for pixel (Uint8ClampedArray rounding)."""
    rgba = np.asarray(pic.convert('RGBA')).astype(np.float64)
    height, width = rgba.shape[:2]
    ys, xs = np.mgrid[0:height, 0:width]
    max_radius = min(width, height) * 0.5
    dx = (xs + 0.5 - width * 0.5) / max_radius
    dy = (ys + 0.5 - height * 0.5) / max_radius
    radius = np.sqrt(dx * dx + dy * dy)
    red, green, blue, alpha = (rgba[..., i] for i in range(4))
    ring = (radius >= 0.64) & (radius <= 1.02) & (alpha >= 8)
    cyan = (blue > 105) & (green > 90) & (red < 95)
    amber = (red > 130) & (green > 82) & (blue < 90)
    pink = (blue > green * 1.05) & (red > green * 1.05)
    outer = radius > 0.73
    change = ring & ~cyan & ~amber & (pink | outer)
    edge = np.clip((radius - 0.64) / 0.22, 0, 1)
    luminance = red * 0.2126 + green * 0.7152 + blue * 0.0722
    mix = np.where(outer, 0.98, 0.9 + edge * 0.08)
    out = rgba.copy()
    for channel, base, scale in ((0, 3, 0.035), (1, 7, 0.045), (2, 15, 0.08)):
        value = rgba[..., channel]
        target = base + luminance * scale
        out[..., channel] = np.where(change, value + (target - value) * mix, value)
    out[..., 3] = np.where(change & outer & pink, alpha * 0.18, alpha)
    # Uint8ClampedArray rounds half to even.
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), 'RGBA')


def build(ktx: str, work: Path, log=print):
    started = time.time()
    outputs, report = {}, []
    for name, (source, size, extra) in PICTURES.items():
        raw = (SOURCE_DIR / source).read_bytes()
        pic = Image.open(SOURCE_DIR / source)
        source_size = pic.size
        pic = pic.convert('RGB')
        if extra == 'mute_outer_ring':
            pic = mute_outer_ring(pic)
        alpha = pic.mode == 'RGBA'
        if pic.size != size:
            pic = pic.resize(size, Image.LANCZOS)
        # room.js maps these with the UVs of a PNG loaded with flipY; a compressed picture cannot
        # be flipped when uploaded, so it is stored bottom-up, like the app's own KTX2 files.
        data = gw.encode_picture(pic, work, name.removesuffix('.ktx2'), codec='etc1s', linear=False,
                                 alpha=alpha, ktx=ktx, origin='bottom-left')
        outputs[name] = data
        report.append({'file': name, 'source': f'face/public/assets/room/{source}',
                       'source_sha256': hashlib.sha256(raw).hexdigest(), 'source_size': list(source_size),
                       'size': list(size), 'codec': 'etc1s', 'origin': 'bottom-left', 'alpha': alpha, 'pass': extra,
                       'source_bytes': len(raw), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
        log(f'  {name:28s} {source_size[0]}x{source_size[1]} -> {size[0]}x{size[1]} '
            f'{len(raw) // 1024:5d} KB -> {len(data) // 1024:4d} KB')
    summary = {
        'schema': 1,
        'tools': {'ktx': gw.tool_version(ktx), 'python': sys.version.split()[0],
                  'numpy': np.__version__, 'pillow': Image.__version__},
        'pictures': report,
        'bytes': sum(item['bytes'] for item in report),
        'seconds': round(time.time() - started, 1),
    }
    return outputs, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--ktx', default=DEFAULT_KTX, help='path to KTX-Software ktx')
    parser.add_argument('--check', action='store_true', help='rebuild and compare with the saved pictures')
    parser.add_argument('--keep-work', help='keep intermediate PNG/KTX2 files in this folder')
    args = parser.parse_args(argv)
    if shutil.which(args.ktx) is None and not Path(args.ktx).exists():
        sys.exit(f'No encuentro ktx de KTX-Software ({args.ktx}). Instálalo o pasa --ktx RUTA.')
    work_ctx = tempfile.TemporaryDirectory(prefix='iris-web-room-')
    work = Path(args.keep_work) if args.keep_work else Path(work_ctx.name)
    work.mkdir(parents=True, exist_ok=True)
    print('Texturas web de la habitación')
    outputs, summary = build(args.ktx, work)
    if args.check:
        different = [name for name, data in outputs.items()
                     if not (OUT_DIR / name).exists() or (OUT_DIR / name).read_bytes() != data]
        print('Iguales a las guardadas.' if not different else f'DIFERENTES: {", ".join(different)}')
        return 1 if different else 0
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in outputs.items():
        (OUT_DIR / name).write_bytes(data)
    OUT_JSON.write_bytes((json.dumps(summary, indent=1, ensure_ascii=False) + '\n').encode('utf-8'))  # LF on Windows too
    print(f'Listo: {len(outputs)} imágenes, {summary["bytes"] / 2 ** 20:.2f} MB en {summary["seconds"]} s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
