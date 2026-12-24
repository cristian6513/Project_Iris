"""scripts/compress_avatar.py on a tiny made-up VRM: what changes, and what must not.

It needs Pillow, which IRIS itself does not use, and KTX-Software's `ktx`: without them it is
skipped. Run it with the Python that builds the avatar:
    python -m pytest -q --noconftest tests/test_compress_avatar.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import shutil
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location(
        "compress_avatar", ROOT / "scripts/compress_avatar.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["compress_avatar"] = module
    spec.loader.exec_module(module)
    if shutil.which(module.DEFAULT_KTX) is None and not Path(module.DEFAULT_KTX).exists():
        pytest.skip("KTX-Software is not installed")
    return module


def picture(size: int, seed: int) -> bytes:
    ramp = np.linspace(0, 255, size, dtype=np.uint8)
    pixels = np.stack([np.tile(ramp, (size, 1)), np.tile(ramp[:, None], (1, size)),
                       np.full((size, size), seed, np.uint8)], axis=2)
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, "PNG")
    return out.getvalue()


def described(path: Path) -> dict:
    data = path.read_bytes()
    return json.loads(data[20:20 + int.from_bytes(data[12:16], "little")])


@pytest.fixture
def vrm(tool, tmp_path):
    """A 20 x 20 sheet with a smile, three pictures and the least VRM around them."""
    side = 20
    x, y = np.meshgrid(np.linspace(-1, 1, side), np.linspace(0, 1.5, side))
    count = side * side
    position = np.stack([x, y, x * y * 0.1], axis=2).reshape(-1, 3).astype("<f4")
    normal = np.tile(np.array([0, 0, 1], "<f4"), (count, 1))
    uv = np.stack([(x + 1) / 2, y / 1.5], axis=2).reshape(-1, 2).astype("<f4")
    corner = np.arange(count).reshape(side, side)[:-1, :-1].reshape(-1)
    triangles = np.stack([corner, corner + 1, corner + side, corner + 1, corner + side + 1,
                          corner + side], axis=1).reshape(-1).astype("<u4")
    smile = (np.random.default_rng(3).random((count, 3)) * 0.01).astype("<f4")
    parts = [position, normal, uv, triangles, smile, smile * 20,
             picture(64, 10), picture(64, 128), picture(512, 200)]
    blob, views = bytearray(), []
    for part in parts:
        data = part if isinstance(part, bytes) else part.tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob += data + b"\0" * (-len(data) % 4)
    accessors = [
        {"bufferView": view, "componentType": kind, "count": number, "type": shape}
        for view, kind, number, shape in [
            (0, 5126, count, "VEC3"), (1, 5126, count, "VEC3"), (2, 5126, count, "VEC2"),
            (3, 5125, len(triangles), "SCALAR"), (4, 5126, count, "VEC3"),
            (5, 5126, count, "VEC3"),
        ]
    ]
    for index, data in ((0, position), (4, smile)):
        accessors[index] |= {"min": data.min(0).tolist(), "max": data.max(0).tolist()}
    gltf = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "head", "children": [1]}, {"name": "face", "mesh": 0}],
        "buffers": [{"byteLength": len(blob)}], "bufferViews": views, "accessors": accessors,
        "images": [{"bufferView": 6 + i, "mimeType": "image/png", "name": name}
                   for i, name in enumerate(("skin", "relief", "metal"))],
        "textures": [{"source": 0}, {"source": 1}, {"source": 2}],
        "materials": [{"name": "Skin", "normalTexture": {"index": 1}, "pbrMetallicRoughness": {
            "baseColorTexture": {"index": 0}, "metallicRoughnessTexture": {"index": 2}}}],
        "meshes": [{"extras": {"targetNames": ["Smile"]}, "primitives": [{
            "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3,
            "material": 0, "targets": [{"POSITION": 4, "NORMAL": 5}]}]}],
        "extensionsUsed": ["VRMC_vrm"],
        "extensions": {"VRMC_vrm": {
            "specVersion": "1.0", "humanoid": {"humanBones": {"head": {"node": 0}}},
            "meta": {"name": "Prueba", "authors": ["Nadie"],
                     "licenseUrl": "https://vrm.dev/licenses/1.0/"}}},
    }
    path = tmp_path / "prueba.vrm"
    path.write_bytes(tool.gw.write_glb(gltf, bytes(blob)))
    return path


def test_it_shrinks_what_is_drawn_and_keeps_who_she_is(tool, vrm, tmp_path):
    before = vrm.read_bytes()
    out = tmp_path / "out" / "prueba-c.vrm"
    assert tool.main([str(vrm), str(out), "--work", str(tmp_path / "work")]) == 0

    assert vrm.read_bytes() == before
    old, new = described(vrm), described(out)
    assert set(new["extensionsRequired"]) == {"KHR_texture_basisu", "EXT_meshopt_compression"}
    assert {image["mimeType"] for image in new["images"]} == {"image/ktx2"}
    for key in ("nodes", "materials", "extensions"):
        assert new[key] == old[key]
    assert new["meshes"][0]["extras"] == old["meshes"][0]["extras"]
    assert list(new["meshes"][0]["primitives"][0]["targets"][0]) == ["POSITION", "NORMAL"]

    report = json.loads(out.with_suffix(".json").read_text("utf-8"))
    skin, relief, metal = report["pictures"]["images"]
    assert (skin["codec"], skin["result"], skin["linear"]) == ("uastc", "64x64", False)
    assert (relief["codec"], relief["result"], relief["linear"]) == ("uastc", "64x64", True)
    assert (metal["codec"], metal["result"]) == ("etc1s", "256x256")
    assert min(skin["psnr"], relief["psnr"]) > 40

    # The same input and tools give the same file, and a different one is noticed.
    arguments = [str(vrm), str(out), "--check", "--work", str(tmp_path / "work")]
    assert tool.main(arguments) == 0
    out.write_bytes(out.read_bytes() + b"\0")
    assert tool.main(arguments) == 1


def test_it_refuses_what_it_should_not_touch(tool, vrm, tmp_path):
    out = tmp_path / "c.vrm"
    with pytest.raises(SystemExit, match="no puede ser ENTRADA"):
        tool.main([str(vrm), str(vrm)])
    assert tool.main([str(vrm), str(out)]) == 0
    with pytest.raises(SystemExit, match="ya está comprimido"):
        tool.main([str(out), str(tmp_path / "d.vrm")])

    _, gltf, blob = tool.gw.read_glb(vrm)
    del gltf["extensions"]
    plain = tmp_path / "plain.vrm"
    plain.write_bytes(tool.gw.write_glb(gltf, bytes(blob)))
    with pytest.raises(SystemExit, match="no es un VRM 1.0"):
        tool.main([str(plain), str(out)])
