"""Bundle the official 7-Zip console (7z.exe + 7z.dll) that opens RAR and 7z avatars.

Selected without modification from the pinned official x64 installer; its LGPL
source archive becomes a separate sidecar, as with the private shell. The
installer is never run: the build's 7-Zip (--seven-zip, which the native build
already requires) or else Windows' own tar.exe (libarchive with LZMA: Windows 11
and Windows Server 2025) writes each selected member to a pipe, and every member
must match its pinned SHA-256 before either ZIP is sealed.
Publish iris-archive-tool-sources.zip alongside an installer containing this tool.
To update 7-Zip, change scripts/archive_tool_sources.json (version, URLs and every
hash) and rebuild; see docs/guides/archive-tool-build.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

from scripts.build_audio_decoder import pe_imports
from scripts.build_shell_runtime import write_zip
from scripts.prepare_private_runtime import cached_archive, file_hash, new_directory, regular_file, runtime_path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "scripts/archive_tool_sources.json"
FILES = {"7z.exe", "7z.dll"}
NOTICES = {"License.txt", "readme.txt"}
SYSTEM_DLLS = {"advapi32.dll", "kernel32.dll", "oleaut32.dll", "user32.dll", "msvcrt.dll"}
MAX_MEMBER_BYTES = 16 * 1024**2


def system_tar() -> Path:
    """Windows' libarchive tar, never a tar found on PATH (Git's GNU tar reads no 7z)."""
    root = os.environ.get("SystemRoot")
    tar = Path(root or "") / "System32" / "tar.exe"
    # A system file, hard-linked from WinSxS: not a build input, so no regular_file check.
    if os.name != "nt" or not root or not tar.is_file():
        raise ValueError("The 7-Zip bundle is prepared on Windows with its own tar.exe")
    return tar


def read_member(extractor: Path, installer: Path, name: str) -> bytes:
    """One member to stdout: 7z.exe (``e -so``) or tar.exe (``-x -O``); nothing on disk."""
    if extractor.name.casefold() == "7z.exe":
        command = [str(extractor), "e", "-so", "-spd", "-bd", "--", str(installer), name]
    else:
        command = [str(extractor), "-x", "-O", "-f", str(installer), name]
    result = subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0 or not result.stdout or len(result.stdout) > MAX_MEMBER_BYTES:
        raise ValueError(f"{extractor.name} could not read {name} from the 7-Zip installer "
                         "(Windows 10's tar has no LZMA: pass --seven-zip or use Windows 11)")
    return result.stdout


def build(output: Path, cache: Path, sources_cache: Path, pin: dict, *, offline: bool,
          extractor: Path | None = None) -> dict:
    if pin.get("schema") != 1 or set(pin.get("files", {})) != FILES or set(pin.get("notices", {})) != NOTICES:
        raise ValueError("7-Zip selection must be exactly 7z.exe, 7z.dll and their notices")
    for name in [*pin["files"], *pin["notices"], pin["installer"]["filename"], pin["source"]["filename"]]:
        if "/" in runtime_path(name):
            raise ValueError("7-Zip names must be portable basenames")
    installer = cached_archive(cache, pin["installer"], offline=offline)
    source = cached_archive(sources_cache, pin["source"], offline=offline)
    extractor = system_tar() if extractor is None else extractor
    payloads = {}
    for name, digest in {**pin["files"], **pin["notices"]}.items():
        data = read_member(extractor, installer, name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"7-Zip member hash mismatch: {name}")
        payloads[name] = data
    stage = new_directory(output)
    # The exact PE dependency closure: only Windows system DLLs. 7z.exe loads 7z.dll
    # from its own folder at run time.
    verification = stage / "verification"
    verification.mkdir()
    for name in FILES:
        (verification / name).write_bytes(payloads[name])
        for dependency in pe_imports(verification / name):
            if dependency.lower() not in SYSTEM_DLLS:
                raise ValueError(f"7-Zip has an unbundled DLL dependency: {dependency}")
    record = {
        "component": "archive-tool", "package": pin["package"], "version": pin["version"],
        "license": pin["license"], "source": pin["source"]["url"],
        "files": sorted("licenses/7zip/" + name for name in [*NOTICES, "NOTICE.txt"]),
    }
    notice = (f"7-Zip {pin['version']} (7z.exe and 7z.dll), selected without modification from the "
              f"official installer {pin['installer']['filename']} ({pin['homepage']}).\n"
              "IRIS uses it only to open RAR and 7z avatars. Copyright (C) Igor Pavlov.\n"
              "License: GNU LGPL 2.1 or later; parts BSD 3-clause and BSD 2-clause; the RAR "
              "decoder carries the unRAR restriction (see License.txt).\n"
              f"Its source code, {pin['source']['filename']}, is in iris-archive-tool-sources.zip, "
              "distributed alongside the Iris installer.\n").encode()
    files = {"tools/7zip/" + name: payloads[name] for name in FILES}
    files.update({"licenses/7zip/" + name: payloads[name] for name in NOTICES})
    # NOTICE, not README: 7-Zip's own readme.txt is the same name on Windows.
    files["licenses/7zip/NOTICE.txt"] = notice
    files["licenses/7zip/components.json"] = (json.dumps({"licenses": [record]}, indent=2) + "\n").encode()
    files["licenses/7zip/sources.json"] = (json.dumps(pin, indent=2) + "\n").encode()
    write_zip(stage / "iris-archive-tool.zip", files)
    write_zip(stage / "iris-archive-tool-sources.zip", {
        "sources/" + pin["source"]["filename"]: regular_file(source, pin["source"]["sha256"]).read_bytes(),
        "README.txt": notice,
        "sources.json": (json.dumps(pin, indent=2) + "\n").encode(),
    })
    result = {name: file_hash(stage / name) for name in ("iris-archive-tool.zip", "iris-archive-tool-sources.zip")}
    (stage / "receipt.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--cache-root", type=Path, required=True)
    p.add_argument("--sources-cache", type=Path, required=True)
    p.add_argument("--offline", action="store_true")
    p.add_argument("--seven-zip", type=Path, help="The build's 7z.exe; default: Windows' tar.exe")
    args = p.parse_args()
    print(json.dumps(build(args.output, args.cache_root, args.sources_cache,
                           json.loads(MANIFEST.read_text("utf8")), offline=args.offline,
                           extractor=args.seven_zip)))


if __name__ == "__main__":
    main()
