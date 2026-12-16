"""Builds the web copy of IRIS' avatar for the browser demo (pagina-iris/demo/).

    python pagina-iris/demo/tools/build_web_avatar.py            # writes the copy
    python pagina-iris/demo/tools/build_web_avatar.py --check    # rebuilds in memory, compares

Input:  face/animations/iris.vrm (only read; never modified).
Output: pagina-iris/demo/assets/iris-web.vrm and iris-web.json (settings, sizes, hashes and
        the expected bytes of every compressed buffer view for verify_web_avatar.mjs).

The author, Cristian Betancourt, authorised this compressed copy for the web (2026-12-03).
Its VRMC_vrm meta (name, authors, licence, credit notation, permissions) is copied
unchanged; see face/animations/LICENSE-IRIS-VRM.txt.

Needs: Python 3.10+ with numpy and Pillow, and KTX-Software 4.4 (`ktx create`). Encoding is
single-threaded so the same input and tools give the same bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gltf_web as gw  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / 'face' / 'animations' / 'iris.vrm'
OUT_DIR = ROOT / 'pagina-iris' / 'demo' / 'assets'
OUT_VRM = OUT_DIR / 'iris-web.vrm'
OUT_JSON = OUT_DIR / 'iris-web.json'
DEFAULT_KTX = r'C:\Program Files\KTX-Software\bin\ktx.exe' if sys.platform == 'win32' else 'ktx'

GEOMETRY = {
    # Mantissa bits of meshopt's exponential filter (shared exponent per vector). At 16 bits a
    # vertex 1.5 m from the origin moves at most 0.03 mm.
    'position_bits': 16,
    'normal_bits': 10,
    'morph_position_bits': 12,
    'morph_normal_bits': 8,
    'texcoord_bits': 16,
    # UVs in [0, 1] become unsigned short normalized on a 2^14 grid: 1/16 of a texel at 1024.
    'texcoord_grid_bits': 14,
}

# Morph NORMAL deltas are kept only for the expressions that close her eyes (blink, winks,
# joy, relaxed), shorter than 0.02 left out (about 1 degree); see
# gltf_web.Geometry.trim_morph_normals. These cost 0.4 MB; keeping every target's, 2.5 MB.
MORPH_NORMALS = {
    'keep_targets': ['IRIS_Parpadeo', 'IRIS_Guino_Izquierdo', 'IRIS_Guino_Derecho', 'IRIS_Alegria', 'IRIS_Relajada'],
    'threshold': 0.02,
}

# Materials seen up close in «Mimos»: her skin, eyes, lashes, make-up and mouth.
CLOSEUP_MATERIALS = re.compile(r'^(Material\.001__IRIS_00|esclera|pesta|IRIS_Maquillaje|IRIS_Boca|IRIS_Labio|iris_texture)')
# The face skin's own picture keeps UASTC (no blotches on soft gradients).
FACE_SKIN_MATERIAL = re.compile(r'^Material\.001__IRIS_00_0$')


def texture_policy(gltf: dict, index: int, slots: set, width: int, height: int, closeup: bool, face_skin: bool):
    """(codec, longest side, linear, rdo) for one image."""
    longest = max(width, height)
    if slots & gw.DATA_SLOTS and not slots & gw.COLOR_SLOTS:
        if 'normalTexture' in slots:
            return 'uastc', (512 if longest >= 1024 else 256), True, 3.0
        return 'etc1s', 256, True, 0.0  # metallic-roughness and other data MToon does not read
    if face_skin:
        # Full size, light RDO: her skin is an atlas of hundreds of small islands on black; at 1024
        # the black bled into every island's edge and the close-up showed grey blotches across her
        # cheeks and nose, worse when a cheek was stretched (2026-12-03).
        return 'uastc', 2048, False, 1.0
    if closeup:
        return 'etc1s', 1024, False, 0.0
    if slots == {'emissiveTexture'}:
        return 'etc1s', (1024 if longest >= 2048 else 512), False, 0.0
    return 'etc1s', (1024 if longest >= 2048 else 512), False, 0.0


def build(source: Path, ktx: str, work: Path, log=print):
    started = time.time()
    original, gltf, binary = gw.read_glb(source)
    meta_before = json.dumps(gltf.get('extensions', {}).get('VRMC_vrm', {}).get('meta'), sort_keys=True)

    # 1) Textures → KTX2.
    slots_by_image = gw.texture_slots(gltf)
    closeup_images, face_images = set(), set()
    for material in gltf.get('materials', []):
        name = material.get('name', '')
        if not CLOSEUP_MATERIALS.match(name):
            continue
        for slot, info in _material_textures(material):
            source_image = gltf['textures'][info]['source']
            closeup_images.add(source_image)
            if FACE_SKIN_MATERIAL.match(name) and slot in ('baseColorTexture', 'shadeMultiplyTexture'):
                face_images.add(source_image)
    texture_report = []
    replaced = {}
    for index, image in enumerate(gltf.get('images', [])):
        slots = slots_by_image.get(index)
        if not slots:
            continue  # thumbnails or unused pictures stay as they are
        raw = gw.view_bytes(gltf, binary, image['bufferView'])
        with Image.open(io.BytesIO(raw)) as probe:
            width, height = probe.size
        codec, cap, linear, rdo = texture_policy(gltf, index, slots, width, height,
                                                 index in closeup_images, index in face_images)
        pic, alpha = gw.prepare_image(raw, cap)
        encoded = gw.encode_picture(pic, work, f'{index:02d}', codec=codec, linear=linear, alpha=alpha,
                                    ktx=ktx, uastc_rdo=rdo)
        replaced[index] = encoded
        texture_report.append({'image': index, 'name': image.get('name', ''), 'slots': sorted(slots),
                               'source': f'{width}x{height}', 'web': f'{pic.width}x{pic.height}',
                               'codec': codec, 'linear': linear, 'alpha': alpha,
                               'png_bytes': len(raw), 'ktx2_bytes': len(encoded)})
        log(f'  image {index:2d} {image.get("name", "")[:34]:34s} {width}->{pic.width} {codec:5s} '
            f'{len(raw) // 1024:5d} KB -> {len(encoded) // 1024:4d} KB')

    # 2) Geometry → quantized + meshopt.
    geometry = gw.Geometry(gltf, binary, GEOMETRY)
    morph_normals = geometry.trim_morph_normals(set(MORPH_NORMALS['keep_targets']), MORPH_NORMALS['threshold'])
    geometry.reorder_vertices()
    geometry.plan()
    for index, encoded in replaced.items():
        view_index = gltf['images'][index]['bufferView']
        geometry.views[view_index] = ('raw', encoded)
        gltf['images'][index]['mimeType'] = 'image/ktx2'
    for texture in gltf.get('textures', []):
        if texture.get('source') in replaced:
            texture.setdefault('extensions', {})['KHR_texture_basisu'] = {'source': texture.pop('source')}
    if replaced:
        gw._require(gltf, 'KHR_texture_basisu')
    blob, verify = geometry.assemble()

    gltf.setdefault('asset', {}).setdefault('extras', {})['irisWebCopy'] = {
        'source': 'face/animations/iris.vrm',
        'tool': 'pagina-iris/demo/tools/build_web_avatar.py',
        'note': 'Copia comprimida para la demo web, autorizada por su autor. Licencia: LICENSE-IRIS-VRM.txt.',
    }
    meta_after = json.dumps(gltf.get('extensions', {}).get('VRMC_vrm', {}).get('meta'), sort_keys=True)
    if meta_before != meta_after:
        raise gw.WebCopyError('VRM meta changed; it must be copied as it is')
    data = gw.write_glb(gltf, blob)

    by_role = {}
    for item in geometry.report:
        role = by_role.setdefault(item['role'], {'raw': 0, 'encoded': 0, 'views': 0})
        role['raw'] += item['raw']
        role['encoded'] += item['encoded']
        role['views'] += 1
    report = {
        'schema': 1,
        'source': {'path': 'face/animations/iris.vrm', 'bytes': len(original),
                   'sha256': hashlib.sha256(original).hexdigest()},
        'output': {'path': 'pagina-iris/demo/assets/iris-web.vrm', 'bytes': len(data),
                   'sha256': hashlib.sha256(data).hexdigest()},
        'tools': {'ktx': gw.tool_version(ktx), 'python': sys.version.split()[0],
                  'numpy': __import__('numpy').__version__, 'pillow': __import__('PIL').__version__},
        'settings': {'geometry': GEOMETRY, 'morph_normals': {**MORPH_NORMALS, **morph_normals},
                     'primitives_reordered': geometry.reordered},
        'vrm_meta': json.loads(meta_after),
        'textures': {'png_bytes': sum(t['png_bytes'] for t in texture_report),
                     'ktx2_bytes': sum(t['ktx2_bytes'] for t in texture_report), 'images': texture_report},
        'geometry': {'by_role': by_role,
                     'raw_bytes': sum(r['raw'] for r in by_role.values()),
                     'encoded_bytes': sum(r['encoded'] for r in by_role.values())},
        'verify': verify,
        'seconds': round(time.time() - started, 1),
    }
    return data, report


def _material_textures(material: dict):
    out = []

    def walk(node):
        for key, value in node.items():
            if isinstance(value, dict):
                if 'index' in value and key.endswith('Texture'):
                    out.append((key, value['index']))
                else:
                    walk(value)
    walk(material)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--ktx', default=DEFAULT_KTX, help='path to KTX-Software ktx')
    parser.add_argument('--check', action='store_true', help='rebuild and compare with the committed copy')
    parser.add_argument('--keep-work', help='keep intermediate PNG/KTX2 files in this folder')
    args = parser.parse_args(argv)
    if shutil.which(args.ktx) is None and not Path(args.ktx).exists():
        sys.exit(f'No encuentro ktx de KTX-Software ({args.ktx}). Instálalo o pasa --ktx RUTA.')
    work_ctx = tempfile.TemporaryDirectory(prefix='iris-web-avatar-')
    work = Path(args.keep_work) if args.keep_work else Path(work_ctx.name)
    work.mkdir(parents=True, exist_ok=True)
    print(f'Copia web de {SOURCE.relative_to(ROOT)}')
    data, report = build(SOURCE, args.ktx, work)
    if args.check:
        current = OUT_VRM.read_bytes() if OUT_VRM.exists() else b''
        same = hashlib.sha256(current).hexdigest() == report['output']['sha256']
        print('Igual a la copia guardada.' if same else 'DIFERENTE de la copia guardada.')
        return 0 if same else 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_VRM.write_bytes(data)
    OUT_JSON.write_bytes((json.dumps(report, indent=1, ensure_ascii=False) + '\n').encode('utf-8'))  # LF on Windows too
    mb = lambda n: f'{n / 2 ** 20:.2f} MB'  # noqa: E731
    print(f'Listo: {mb(report["source"]["bytes"])} -> {mb(report["output"]["bytes"])} '
          f'(texturas {mb(report["textures"]["png_bytes"])} -> {mb(report["textures"]["ktx2_bytes"])}, '
          f'geometría {mb(report["geometry"]["raw_bytes"])} -> {mb(report["geometry"]["encoded_bytes"])}) '
          f'en {report["seconds"]} s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
