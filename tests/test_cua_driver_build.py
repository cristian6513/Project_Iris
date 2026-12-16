"""The computer-use driver ships with IRIS: pinned, fetched at build time, staged, credited.

No network: the archives here are built in the test (scripts/prepare_private_runtime.py,
scripts/runtime_inventory.py; Permisos › «Control del equipo», 2026-12-15). Its third-party
notices (scripts/cua_driver_notices/) are checked here as the repository holds them.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import stat
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import prepare_private_runtime as builder
from scripts import runtime_inventory as inventory
from scripts.distribution_assets import DistributionError
from tests.test_private_runtime_build import _with_hermes_python, build_inputs  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]
# The real 0.52.0 archive, as downloaded and reviewed on 2026-12-15: six files at its top level.
RELEASE = {"cua-driver.exe": b"MZ driver", "cua-driver-uia.exe": b"MZ uiaccess worker",
           "cua-cursor-theme.exe": b"MZ cursor themes", "cua_driver_sdk.dll": b"MZ sdk",
           "cua_driver_node_runtime.node": b"MZ node addon", "cua_driver_abi.h": b"/* abi */"}
SHIPPED = ["tools/cua-driver/cua-cursor-theme.exe", "tools/cua-driver/cua-driver-uia.exe",
           "tools/cua-driver/cua-driver.exe"]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def repository_pin() -> dict:
    return json.loads((ROOT / "scripts/runtime_sources.json").read_bytes())


# ── The pin ──


def test_the_pin_names_one_github_release_with_its_hash_size_and_mit_notice():
    pin = repository_pin()
    driver = pin["cua_driver"]
    inventory.validate_pin(pin)
    assert driver["version"] == "0.52.0"
    assert driver["url"] == ("https://github.com/trycua/cua/releases/download/cua-driver-rs-v0.52.0/"
                             "cua-driver-rs-0.52.0-windows-x86_64-binary.zip")
    # The same archive the engine's own lockfile pins for win32-x64 (Hermes 1.0.0).
    assert driver["sha256"] == "788178cbdcce4de0121f6d04ef6cb5e9d512503371e60a70563aa6f69cdd50af"
    assert driver["size"] == 32_339_205
    notice = (ROOT / driver["license_file"]).read_bytes()
    assert digest(notice) == driver["license_sha256"]
    assert notice.startswith(b"MIT License") and b"Cua AI, Inc." in notice
    assert driver["notices"] == "scripts/cua_driver_notices/notices.json"
    assert digest((ROOT / driver["notices"]).read_bytes()) == driver["notices_sha256"]


@pytest.mark.parametrize("change", [
    {"url": "http://github.com/trycua/cua/releases/download/cua-driver-rs-v0.52.0/"
            "cua-driver-rs-0.52.0-windows-x86_64-binary.zip"},
    {"url": "https://example.com/trycua/cua/releases/download/cua-driver-rs-v0.52.0/"
            "cua-driver-rs-0.52.0-windows-x86_64-binary.zip"},
    {"url": "https://github.com/trycua/cua/releases/download/cua-driver-rs-v0.52.0/"
            "cua-driver-rs-0.52.0-windows-aarch64-binary.zip"},
    {"version": "0.52.1"},
    {"filename": "cua-driver.zip"},
    {"sha256": "0" * 63},
    {"size": True},
    {"size": 0},
    {"license": "AGPL-3.0"},
    {"license_file": "LICENSE"},
    {"license_source": "https://github.com/trycua/cua/blob/main/LICENSE.md"},
    {"notices": "scripts/notices.json"},
    {"notices_sha256": "0" * 63},
    {"autostart": True},
])
def test_any_other_driver_pin_is_refused(change):
    pin = repository_pin()
    pin["cua_driver"].update(change)
    with pytest.raises(DistributionError, match="cua-driver"):
        inventory.validate_pin(pin)


def test_a_pin_without_the_driver_notices_is_refused():
    pin = repository_pin()
    pin["cua_driver"].pop("notices_sha256")
    with pytest.raises(DistributionError, match="cua-driver"):
        inventory.validate_pin(pin)


def test_a_pin_without_the_driver_is_still_valid():
    pin = repository_pin()
    pin.pop("cua_driver")
    inventory.validate_pin(pin)


# ── Staging at build time ──


@pytest.fixture
def driver(tmp_path, monkeypatch):
    root = tmp_path / "source"
    notice = b"MIT License\n\nCopyright (c) 2025 Cua AI, Inc.\n"
    (root / "scripts/third-party").mkdir(parents=True)
    (root / "scripts/third-party/cua-driver-LICENSE.txt").write_bytes(notice)
    monkeypatch.setattr(builder, "ROOT", root)
    spec = copy.deepcopy(repository_pin()["cua_driver"])
    spec["license_sha256"] = digest(notice)
    write_notices(root, spec)
    return tmp_path, spec, dict(RELEASE)


def write_notices(root: Path, spec: dict, *, edit=None) -> dict:
    """A small reviewed-notices manifest in the synthetic repository, for the archive ``spec`` pins."""
    texts = root / "scripts/cua_driver_notices/texts"
    texts.mkdir(parents=True, exist_ok=True)

    def notice(path: str, data: bytes) -> dict:
        (texts / digest(data)).write_bytes(data)
        return {"path": path, "sha256": digest(data), "size": len(data), "from": "crate"}

    document = {
        "schema_version": 1,
        "driver": {"version": spec["version"], "archive_sha256": spec["sha256"]},
        "driver_files": [notice("THIRD_PARTY_NOTICES.md", b"# Third-party notices\n")],
        "seen_in_binaries": ["serde 1.0.228"],
        "records": [
            {"package": "serde", "version": "1.0.228", "license": "MIT OR Apache-2.0",
             "source": "https://static.crates.io/crates/serde/serde-1.0.228.crate", "checksum": "a" * 64,
             "files": [notice("crates/serde-1.0.228/LICENSE-MIT", b"MIT License\r\n\r\nCopyright (c) serde\r\n")]},
            {"package": "Inter (tipo de letra)", "version": "4.001", "license": "OFL-1.1",
             "source": "https://github.com/rsms/inter",
             "files": [notice("fonts/Inter-4.001/Inter-OFL.txt", b"SIL OPEN FONT LICENSE Version 1.1\n")]},
        ],
    }
    if edit:
        edit(document)
    data = json.dumps(document).encode()
    (root / "scripts/cua_driver_notices/notices.json").write_bytes(data)
    spec["notices_sha256"] = digest(data)
    return document


def pack(tmp_path: Path, spec: dict, entries: dict, *, mutate=None, encrypt: str = "") -> Path:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            if mutate:
                mutate(info)
            archive.writestr(info, value)
    data = buffer.getvalue()
    if encrypt:  # zipfile never writes the flag itself: set it in that member's central directory entry
        data = bytearray(data)
        at = data.find(b"PK\x01\x02")
        while at != -1:
            length = int.from_bytes(data[at + 28:at + 30], "little")
            if bytes(data[at + 46:at + 46 + length]).decode().endswith(encrypt):
                data[at + 8] |= 1
            at = data.find(b"PK\x01\x02", at + 46)
        data = bytes(data)
    path = tmp_path / spec["filename"]
    path.write_bytes(data)
    spec.update(sha256=digest(data), size=len(data))
    if (tmp_path / "source/scripts/cua_driver_notices").is_dir():  # they name the archive by its hash
        write_notices(tmp_path / "source", spec)
    return path


def test_the_driver_and_its_helpers_are_staged_without_the_sdk_and_credited(driver):
    tmp_path, spec, entries = driver
    archive = pack(tmp_path, spec, entries)
    stage = tmp_path / "stage"
    licenses, executables = builder.extract_cua_driver(archive, stage, spec)
    assert sorted(str(path.relative_to(stage).as_posix()) for path in (stage / "tools").rglob("*")
                  if path.is_file()) == SHIPPED
    assert (stage / "tools/cua-driver/cua-driver.exe").read_bytes() == b"MZ driver"
    assert executables == SHIPPED
    assert licenses == [
        {"component": "cua-driver", "package": "cua-driver", "version": "0.52.0", "license": "MIT",
         "files": ["licenses/cua-driver/LICENSE.txt", "licenses/cua-driver/THIRD_PARTY_NOTICES.md"],
         "source": spec["url"]},
        {"component": "cua-driver", "package": "serde", "version": "1.0.228", "license": "MIT OR Apache-2.0",
         "files": ["licenses/cua-driver/crates/serde-1.0.228/LICENSE-MIT"],
         "source": "https://static.crates.io/crates/serde/serde-1.0.228.crate"},
        {"component": "cua-driver", "package": "Inter (tipo de letra)", "version": "4.001", "license": "OFL-1.1",
         "files": ["licenses/cua-driver/fonts/Inter-4.001/Inter-OFL.txt"], "source": "https://github.com/rsms/inter"},
    ]
    assert (stage / "licenses/cua-driver/LICENSE.txt").read_bytes().startswith(b"MIT License")
    # Byte for byte, CRLF included; the manifest goes along so the inventory can check them again.
    assert (stage / "licenses/cua-driver/crates/serde-1.0.228/LICENSE-MIT").read_bytes() == (
        b"MIT License\r\n\r\nCopyright (c) serde\r\n")
    assert digest((stage / "licenses/cua-driver/notices.json").read_bytes()) == spec["notices_sha256"]
    inventory.verify_cua_driver_notices(stage, spec)


def test_the_reviewed_lists_are_the_real_archive_and_ship_the_driver():
    assert set(builder.CUA_DRIVER_FILES) | set(builder.CUA_DRIVER_LEFT_OUT) == set(RELEASE)
    assert "cua-driver.exe" in builder.CUA_DRIVER_FILES
    assert not set(builder.CUA_DRIVER_FILES) & set(builder.CUA_DRIVER_LEFT_OUT)


@pytest.mark.parametrize("change", ["extra", "missing driver", "missing sdk", "folder", "alias", "sdk folder"])
def test_any_other_archive_content_stages_nothing(driver, change):
    """The pinned archive is reviewed file for file: a different layout means a different release."""
    tmp_path, spec, entries = driver
    if change == "extra":
        entries["README.md"] = b"readme"
    elif change == "missing driver":
        entries.pop("cua-driver.exe")
    elif change == "missing sdk":
        entries.pop("cua_driver_abi.h")
    elif change == "folder":
        entries = {"cua-driver-rs-0.52.0-windows-x86_64/" + name: value for name, value in entries.items()}
    elif change == "alias":
        entries["CUA-DRIVER.EXE"] = entries.pop("cua-driver.exe")
    else:
        entries["sdk/python/cua_driver/__init__.py"] = b"sdk"
    with pytest.raises(ValueError, match="Unexpected cua-driver archive contents"):
        builder.extract_cua_driver(pack(tmp_path, spec, entries), tmp_path / "stage", spec)
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize("change", ["hash", "size", "notice"])
def test_a_changed_archive_or_notice_stages_nothing(driver, change):
    tmp_path, spec, entries = driver
    archive = pack(tmp_path, spec, entries)
    if change == "hash":
        spec["sha256"] = digest(b"other")
    elif change == "size":
        spec["size"] += 1
    else:
        spec["license_sha256"] = digest(b"another notice")
    with pytest.raises(ValueError):
        builder.extract_cua_driver(archive, tmp_path / "stage", spec)
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize("name", ["../escape.exe", "con.exe", "C:/abs.exe", "tools/../../x.exe"])
def test_unsafe_member_names_stage_nothing(driver, name):
    tmp_path, spec, entries = driver
    entries[name] = b"bad"
    archive = pack(tmp_path, spec, entries)
    with pytest.raises((ValueError, DistributionError)):
        builder.extract_cua_driver(archive, tmp_path / "stage", spec)
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize("member", ["cua_driver_abi.h", "cua-driver-uia.exe"])
@pytest.mark.parametrize("kind", ["link", "encrypted", "stored-lzma"])
def test_links_encrypted_or_odd_members_stage_nothing(driver, kind, member):
    """Every member is checked, also one IRIS leaves out."""
    tmp_path, spec, entries = driver

    def mutate(info):
        if info.filename == member:
            if kind == "link":
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            elif kind == "stored-lzma":
                info.compress_type = zipfile.ZIP_LZMA

    archive = pack(tmp_path, spec, entries, mutate=mutate, encrypt=member if kind == "encrypted" else "")
    with pytest.raises(ValueError, match="Unapproved"):
        builder.extract_cua_driver(archive, tmp_path / "stage", spec)
    assert not (tmp_path / "stage").exists()


def test_an_oversized_archive_stages_nothing(driver, monkeypatch):
    tmp_path, spec, entries = driver
    monkeypatch.setattr(builder, "CUA_DRIVER_LIMIT", 10)
    with pytest.raises(ValueError, match="size limit"):
        builder.extract_cua_driver(pack(tmp_path, spec, entries), tmp_path / "stage", spec)
    assert not (tmp_path / "stage").exists()


def test_the_build_fetches_the_driver_once_and_offline_needs_it_cached(driver, monkeypatch):
    """Only the build downloads: an offline build with an empty cache refuses before any output."""
    tmp_path, spec, entries = driver
    archive = pack(tmp_path, spec, entries)
    cache = tmp_path / "cache"
    cache.mkdir()
    with pytest.raises((ValueError, FileNotFoundError)):
        builder.cached_archive(cache, spec, offline=True)
    served = []

    class Response(io.BytesIO):
        def geturl(self):
            return spec["url"]

    def urlopen(request, *args, **kwargs):
        served.append(getattr(request, "full_url", request))
        return Response(archive.read_bytes())

    monkeypatch.setattr(builder.urllib.request, "urlopen", urlopen)
    fetched = builder.cached_archive(cache, spec, offline=False)
    assert served == [spec["url"]] and fetched.read_bytes() == archive.read_bytes()
    assert builder.cached_archive(cache, spec, offline=True) == fetched  # cached: no second download
    assert served == [spec["url"]]


def test_an_offline_runtime_build_stages_lists_and_credits_the_cached_driver(build_inputs, tmp_path, monkeypatch):
    """The whole runtime step, faked around the driver: no network, the archive from the build cache."""
    root, cache, wheel, uv, pin = build_inputs
    (root / "scripts/verify_runtime_dependencies.py").write_bytes(b"synthetic dependency checker")
    _with_hermes_python(root, cache, pin)
    native = {"component": "hermes-runtime", "package": "native-example", "version": "1", "license": "MIT",
              "files": ["licenses/native/x/NOTICE"], "source": "https://example.test/x"}
    pin["native_licenses"] = {"pending": [], "records": [native]}  # native notices have their own tests
    notice = b"MIT License\n\nCopyright (c) 2025 Cua AI, Inc.\n"
    (root / "scripts/third-party").mkdir(parents=True, exist_ok=True)
    (root / "scripts/third-party/cua-driver-LICENSE.txt").write_bytes(notice)
    spec = pin["cua_driver"] = copy.deepcopy(repository_pin()["cua_driver"])
    spec["license_sha256"] = digest(notice)
    pack(cache, spec, dict(RELEASE))
    write_notices(root, spec)

    def python_payload(archive, destination, spec):
        destination.mkdir(parents=True)
        (destination / "LICENSE.txt").write_bytes(b"CPython notice")

    def audio_payload(_archive, stage, _spec):
        (stage / "licenses/audio").mkdir(parents=True)
        (stage / "licenses/audio/components.json").write_text(json.dumps({"licenses": []}), encoding="utf8")

    monkeypatch.setattr(builder, "extract_python", python_payload)
    monkeypatch.setattr(builder, "extract_audio", audio_payload)
    monkeypatch.setattr(builder, "extract_hermes_source", Mock())
    monkeypatch.setattr(builder, "install_locked", Mock())
    monkeypatch.setattr(builder.subprocess, "run", Mock())
    monkeypatch.setattr(builder, "normalize_runtime_layout", Mock())
    monkeypatch.setattr(builder, "prepare_python_license_fallbacks", Mock(return_value={}))
    monkeypatch.setattr(builder, "inventory_python_licenses", Mock(return_value=[]))
    monkeypatch.setattr(builder, "prepare_native_license_records", Mock(return_value=[native]))
    monkeypatch.setattr(builder.urllib.request, "urlopen", Mock(side_effect=AssertionError("no download")))
    seal = Mock(return_value={"files": [], "licenses": []})
    monkeypatch.setattr(builder, "build_inventory", seal)
    monkeypatch.setattr(builder, "verify_runtime", Mock())
    output = tmp_path / "new-stage"

    builder.prepare_runtime(output, cache, wheel, uv, pin, offline=True)

    assert (output / "tools/cua-driver/cua-driver.exe").read_bytes() == b"MZ driver"
    assert not (output / "tools/cua-driver/cua_driver_sdk.dll").exists()
    assert (output / "licenses/cua-driver/LICENSE.txt").read_bytes() == notice
    assert (output / "licenses/cua-driver/fonts/Inter-4.001/Inter-OFL.txt").is_file()
    _stage, _pin, licenses, executables = seal.call_args.args
    assert [(item["package"], item["files"]) for item in licenses if item["component"] == "cua-driver"] == [
        ("cua-driver", ["licenses/cua-driver/LICENSE.txt", "licenses/cua-driver/THIRD_PARTY_NOTICES.md"]),
        ("serde", ["licenses/cua-driver/crates/serde-1.0.228/LICENSE-MIT"]),
        ("Inter (tipo de letra)", ["licenses/cua-driver/fonts/Inter-4.001/Inter-OFL.txt"])]
    assert set(SHIPPED) <= set(executables)


# ── The runtime inventory ──


def test_a_staged_runtime_must_keep_the_reviewed_driver_notice():
    pin = repository_pin()
    assert inventory._pinned_sources(pin)["licenses/cua-driver/LICENSE.txt"] == pin["cua_driver"]["license_sha256"]
    assert inventory._pinned_sources(pin)["licenses/cua-driver/notices.json"] == pin["cua_driver"]["notices_sha256"]
    pin.pop("cua_driver")
    assert not {"licenses/cua-driver/LICENSE.txt", "licenses/cua-driver/notices.json"} & set(
        inventory._pinned_sources(pin))


def test_the_inventory_names_the_driver_component_and_admits_its_folder():
    assert inventory._component("tools/cua-driver/cua-driver.exe") == "cua-driver"
    assert inventory._component("tools/cua-driver/sub/file.dll") == "cua-driver"
    assert "cua-driver" in inventory._COMPONENTS
    assert inventory.CUA_DRIVER_LICENSE_FILE == repository_pin()["cua_driver"]["license_file"]


def test_the_driver_is_in_the_credits_list_of_the_licence_window():
    from wizard.licenses import GROUPS

    assert GROUPS["cua-driver"].startswith("Control del equipo")


def test_the_runtime_layout_admits_the_driver_folder_and_nothing_beside_it(tmp_path):
    stage = tmp_path / "stage"
    (stage / "tools/cua-driver/helpers").mkdir(parents=True)
    (stage / "tools/cua-driver/cua-driver.exe").write_bytes(b"MZ")
    (stage / "tools/cua-driver/helpers/notes.txt").write_bytes(b"x")
    assert {"tools/cua-driver/cua-driver.exe", "tools/cua-driver/helpers/notes.txt"} <= inventory._names(stage)
    (stage / "tools/cua-driver-extra").mkdir()
    with pytest.raises(DistributionError, match="approved layout"):
        inventory._names(stage)


# ── Its third-party notices (Licencias › «Control del equipo (cua-driver)») ──


def repository_notices():
    driver = repository_pin()["cua_driver"]
    document = json.loads((ROOT / driver["notices"]).read_bytes())
    return driver, document, inventory.cua_driver_notices(document, driver)


def test_every_reviewed_notice_is_in_the_repository_byte_for_byte():
    """A missing, edited or unlisted text fails here, before any build."""
    driver, _document, notices = repository_notices()
    texts = ROOT / inventory.CUA_DRIVER_NOTICE_TEXTS
    for name, (sha256, size) in notices.files.items():
        assert (texts / sha256).is_file(), f"missing notice text for {name}"
        data = (texts / sha256).read_bytes()
        assert (digest(data), len(data)) == (sha256, size), name
    assert sorted(path.name for path in texts.iterdir()) == sorted({sha for sha, _ in notices.files.values()})
    # Reviewed 2026-12-15: 386 crates.io packages, the Inter font and Rust's standard library.
    assert (len(notices.records), len(notices.crates), len(notices.files)) == (388, 386, 716)
    assert notices.driver_files == ["licenses/cua-driver/THIRD_PARTY_NOTICES.md"]
    assert all(record["files"] and record["component"] == "cua-driver" for record in notices.records)


def test_every_crate_the_real_programs_name_is_credited():
    """The three shipped programs name 114 crates (the review of the real 0.52.0 archive)."""
    _driver, document, notices = repository_notices()
    seen = set(document["seen_in_binaries"])
    assert len(seen) == 114 and seen <= notices.crates
    assert {"windows 0.58.0", "ring 0.17.14", "tokio 1.52.1", "image 0.25.10", "zip 8.6.0"} <= seen
    assert document["driver"] == {**document["driver"], "version": "0.52.0", "target": "x86_64-pc-windows-msvc",
                                  "archive_sha256": repository_pin()["cua_driver"]["sha256"],
                                  "rustc": "1.97.1 (8bab26f4f68e0e26f0bb7960be334d5b520ea452)"}


# What each licence's own text says; a licence without a marker here needs one (and a review).
LICENCE_MARKS = {
    "MIT": "Permission is hereby granted", "MIT-0": "Permission is hereby granted",
    "Apache-2.0": "Apache License", "BSL-1.0": "Boost Software License", "MPL-2.0": "Mozilla Public License",
    "Unicode-3.0": "UNICODE LICENSE", "Zlib": "provided 'as-is'", "BSD-2-Clause": "Redistribution and use",
    "BSD-3-Clause": "Redistribution and use", "ISC": "Permission to use, copy, modify, and/or distribute",
    "0BSD": "Permission to use, copy, modify, and/or distribute", "Unlicense": "unlicense",
    "CDLA-Permissive-2.0": "Community Data License Agreement", "OFL-1.1": "SIL OPEN FONT LICENSE",
}


def test_each_package_carries_the_text_of_its_licence():
    _driver, document, _notices = repository_notices()
    texts = ROOT / inventory.CUA_DRIVER_NOTICE_TEXTS
    for record in document["records"]:
        body = "\n".join((texts / item["sha256"]).read_text("utf-8", "replace")
                         for item in record["files"]).casefold()
        if record["package"] == "Rust (biblioteca estándar)":
            assert "apache license" in body and "permission is hereby granted" in body
            continue
        ids = set(re.findall(r"[A-Za-z0-9.+-]+", record["license"].replace("/", " OR ")))
        ids -= {"OR", "AND", "WITH", "LLVM-exception"}
        assert ids <= LICENCE_MARKS.keys(), (record["package"], ids - LICENCE_MARKS.keys())
        present = {name for name in ids if LICENCE_MARKS[name].casefold() in body}
        assert present == ids if " AND " in record["license"] else present, record["package"]


def test_copyleft_and_borrowed_notices_name_their_source():
    """MPL-2.0 (uniffi): its text, and the exact .crate where its source code is."""
    _driver, document, _notices = repository_notices()
    texts = ROOT / inventory.CUA_DRIVER_NOTICE_TEXTS
    mpl = [record for record in document["records"] if "MPL" in record["license"]]
    assert sorted(record["package"] for record in mpl) == sorted(
        ["uniffi", "uniffi_bindgen", "uniffi_core", "uniffi_internal_macros", "uniffi_macros", "uniffi_meta",
         "uniffi_pipeline", "uniffi_udl"])
    for record in mpl:
        assert record["source"].startswith("https://static.crates.io/crates/") and record["checksum"]
        assert (texts / record["files"][0]["sha256"]).read_bytes().startswith(b"Mozilla Public License Version 2.0")
    borrowed = [item["from"] for record in document["records"] for item in record["files"]
                if item["from"] != "crate"]
    assert all(origin.startswith(("https://github.com/", "rust-docs 1.97.1")) for origin in borrowed)


def test_a_missing_or_edited_notice_stages_nothing(driver):
    tmp_path, spec, entries = driver
    archive = pack(tmp_path, spec, entries)
    texts = tmp_path / "source/scripts/cua_driver_notices/texts"
    serde = digest(b"MIT License\r\n\r\nCopyright (c) serde\r\n")
    for change in ("missing", "edited", "manifest", "another release"):
        if change == "missing":
            (texts / serde).unlink()
        elif change == "edited":
            (texts / serde).write_bytes(b"MIT License\n\nedited\n")
        elif change == "manifest":
            (tmp_path / "source/scripts/cua_driver_notices/notices.json").write_bytes(b"{}")
        else:
            write_notices(tmp_path / "source", spec, edit=lambda document: document["driver"].update(version="0.51.0"))
        with pytest.raises((ValueError, OSError)):
            builder.extract_cua_driver(archive, tmp_path / "stage", spec)
        assert not (tmp_path / "stage").exists()
        write_notices(tmp_path / "source", spec)


def test_a_crate_a_program_names_without_a_notice_stages_nothing(driver):
    tmp_path, spec, entries = driver
    entries["cua-driver-uia.exe"] = (b"MZ ... C:\\Users\\runner\\.cargo\\registry\\src\\"
                                     b"index.crates.io-1949cf8c6b5b557f\\left-pad-1.0.0\\src\\lib.rs")
    with pytest.raises(ValueError, match="without a reviewed notice: left-pad 1.0.0"):
        builder.extract_cua_driver(pack(tmp_path, spec, entries), tmp_path / "stage", spec)
    assert not (tmp_path / "stage").exists()


def test_a_credited_crate_in_a_program_stages(driver):
    tmp_path, spec, entries = driver
    entries["cua-driver.exe"] = b"MZ ... /index.crates.io-1949cf8c6b5b557f/serde-1.0.228/src/de.rs"
    builder.extract_cua_driver(pack(tmp_path, spec, entries), tmp_path / "stage", spec)
    assert (tmp_path / "stage/licenses/cua-driver/crates/serde-1.0.228/LICENSE-MIT").is_file()


def test_crate_sources_are_read_from_the_paths_a_program_carries():
    program = (b"\\index.crates.io-1949cf8c6b5b557f\\windows-sys-0.61.2\\src\\lib.rs\0"
               b"/index.crates.io-1949cf8c6b5b557f/zstd-sys-2.0.16+zstd.1.5.7/src/lib.rs\0"
               b"index.crates.io-1949cf8c6b5b557f\\\\serde_json-1.0.145\\\\src\\\\de.rs\0"
               b"index.crates.io-1949cf8c6b5b557f/rc-crate-1.0.0-rc.1/x\0"
               b"index.crates.io-nothex/not-a-source-1.0.0/\0github.com-1ecc6299db9ec823/git-dep-1.0.0/")
    assert builder.crates_named_in(program) == {"windows-sys 0.61.2", "zstd-sys 2.0.16+zstd.1.5.7",
                                                "serde_json 1.0.145", "rc-crate 1.0.0-rc.1"}


@pytest.mark.parametrize("change", [
    "escape", "twice", "own licence", "own manifest", "no files", "unseen crate", "other release",
    "crate source", "too big", "extra key", "private name", "no packages",
])
def test_any_other_notices_manifest_is_refused(driver, change):
    tmp_path, spec, _entries = driver
    document = json.loads((tmp_path / "source/scripts/cua_driver_notices/notices.json").read_bytes())
    serde, item = document["records"][0], document["records"][0]["files"][0]
    if change == "escape":
        item["path"] = "../escape/LICENSE"
    elif change == "twice":
        document["records"][1]["files"].append(dict(item))
    elif change == "own licence":
        item["path"] = "license.TXT"
    elif change == "own manifest":
        item["path"] = "notices.json"
    elif change == "no files":
        serde["files"] = []
    elif change == "unseen crate":
        document["seen_in_binaries"].append("left-pad 1.0.0")
    elif change == "other release":
        document["driver"]["archive_sha256"] = "0" * 64
    elif change == "crate source":
        serde["source"] = "https://example.test/serde-1.0.228.crate"
    elif change == "too big":
        item["size"] = 3 * 1024 * 1024
    elif change == "extra key":
        serde["autostart"] = True
    elif change == "private name":
        item["path"] = "crates/serde-1.0.228/.env"
    else:
        document["records"] = []
    with pytest.raises(DistributionError):
        inventory.cua_driver_notices(document, spec)


@pytest.mark.parametrize("change", ["edited", "missing", "manifest"])
def test_the_inventory_refuses_a_staged_notice_that_differs(driver, change):
    tmp_path, spec, entries = driver
    stage = tmp_path / "stage"
    builder.extract_cua_driver(pack(tmp_path, spec, entries), stage, spec)
    notice = stage / "licenses/cua-driver/crates/serde-1.0.228/LICENSE-MIT"
    if change == "edited":
        notice.write_bytes(b"edited")
    elif change == "missing":
        notice.unlink()
    else:
        (stage / "licenses/cua-driver/notices.json").write_bytes(b'{"schema_version": 1}')
    with pytest.raises((DistributionError, OSError)):
        inventory.verify_cua_driver_notices(stage, spec)


def test_the_licence_window_lists_every_driver_notice(tmp_path):
    """What the build records loads in Licencias, under «Control del equipo (cua-driver)», as text."""
    from wizard import licenses as window

    driver, _document, notices = repository_notices()
    files = [{"path": name, "size": size, "sha256": sha} for name, (sha, size) in notices.files.items()]
    own = {"component": "cua-driver", "package": "cua-driver", "version": "0.52.0", "license": "MIT",
           "files": notices.driver_files, "source": driver["url"]}
    document = tmp_path / "runtime-inventory.json"
    document.write_text(json.dumps({"licenses": [own, *notices.records], "files": files}), "utf-8")
    loaded = window._load("runtime", tmp_path, document, hashed=True)
    shown = [window._public(record) for record in loaded.records]
    assert len(shown) == 389
    assert {item["group_label"] for item in shown} == {"Control del equipo (cua-driver)"}
    assert all(entry["viewable"] for item in shown for entry in item["files"])
    name = "licenses/cua-driver/crates/uniffi_core-0.31.0/LICENSE"
    (tmp_path / name).parent.mkdir(parents=True)
    (tmp_path / name).write_bytes((ROOT / inventory.CUA_DRIVER_NOTICE_TEXTS / notices.files[name][0]).read_bytes())
    assert window._open_verified(tmp_path, name, loaded.files[name]).startswith(b"Mozilla Public License")
