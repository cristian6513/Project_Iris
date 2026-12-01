"""RAR and 7z avatars converted by Core into the PMX ZIP the browser reads.

Most tests drive the real conversion with a stand-in for the 7-Zip process (RAR
archives cannot be created without WinRAR). The last ones use the real 7z.exe
when one is available (IRIS_7ZIP or an installed 7-Zip); CI without it skips them.
"""

import io
import os
import struct
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

import pytest
from fastapi.testclient import TestClient

from core import avatar_archives as archives
from core.asset_uploads import AssetUploadError, _validate_pmx_archive

RAR5 = b"Rar!\x1a\x07\x01\x00" + b"\x00" * 24
SEVEN = b"7z\xbc\xaf\x27\x1c\x00\x04" + b"\x00" * 24


def text(value: str) -> bytes:
    raw = value.encode("utf-16-le")
    return struct.pack("<i", len(raw)) + raw


def make_pmx(textures=(), materials=()) -> bytes:
    """A minimal PMX 2.0: one vertex, the texture table and materials (tex, sphere, mode, toon)."""
    data = b"PMX " + struct.pack("<f", 2.0) + bytes([8, 0, 0, 4, 1, 1, 2, 1, 1])
    data += text("modelo") + text("model") + text("") + text("")
    data += struct.pack("<i", 1) + bytes(32) + bytes([0]) + struct.pack("<h", 0) + bytes(4)
    data += struct.pack("<i", 0)
    data += struct.pack("<i", len(textures)) + b"".join(text(name) for name in textures)
    data += struct.pack("<i", len(materials))
    for texture, sphere, mode, toon in materials:
        data += text("mat") + text("mat") + bytes(16 + 12 + 4 + 12 + 1 + 16 + 4)
        data += struct.pack("<bb", texture, sphere) + bytes([mode])
        data += bytes([0]) + struct.pack("<b", toon) if toon is not None else bytes([1, 0])
        data += text("") + struct.pack("<i", 0)
    return data


def block(name, size=None, *, folder=False, **fields):
    lines = {"Path": name.replace("/", "\\"), "Folder": "+" if folder else "-",
             "Size": "" if folder else str(size), "Attributes": "D" if folder else "A",
             "Encrypted": "-", "Symbolic Link": "", "Hard Link": "", "Split Before": "-",
             "Split After": "-"}
    lines.update(fields)
    return "\n".join(f"{key} = {value}" for key, value in lines.items())


class FakeSevenZip:
    """Answers `l -slt` with a RAR-style listing and `x` by writing the requested files."""

    def __init__(self, files, *, header=None, extra=(), listing=None, code=0, tamper=None):
        self.files = dict(files)
        self.header = {"Type": "Rar5", "Encrypted": "-", "Multivolume": "-", "Volumes": "1", **(header or {})}
        self.extra = list(extra)
        self.listing = listing
        self.code = code
        self.tamper = tamper
        self.extracted = []
        self.calls = []

    def text(self):
        if self.listing is not None:
            return self.listing
        head = "\n".join(f"{key} = {value}" for key, value in {"Path": "avatar.rar", **self.header}.items())
        blocks = [block(name, None if data is None else len(data), folder=data is None)
                  for name, data in self.files.items()] + self.extra
        return f"7-Zip 26.06\n\n--\n{head}\n\n----------\n" + "\n\n".join(blocks) + "\n"

    def __call__(self, tool, args, work, *, timeout, watch=None):
        self.calls.append(args)
        if args[0] == "l":
            return self.code, self.text()
        out = Path(next(arg[2:] for arg in args if arg.startswith("-o")))
        names = (work / next(arg[5:] for arg in args if arg.startswith("-ir-@"))).read_text("utf-8").splitlines()
        for raw in names:
            name = raw.replace("\\", "/")
            target = out.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.files[name])
            self.extracted.append(name)
        if self.tamper:
            self.tamper(out)
        if watch:
            watch()
        return 0, "Everything is Ok"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    temps = tmp_path / "temp"
    temps.mkdir()
    made = []

    def mkdtemp(prefix="", **_):
        path = temps / f"{prefix}{len(made)}"
        path.mkdir()
        made.append(path)
        return str(path)

    monkeypatch.setattr(archives.tempfile, "mkdtemp", mkdtemp)

    def install(files, **options):
        stand_in = FakeSevenZip(files, **options)
        monkeypatch.setattr(archives, "_run", stand_in)
        stand_in.made = made
        return stand_in

    return install


def convert(content=RAR5, filename="avatar.rar", **options):
    return archives.convert_avatar_archive(content, filename, tool=Path("7z.exe"), **options)


def error_of(**options) -> AssetUploadError:
    with pytest.raises(AssetUploadError) as exc:
        convert(**options)
    return exc.value


# ── Model and textures ────────────────────────────────────────────────────


def test_one_pmx_keeps_only_the_textures_its_materials_use_with_utf8_names(fake):
    pmx = make_pmx(["tex\\肌.png", "Tex/目.PNG", "sph/光.spa", "toon/影.bmp", "unused.png"],
                   [(0, 2, 1, 3), (1, -1, 0, None)])
    stand_in = fake({
        "モデル": None, "モデル/リリィ.pmx": pmx, "モデル/tex/肌.png": b"skin", "モデル/tex/目.png": b"eye",
        "モデル/sph/光.spa": b"sphere", "モデル/toon/影.bmp": b"toon", "モデル/unused.png": b"no",
        "モデル/readme.txt": b"hi", "モデル/motion.vmd": b"vmd",
    })
    result = convert()
    assert (result.kind, result.filename, result.label) == ("pmx", "avatar.zip", "リリィ")
    with zipfile.ZipFile(io.BytesIO(result.data)) as archive:
        names = {info.filename: info for info in archive.infolist()}
        assert set(names) == {"モデル/リリィ.pmx", "モデル/tex/肌.png", "モデル/tex/目.png",
                              "モデル/sph/光.spa", "モデル/toon/影.bmp"}
        assert all(info.flag_bits & 0x800 for info in names.values())
        assert names["モデル/tex/肌.png"].compress_type == zipfile.ZIP_STORED
        assert names["モデル/リリィ.pmx"].compress_type == zipfile.ZIP_DEFLATED
        assert archive.read("モデル/リリィ.pmx") == pmx
    _validate_pmx_archive(result.data)
    # Only the model, then its textures, were extracted; never the readme or motions.
    assert "モデル/readme.txt" not in stand_in.extracted and "モデル/unused.png" not in stand_in.extracted


def test_texture_paths_resolve_like_the_browser():
    assert archives.texture_key("a/b/model.pmx", "..\\tex\\Skin.PNG") == "a/tex/skin.png"
    assert archives.texture_key("model.pmx", "./tex/./a.png") == "tex/a.png"
    assert archives.texture_key("model.pmx", "c:/a.png") is None
    pmx = make_pmx(["a.png", "s.sph", "t.bmp"], [(0, 1, 2, 2), (0, 1, 0, None)])
    assert archives.pmx_textures(pmx) == ["a.png", "s.sph", "t.bmp"]
    with pytest.raises(ValueError):
        archives.pmx_textures(pmx[:40])


def test_unreadable_texture_table_keeps_every_image(fake):
    broken = b"PMX " + struct.pack("<f", 2.0) + bytes([8, 0, 0, 4, 1, 1, 2, 1, 1]) + b"\xff" * 8
    fake({"m.pmx": broken, "a.png": b"a", "b/c.tga": b"c", "notes.txt": b"n"})
    with zipfile.ZipFile(io.BytesIO(convert().data)) as archive:
        assert set(archive.namelist()) == {"m.pmx", "a.png", "b/c.tga"}


def test_several_models_offer_a_list_then_pack_only_the_chosen_one(fake):
    one, two = make_pmx(["a.png"], [(0, -1, 0, None)]), make_pmx(["b.png"], [(0, -1, 0, None)])
    stand_in = fake({"v1/普通.pmx": one, "v2/变身.pmx": two, "v1/a.png": b"a", "v2/b.png": b"b"})
    choice = convert()
    assert choice.kind == "choose" and not choice.data
    assert [(row["id"], row["label"], row["kind"]) for row in choice.models] == [
        ("v1\\普通.pmx", "普通", "pmx"), ("v2\\变身.pmx", "变身", "pmx")]
    assert stand_in.extracted == []
    result = convert(model="v2\\变身.pmx")
    assert (result.kind, result.filename, result.label) == ("pmx", "avatar-2.zip", "变身")
    with zipfile.ZipFile(io.BytesIO(result.data)) as archive:
        assert set(archive.namelist()) == {"v2/变身.pmx", "v2/b.png"}
    assert error_of(model="v3\\nada.pmx").args[0] == archives.MESSAGES["choice"]


def test_same_named_variants_are_told_apart_by_folder(fake):
    pmx = make_pmx()
    fake({"A/model.pmx": pmx, "B/model.pmx": pmx, "B/model.vrm": b"glTF"})
    labels = [row["label"] for row in convert().models]
    assert labels == ["A/model", "B/model", "B/model (VRM)"]


def test_a_single_vrm_is_returned_as_the_vrm(fake):
    fake({"Avatar": None, "Avatar/Chica.vrm": b"glTF-vrm-bytes", "Avatar/LEEME.txt": b"x"})
    result = convert(content=SEVEN, filename="chica.7z")
    assert (result.kind, result.data, result.filename, result.label) == (
        "vrm", b"glTF-vrm-bytes", "Chica.vrm", "Chica")


@pytest.mark.parametrize("files, expected", [
    ({"m/model.fbx": b"f", "m/model.uemodel": b"u", "m/t.png": b"t"}, "modelos FBX y Unreal"),
    ({"m/model.fbx": b"f"}, "un modelo FBX"),
    ({"m/old.pmd": b"p"}, "PMD"),
    ({"inner.zip": b"PK"}, "otro archivo comprimido"),
    ({"readme.txt": b"r"}, "ningún modelo PMX"),
])
def test_nothing_usable_says_what_was_found(fake, files, expected):
    fake(files)
    message = str(error_of())
    assert message.startswith(archives.MESSAGES["nothing"]) and expected in message


# ── Listing rules ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["..\\evil.pmx", "a\\..\\..\\evil.pmx", "C:\\evil.pmx", "\\abs.pmx",
                                  "a\\\\b.pmx", "bad\x01.pmx", "file.png:stream"])
def test_invalid_paths_reject_the_whole_archive(fake, name):
    fake({"m.pmx": make_pmx()}, extra=[block(name, 3)])
    assert error_of().args[0] == archives.MESSAGES["path"]


@pytest.mark.parametrize("fields", [{"Symbolic Link": "../../Windows"}, {"Hard Link": "m.pmx"},
                                    {"Attributes": "AL"}, {"Attributes": "A lrwxrwxrwx"},
                                    {"Attributes": "_ crw-r--r--"}])
def test_links_and_special_files_are_rejected(fake, fields):
    fake({"m.pmx": make_pmx()}, extra=[block("link.png", 3, **fields)])
    assert error_of().args[0] == archives.MESSAGES["link"]


def test_encrypted_entries_or_headers_fail_with_the_password_message(fake):
    fake({"m.pmx": make_pmx()}, extra=[block("t.png", 3, Encrypted="+")])
    assert error_of().args[0] == archives.MESSAGES["encrypted"]
    fake({"m.pmx": make_pmx()}, header={"Encrypted": "+"})
    assert error_of().args[0] == archives.MESSAGES["encrypted"]
    fake({}, listing="ERROR: avatar.rar : Cannot open encrypted archive. Wrong password?\n", code=2)
    assert error_of().args[0] == archives.MESSAGES["encrypted"]


def test_a_failed_rar_never_reads_as_encrypted_from_its_header_line():
    output = "--\nPath = a.rar\nType = Rar5\nEncrypted = -\n\nERROR: Data Error : m.pmx\n"
    assert archives._tool_error(2, output).args[0] == archives.MESSAGES["damaged"]


@pytest.mark.parametrize("output, key", [
    ("Unexpected end of archive", "incomplete"), ("Missing volume : a.part2.rar", "split"),
    ("ERROR: Memory usage limit was exceeded.", "memory"), ("CRC Failed : m.pmx", "damaged"),
    ("Can not open the file as archive", "unreadable"),
])
def test_tool_errors_become_plain_messages(output, key):
    assert archives._tool_error(2, output).args[0] == archives.MESSAGES[key]


def test_volumes_are_detected_by_name_listing_and_entries(fake):
    stand_in = fake({"m.pmx": make_pmx()})
    for name in ("avatar.part1.rar", "avatar.part02.rar", "avatar.7z.001", "avatar.r00", "avatar.zip.003"):
        assert error_of(filename=name).args[0] == archives.MESSAGES["split"]
    assert stand_in.calls == []
    fake({"m.pmx": make_pmx()}, header={"Multivolume": "+", "Volumes": "3"})
    assert error_of().args[0] == archives.MESSAGES["split"]
    fake({"m.pmx": make_pmx()}, extra=[block("t.png", 3, **{"Split After": "+"})])
    assert error_of().args[0] == archives.MESSAGES["split"]


def test_duplicates_and_file_folder_clashes_are_rejected(fake):
    fake({"Tex/A.png": b"a", "m.pmx": make_pmx()}, extra=[block("tex/a.PNG", 1)])
    assert error_of().args[0] == archives.MESSAGES["duplicate"]
    fake({"tex": b"file", "tex/a.png": b"a", "m.pmx": make_pmx()})
    assert error_of().args[0] == archives.MESSAGES["duplicate"]


def test_too_many_entries_and_oversize_declarations(fake, monkeypatch):
    fake({"m.pmx": make_pmx()}, extra=[block(f"t{i}.png", 1) for i in range(archives.ARCHIVE_MAX_ENTRIES)])
    assert error_of().args[0] == archives.MESSAGES["entries"]
    fake({"m.pmx": make_pmx()}, extra=[block("big.pmx", archives.ENTRY_MAX_BYTES + 1)])
    assert error_of(model="big.pmx").args[0] == archives.MESSAGES["entry_size"]
    pmx = make_pmx(["a.png", "b.png"], [(0, -1, 0, None), (1, -1, 0, None)])
    monkeypatch.setattr(archives, "MAX_DECODED_BYTES", len(pmx) + 3)
    fake({"m.pmx": pmx, "a.png": b"aa", "b.png": b"bb"})
    assert error_of().args[0] == archives.MESSAGES["content_size"]
    monkeypatch.setattr(archives, "ARCHIVE_MAX_BYTES", len(RAR5))
    assert error_of(content=RAR5 + b"x").args[0] == archives.MESSAGES["too_big"]


def test_windows_unsafe_names_fail_only_when_extracted(fake):
    pmx = make_pmx(["CON.png"], [(0, -1, 0, None)])
    fake({"m.pmx": pmx, "CON.png": b"c", "notes?.txt": b"n"})
    assert error_of().args[0] == archives.MESSAGES["path"]
    fake({"m.pmx": make_pmx(), "aux.txt": b"ignored", "notes?.txt": b"ignored"})
    assert convert().kind == "pmx"


# ── What lands on disk ────────────────────────────────────────────────────


@pytest.mark.parametrize("tamper", [
    lambda out: (out / "planted.png").write_bytes(b"x"),
    lambda out: (out / "m.pmx").write_bytes(b"PMX " + b"\x00" * 3),
    lambda out: (out / "m.pmx").unlink(),
])
def test_extraction_must_match_the_listing_exactly(fake, tamper):
    fake({"m.pmx": make_pmx()}, tamper=tamper)
    assert error_of().args[0] == archives.MESSAGES["changed"]


def test_watchdog_stops_an_extraction_that_writes_more_than_declared(fake):
    fake({"m.pmx": make_pmx()}, tamper=lambda out: (out / "m.pmx").write_bytes(b"x" * (2 * archives.MiB)))
    assert error_of().args[0] == archives.MESSAGES["content_size"]


def test_temporary_folder_is_removed_after_success_and_failure(fake):
    stand_in = fake({"m.pmx": make_pmx()})
    convert()
    fake({"m.pmx": make_pmx()}, tamper=lambda out: (out / "x.png").write_bytes(b"x"))
    error_of()
    assert len(stand_in.made) == 2 and not any(path.exists() for path in stand_in.made)


def test_one_conversion_at_a_time(fake):
    fake({"m.pmx": make_pmx()})
    assert archives._busy.acquire(blocking=False)
    try:
        assert error_of().status_code == 429
    finally:
        archives._busy.release()
    assert convert().kind == "pmx"


def test_only_rar_and_7z_signatures_are_converted(fake):
    stand_in = fake({"m.pmx": make_pmx()})
    assert error_of(content=b"PK\x03\x04rest", filename="a.rar").args[0] == archives.MESSAGES["zip"]
    assert error_of(content=b"MZ\x90\x00", filename="a.7z").args[0] == archives.MESSAGES["not_archive"]
    assert stand_in.calls == []
    # A RAR renamed .zip (seen in a tester's downloads) is converted by its content.
    assert convert(filename="avatar 2.zip").filename == "avatar 2.zip"


def test_extraction_arguments_never_prompt_or_follow_wildcards(fake):
    stand_in = fake({"m.pmx": make_pmx()})
    convert()
    listing, extraction = stand_in.calls
    assert listing[:2] == ["l", "-slt"] and "-trar5" in listing and listing[-2] == "--"
    for flag in ("-spd", "-y", f"-p{archives.DUMMY_PASSWORD}", "-smemx1g", "-sccUTF-8", "-scsUTF-8"):
        assert flag in extraction
    assert extraction[-2:] == ["--", "avatar.rar"]


# ── Finding the decoder ───────────────────────────────────────────────────


class Runtime:
    def __init__(self, base, packaged=True):
        self.base, self.packaged = base, packaged


def test_packaged_tool_is_only_the_attested_layout(tmp_path):
    base = tmp_path / "Iris"
    folder = base / "tools" / "7zip"
    folder.mkdir(parents=True)
    with pytest.raises(AssetUploadError) as exc:
        archives.archive_tool(Runtime(base))
    assert exc.value.status_code == 503
    (folder / "7z.exe").write_bytes(b"MZ")
    (folder / "7z.dll").write_bytes(b"MZ")
    assert archives.archive_tool(Runtime(base)) == folder / "7z.exe"
    (folder / "7zFM.exe").write_bytes(b"MZ")
    with pytest.raises(AssetUploadError):
        archives.archive_tool(Runtime(base))


def test_packaged_iris_ignores_the_development_override(tmp_path, monkeypatch):
    other = tmp_path / "other" / "7z.exe"
    other.parent.mkdir()
    other.write_bytes(b"MZ")
    (other.parent / "7z.dll").write_bytes(b"MZ")
    monkeypatch.setenv(archives.SEVEN_ZIP_ENV, str(other))
    with pytest.raises(AssetUploadError):
        archives.archive_tool(Runtime(tmp_path / "Iris"))
    assert archives.archive_tool(Runtime(tmp_path, packaged=False)) == other


def test_development_without_7zip_explains_what_to_do(tmp_path, monkeypatch):
    monkeypatch.delenv(archives.SEVEN_ZIP_ENV, raising=False)
    for variable in ("ProgramW6432", "ProgramFiles"):
        monkeypatch.setenv(variable, str(tmp_path))
    with pytest.raises(AssetUploadError) as exc:
        archives.archive_tool(Runtime(tmp_path, packaged=False))
    assert exc.value.args[0] == archives.MESSAGES["no_tool"]


# ── The route ─────────────────────────────────────────────────────────────


@pytest.fixture
def route_client():
    from core import websocket_server as core

    return TestClient(core.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50123))


def test_route_returns_the_zip_or_the_list_and_stores_nothing(route_client, monkeypatch):
    calls = []

    def converted(content, filename, *, model=None):
        calls.append((content, filename, model))
        if model is None:
            return archives.ConvertedAvatar("choose", models=[{"id": "a\\b.pmx", "label": "b", "kind": "pmx", "size": 1}])
        return archives.ConvertedAvatar("pmx", b"PK-zip", "chica.zip", "モデル_一")

    monkeypatch.setattr(archives, "convert_avatar_archive", converted)
    response = route_client.post("/api/avatar/convert", files={"file": ("chica.rar", RAR5)})
    assert response.status_code == 200 and response.json()["status"] == "choose"
    response = route_client.post("/api/avatar/convert", files={"file": ("chica.rar", RAR5)},
                                 data={"model": "a\\b.pmx"})
    assert response.status_code == 200 and response.content == b"PK-zip"
    assert response.headers["x-iris-avatar-kind"] == "pmx"
    assert response.headers["x-iris-avatar-label"] == "%E3%83%A2%E3%83%87%E3%83%AB_%E4%B8%80"
    assert calls[-1] == (RAR5, "chica.rar", "a\\b.pmx")


def test_route_explains_split_names_and_other_formats(route_client, monkeypatch):
    monkeypatch.setattr(archives, "convert_avatar_archive", lambda *a, **k: pytest.fail("not converted"))
    response = route_client.post("/api/avatar/convert", files={"file": ("chica.7z.001", RAR5)})
    assert response.status_code == 400 and response.json()["detail"] == archives.MESSAGES["split"]
    response = route_client.post("/api/avatar/convert", files={"file": ("chica.exe", RAR5)})
    assert response.status_code == 400


def test_route_rejects_unauthorized_origins_before_reading(route_client):
    response = route_client.post("/api/avatar/convert", headers={"host": "evil.example"},
                                 files={"file": ("chica.rar", RAR5)})
    assert response.status_code == 403


# ── With the real 7-Zip ───────────────────────────────────────────────────


def real_tool():
    try:
        return archives.archive_tool(Runtime(Path.cwd(), packaged=False))
    except AssetUploadError:
        return None


TOOL = real_tool()
needs_7zip = pytest.mark.skipif(TOOL is None, reason="7-Zip not available (set IRIS_7ZIP)")


def seven(tmp_path, files, *switches, name="avatar.7z"):
    source = tmp_path / "source"
    for relative, data in files.items():
        target = source.joinpath(*PurePosixPath(relative).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    output = tmp_path / name
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.run([str(TOOL), "a", "-t7z", "-bso0", "-bsp0", *switches, str(output), "."],
                   cwd=source, check=True, creationflags=flags, stdin=subprocess.DEVNULL)
    return output


@needs_7zip
def test_real_7z_with_japanese_names_converts_to_the_browser_zip(tmp_path):
    pmx = make_pmx(["テクスチャ\\肌 [1].png", "toon.bmp"], [(0, -1, 0, 1)])
    archive = seven(tmp_path, {"キャラ/キャラ.pmx": pmx, "キャラ/テクスチャ/肌 [1].png": b"\x89PNG",
                               "キャラ/toon.bmp": b"BM", "キャラ/説明.txt": b"readme"})
    result = archives.convert_avatar_archive(archive.read_bytes(), "キャラ.7z", tool=TOOL)
    with zipfile.ZipFile(io.BytesIO(result.data)) as converted:
        assert set(converted.namelist()) == {"キャラ/キャラ.pmx", "キャラ/テクスチャ/肌 [1].png", "キャラ/toon.bmp"}
        assert converted.read("キャラ/キャラ.pmx") == pmx
    _validate_pmx_archive(result.data)


@needs_7zip
@pytest.mark.parametrize("switches", [["-pclave"], ["-pclave", "-mhe=on"]])
def test_real_encrypted_7z_fails_fast_with_the_password_message(tmp_path, switches):
    archive = seven(tmp_path, {"m.pmx": make_pmx()}, *switches)
    with pytest.raises(AssetUploadError) as exc:
        archives.convert_avatar_archive(archive.read_bytes(), "a.7z", tool=TOOL)
    assert exc.value.args[0] == archives.MESSAGES["encrypted"]


@needs_7zip
def test_real_first_volume_renamed_7z_reports_an_incomplete_archive(tmp_path):
    seven(tmp_path, {"m.pmx": make_pmx() + os.urandom(300_000)}, "-v100k", "-mx0")
    first = tmp_path / "avatar.7z.001"
    with pytest.raises(AssetUploadError) as exc:
        archives.convert_avatar_archive(first.read_bytes(), "avatar.7z", tool=TOOL)
    assert exc.value.args[0] in {archives.MESSAGES["incomplete"], archives.MESSAGES["split"]}


@needs_7zip
def test_real_7z_with_only_a_vrm_and_with_nothing_usable(tmp_path):
    archive = seven(tmp_path, {"chica/chica.vrm": b"glTF fake"})
    result = archives.convert_avatar_archive(archive.read_bytes(), "chica.7z", tool=TOOL)
    assert (result.kind, result.data) == ("vrm", b"glTF fake")
    other = seven(tmp_path / "b", {"model.fbx": b"fbx"})
    with pytest.raises(AssetUploadError) as exc:
        archives.convert_avatar_archive(other.read_bytes(), "x.7z", tool=TOOL)
    assert "FBX" in exc.value.args[0]
