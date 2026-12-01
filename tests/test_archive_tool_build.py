"""The bundled 7-Zip (RAR and 7z avatars): pinned selection, sealed ZIPs and runtime layout."""
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts import build_archive_tool as producer
from scripts import prepare_private_runtime as builder
from scripts import runtime_inventory as inventory

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def test_repository_pins_agree():
    manifest = (ROOT / "scripts/archive_tool_sources.json").read_bytes()
    pin = json.loads((ROOT / "scripts/runtime_sources.json").read_text("utf8"))
    tool = pin["archive_tool"]
    assert tool["build_sources_sha256"] == digest(manifest)
    sources = json.loads(manifest)
    assert sources["version"] == tool["version"]
    assert set(sources["files"]) == {"7z.exe", "7z.dll"}
    assert sources["installer"]["url"].startswith("https://github.com/ip7z/7zip/releases/download/")
    assert sources["source"]["url"].startswith("https://github.com/ip7z/7zip/releases/download/")
    inventory.validate_pin(pin)


@pytest.mark.parametrize("change", [
    {"producer": "scripts/other.py"}, {"filename": "7zip.zip"}, {"source_filename": "src.zip"},
    {"sha256": "not-a-hash"},
])
def test_inventory_rejects_an_altered_archive_tool_pin(change):
    pin = json.loads((ROOT / "scripts/runtime_sources.json").read_text("utf8"))
    pin["archive_tool"].update(change)
    with pytest.raises(inventory.DistributionError, match="archive tool"):
        inventory.validate_pin(pin)


def test_inventory_layout_admits_only_two_levels_under_tools_7zip():
    assert inventory._component("tools/7zip/7z.exe") == "archive-tool"
    with pytest.raises(inventory.DistributionError):
        inventory._component("tools/7zip/Lang/es.txt")
    with pytest.raises(inventory.DistributionError):
        inventory._component("tools/other/7z.exe")


@pytest.fixture
def produced(tmp_path, monkeypatch):
    payloads = {"7z.exe": b"MZ exe", "7z.dll": b"MZ dll", "License.txt": b"LGPL", "readme.txt": b"readme"}
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "7z-x64.exe").write_bytes(b"installer")
    (cache / "7z-src.7z").write_bytes(b"source")
    pin = {
        "schema": 1, "package": "7-Zip", "version": "26.06", "license": "LGPL-2.1-or-later",
        "homepage": "https://www.7-zip.org/",
        "installer": {"filename": "7z-x64.exe", "url": "https://example.invalid/i", "sha256": digest(b"installer")},
        "source": {"filename": "7z-src.7z", "url": "https://example.invalid/s", "sha256": digest(b"source")},
        "files": {name: digest(payloads[name]) for name in ("7z.exe", "7z.dll")},
        "notices": {name: digest(payloads[name]) for name in ("License.txt", "readme.txt")},
    }
    reads = []

    def read_member(extractor, installer, name):
        reads.append((extractor, name))
        return payloads[name]

    monkeypatch.setattr(producer, "read_member", read_member)
    monkeypatch.setattr(producer, "pe_imports", lambda path: ["KERNEL32.dll", "msvcrt.dll"])
    return tmp_path, cache, pin, payloads, reads


def test_producer_seals_the_selection_and_its_sources(produced):
    root, cache, pin, payloads, reads = produced
    result = producer.build(root / "out", cache, cache, pin, offline=True, extractor=Path("7z.exe"))
    assert {name for _, name in reads} == set(payloads)
    with zipfile.ZipFile(root / "out/iris-archive-tool.zip") as archive:
        assert set(archive.namelist()) == {
            "tools/7zip/7z.exe", "tools/7zip/7z.dll", "licenses/7zip/License.txt", "licenses/7zip/readme.txt",
            "licenses/7zip/NOTICE.txt", "licenses/7zip/components.json", "licenses/7zip/sources.json"}
        record, = json.loads(archive.read("licenses/7zip/components.json"))["licenses"]
        assert record["component"] == "archive-tool" and record["version"] == "26.06"
        assert set(record["files"]) <= set(archive.namelist())
        # Never two names that Windows treats as one file.
        assert len({name.casefold() for name in archive.namelist()}) == len(archive.namelist())
    with zipfile.ZipFile(root / "out/iris-archive-tool-sources.zip") as sources:
        assert sources.read("sources/7z-src.7z") == b"source"
    assert result["iris-archive-tool.zip"] == builder.file_hash(root / "out/iris-archive-tool.zip")
    # Deterministic: the same inputs give the same pinned bytes.
    assert producer.build(root / "again", cache, cache, pin, offline=True, extractor=Path("7z.exe")) == result


def test_producer_rejects_changed_members_and_foreign_dlls(produced, monkeypatch):
    root, cache, pin, payloads, _ = produced
    payloads["7z.dll"] = b"tampered"
    with pytest.raises(ValueError, match="hash mismatch"):
        producer.build(root / "out", cache, cache, pin, offline=True, extractor=Path("7z.exe"))
    assert not (root / "out").exists()
    payloads["7z.dll"] = b"MZ dll"
    monkeypatch.setattr(producer, "pe_imports", lambda path: ["VCRUNTIME140.dll"])
    with pytest.raises(ValueError, match="unbundled DLL"):
        producer.build(root / "out2", cache, cache, pin, offline=True, extractor=Path("7z.exe"))
    with pytest.raises(ValueError, match="exactly"):
        producer.build(root / "out3", cache, cache, {**pin, "files": {"7z.exe": "x"}}, offline=True)


@pytest.fixture
def tool_input(tmp_path, monkeypatch):
    root = tmp_path / "source"
    (root / "scripts").mkdir(parents=True)
    manifest = {"files": {"7z.exe": "unused", "7z.dll": "unused"}, "notices": {"License.txt": "unused"}}
    raw = json.dumps(manifest).encode()
    (root / "scripts/archive_tool_sources.json").write_bytes(raw)
    monkeypatch.setattr(builder, "ROOT", root)
    entries = {"tools/7zip/7z.exe": b"exe", "tools/7zip/7z.dll": b"dll", "licenses/7zip/License.txt": b"lgpl",
               "licenses/7zip/NOTICE.txt": b"notice", "licenses/7zip/sources.json": raw,
               "licenses/7zip/components.json": b'{"licenses": [{"component": "archive-tool"}]}'}
    return tmp_path, entries, {"build_sources_sha256": digest(raw)}


def pack(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return digest(path.read_bytes())


def test_runtime_extraction_takes_exactly_the_reviewed_members(tool_input):
    root, entries, spec = tool_input
    spec["sha256"] = pack(root / "tool.zip", entries)
    licenses, executables = builder.extract_archive_tool(root / "tool.zip", root / "stage", spec)
    assert licenses == [{"component": "archive-tool"}] and executables == ["tools/7zip/7z.exe"]
    assert (root / "stage/tools/7zip/7z.dll").read_bytes() == b"dll"


@pytest.mark.parametrize("name", ["tools/7zip/7zFM.exe", "tools/7zip/Lang/es.txt", "../escape.exe"])
def test_runtime_extraction_rejects_anything_else_before_writing(tool_input, name):
    root, entries, spec = tool_input
    entries[name] = b"bad"
    spec["sha256"] = pack(root / "tool.zip", entries)
    with pytest.raises(ValueError):
        builder.extract_archive_tool(root / "tool.zip", root / "stage", spec)
    assert not (root / "stage").exists()


def test_runtime_extraction_needs_every_member(tool_input):
    root, entries, spec = tool_input
    entries.pop("tools/7zip/7z.dll")
    spec["sha256"] = pack(root / "tool.zip", entries)
    with pytest.raises(ValueError, match="incomplete"):
        builder.extract_archive_tool(root / "tool.zip", root / "stage", spec)
