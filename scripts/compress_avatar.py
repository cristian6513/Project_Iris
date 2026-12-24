"""Compresses an IRIS VRM for the desktop app without a visible loss up close.

    python scripts/compress_avatar.py ENTRADA.vrm SALIDA.vrm [--check] [--jobs 4] [--work CARPETA]

Writes SALIDA.vrm and SALIDA.json (settings, what each picture became, hashes, and the
bytes every compressed buffer view must decode to). ENTRADA is only read. It installs nothing:
putting the result in the app is a step of its own (docs in the delivery's LEEME).

    node pagina-iris/demo/tools/verify_web_avatar.mjs SALIDA.vrm ENTRADA.vrm

checks the result with three.js' own decoder. Nothing here knows the names of IRIS' materials,
so it takes any VRM 1.0 of hers:

* Pictures become KTX2 in its high quality mode (UASTC), at their own size, so they stay compressed
  on the graphics card. The report says how far each one is from the original. The small mode
  (ETC1S) measured too far from every one of hers: 30 to 49 dB, against 39 to 79 (2026-12-21).
* MToon does not read metallic-roughness or occlusion pictures: those are kept, small.
* Vertices are packed with meshopt (pagina-iris/demo/tools/gltf_web.py), finer than the web demo's
  copy and with the normals of every expression.
* Nodes, humanoid, expressions, springs, materials and the licence stay as they are.

Needs Python 3.10+ with numpy and Pillow, and KTX-Software 4.4 (`ktx`). The same input and tools
give the same bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import PIL
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pagina-iris' / 'demo' / 'tools'))
import gltf_web as gw  # noqa: E402

DEFAULT_KTX = r'C:\Program Files\KTX-Software\bin\ktx.exe' if sys.platform == 'win32' else 'ktx'

# See gltf_web.Geometry: mantissa bits of a shared exponent. At 18 a vertex 1.5 m from the origin
# moves less than 0.01 mm; UVs keep a grid of 1/32 of a texel at 2048.
GEOMETRY = {
    'position_bits': 18, 'normal_bits': 12, 'morph_position_bits': 15, 'morph_normal_bits': 10,
    'texcoord_bits': 16, 'texcoord_grid_bits': 16,
}
MORPH_NORMAL_THRESHOLD = 0.01    # about half a degree: shorter deltas do nothing
PICTURE_RDO = 0.5                # what UASTC may give up for size: 0 nothing; the web skin uses 1
UNREAD = {'metallicRoughnessTexture', 'occlusionTexture'}  # data MToon does not read...
UNREAD_SIDE = 256                # ...and its longest side
COMPRESSED = {'EXT_meshopt_compression', 'KHR_texture_basisu', 'KHR_draco_mesh_compression'}


def extensions_used(source: Path) -> set:
    with source.open('rb') as file:
        magic, _, _, length = struct.unpack('<4s3I', file.read(16))
        if magic != b'glTF':
            raise gw.WebCopyError(f'{source.name} no es un VRM')
        file.read(4)
        return set(json.loads(file.read(length)).get('extensionsUsed', []))


def difference(original: Image.Image, data: bytes, work: Path, name: str, ktx: str):
    """(PSNR in dB, mean error of the worst 16x16 block) of the largest level of a KTX2."""
    source, decoded = work / f'{name}.measure.ktx2', work / f'{name}.measure.png'
    source.write_bytes(data)
    result = subprocess.run([ktx, 'extract', '--transcode', 'rgba8', str(source), str(decoded)],
                            capture_output=True, text=True)
    if result.returncode:
        reason = result.stderr.strip() or result.stdout.strip()
        raise gw.WebCopyError(f'ktx extract failed for {name}: {reason}')
    with Image.open(decoded) as picture:
        after = np.asarray(picture.convert('RGBA'), np.float64)
    before = np.asarray(original.convert('RGBA'), np.float64)
    if before.shape != after.shape:
        raise gw.WebCopyError(f'{name}: {before.shape} became {after.shape}')
    # What is under a transparent pixel is not seen.
    seen = before[..., 3:] > 0
    colour = (after[..., :3] - before[..., :3]) * seen
    error = np.concatenate([colour, after[..., 3:] - before[..., 3:]], axis=2)
    square = (error ** 2).mean()
    psnr = 99.0 if square == 0 else 10 * np.log10(255 ** 2 / square)
    height, width = (side // 16 * 16 for side in before.shape[:2])
    worst = np.abs(error[:height, :width]).max(axis=2)
    blocks = worst.reshape(height // 16, 16, width // 16, 16).mean(axis=(1, 3))
    return round(float(psnr), 2), round(float(blocks.max()) if blocks.size else 0.0, 2)


def compress_image(raw: bytes, slots: set, work: Path, name: str, ktx: str):
    """(KTX2 bytes, what was done)."""
    with Image.open(io.BytesIO(raw)) as probe:
        size = probe.size
    unread = slots <= UNREAD
    linear = bool(slots & gw.DATA_SLOTS) and not slots & gw.COLOR_SLOTS
    pic, alpha = gw.prepare_image(raw, UNREAD_SIDE if unread else max(size))
    if any(side % 4 for side in pic.size):  # block compression needs multiples of 4
        pic = pic.resize(tuple(max(4, round(side / 4) * 4) for side in pic.size), Image.LANCZOS)
    how = {'codec': 'etc1s'} if unread else {'codec': 'uastc', 'uastc_rdo': PICTURE_RDO}
    data = gw.encode_picture(pic, work, name, linear=linear, alpha=alpha, ktx=ktx, **how)
    psnr, block = difference(pic, data, work, name, ktx)
    return data, {
        'source': f'{size[0]}x{size[1]}', 'result': f'{pic.width}x{pic.height}',
        'slots': sorted(slots), 'codec': how['codec'], 'alpha': alpha, 'linear': linear,
        'psnr': psnr, 'worst_block': block, 'png_bytes': len(raw), 'ktx2_bytes': len(data),
    }


def build(source: Path, ktx: str, work: Path, jobs: int = 4, log=print):
    started = time.time()
    if COMPRESSED & extensions_used(source):
        raise gw.WebCopyError(f'{source.name} ya está comprimido: parte del original')
    original, gltf, binary = gw.read_glb(source)
    if 'VRMC_vrm' not in gltf.get('extensions', {}):
        raise gw.WebCopyError(f'{source.name} no es un VRM 1.0')

    def fingerprint():
        return {key: json.dumps(gltf.get(key), sort_keys=True)
                for key in ('nodes', 'materials', 'skins', 'extensions')}
    kept = fingerprint()

    slots = gw.texture_slots(gltf)
    images = [index for index in range(len(gltf.get('images', []))) if slots.get(index)]

    def one(index):
        raw = gw.view_bytes(gltf, binary, gltf['images'][index]['bufferView'])
        return compress_image(raw, slots[index], work, f'{index:02d}', ktx)

    encoded, pictures = {}, []
    with ThreadPoolExecutor(max(1, jobs)) as pool:
        for index, (data, done) in zip(images, pool.map(one, images)):
            encoded[index] = data
            name = gltf['images'][index].get('name', '')
            pictures.append({'image': index, 'name': name, **done})
            log(f'  {index:2d} {name[:30]:30s} {done["result"]:>9s} {done["codec"]:5s} '
                f'{done["png_bytes"] // 1024:5d} -> {len(data) // 1024:5d} KB  {done["psnr"]} dB')

    geometry = gw.Geometry(gltf, binary, GEOMETRY)
    names = {name for mesh in gltf['meshes']
             for name in mesh.get('extras', {}).get('targetNames', [])}
    normals = geometry.trim_morph_normals(names, MORPH_NORMAL_THRESHOLD)
    geometry.reorder_vertices()
    geometry.plan()
    for index, data in encoded.items():
        geometry.views[gltf['images'][index]['bufferView']] = ('raw', data)
        gltf['images'][index]['mimeType'] = 'image/ktx2'
    for texture in gltf.get('textures', []):
        if texture.get('source') in encoded:
            ktx2 = {'source': texture.pop('source')}
            texture.setdefault('extensions', {})['KHR_texture_basisu'] = ktx2
    if encoded:
        gw._require(gltf, 'KHR_texture_basisu')
    blob, verify = geometry.assemble()
    changed = [key for key, value in fingerprint().items() if kept[key] != value]
    if changed:
        raise gw.WebCopyError(f'Cambió lo que debía quedar igual: {", ".join(changed)}')
    digest = hashlib.sha256(original).hexdigest()
    gltf.setdefault('asset', {}).setdefault('extras', {})['irisCompressed'] = {
        'tool': 'scripts/compress_avatar.py', 'source_sha256': digest}
    data = gw.write_glb(gltf, blob)
    report = {
        'schema': 1,
        'source': {'bytes': len(original), 'sha256': digest},
        'output': {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()},
        'tools': {'ktx': gw.tool_version(ktx), 'python': sys.version.split()[0],
                  'numpy': np.__version__, 'pillow': PIL.__version__},
        'settings': {'geometry': GEOMETRY, 'picture_rdo': PICTURE_RDO,
                     'morph_normals': {'threshold': MORPH_NORMAL_THRESHOLD, **normals}},
        'pictures': {'png_bytes': sum(p['png_bytes'] for p in pictures),
                     'ktx2_bytes': sum(p['ktx2_bytes'] for p in pictures), 'images': pictures},
        'verify': verify,
    }
    return data, report, round(time.time() - started, 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--ktx', default=DEFAULT_KTX, help='ktx de KTX-Software')
    parser.add_argument('--jobs', type=int, default=4, help='imágenes a la vez')
    parser.add_argument('--work', type=Path,
                        help='guarda aquí lo intermedio: otra vuelta salta lo ya hecho')
    parser.add_argument('--check', action='store_true',
                        help='reconstruye y compara con SALIDA, sin escribir')
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding='utf-8')
    if shutil.which(args.ktx) is None and not Path(args.ktx).exists():
        sys.exit(f'No encuentro ktx de KTX-Software ({args.ktx}). Instálalo o pasa --ktx RUTA.')
    if args.output.resolve() == args.source.resolve():
        sys.exit('SALIDA no puede ser ENTRADA: el original no se toca.')
    with tempfile.TemporaryDirectory(prefix='iris-avatar-') as temporary:
        work = args.work or Path(temporary)
        work.mkdir(parents=True, exist_ok=True)
        try:
            data, report, seconds = build(args.source, args.ktx, work, args.jobs)
        except gw.WebCopyError as error:
            sys.exit(str(error))
    if args.check:
        same = args.output.exists() and args.output.read_bytes() == data
        print('Igual que SALIDA.' if same else 'DIFERENTE de SALIDA.')
        return 0 if same else 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    text = json.dumps(report, indent=1, ensure_ascii=False) + '\n'
    args.output.with_suffix('.json').write_bytes(text.encode())
    whole, png, ktx2 = (n / 2 ** 20 for n in (
        report['source']['bytes'], report['pictures']['png_bytes'],
        report['pictures']['ktx2_bytes']))
    print(f'Listo: {whole:.1f} MB -> {len(data) / 2 ** 20:.1f} MB en {seconds} s '
          f'(imágenes {png:.1f} -> {ktx2:.1f} MB)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
