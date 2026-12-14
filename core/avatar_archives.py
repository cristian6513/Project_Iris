"""Avatars downloaded as RAR or 7z, converted in Core into the ZIP the browser reads.

The browser opens PMX avatars from a ZIP with fflate (stored and deflate entries
only), so it cannot read RAR or 7z. Core converts them with the official 7-Zip
console that IRIS bundles (``tools/7zip``, pinned in
``scripts/archive_tool_sources.json``). Nothing is downloaded at runtime and a
packaged IRIS never runs any other 7-Zip.

Order, never trusting the archive's own headers:

1. list it (``7z l -slt``) and check names, links, encryption, volumes, entry
   count and declared sizes, in the spirit of ``_validate_pmx_archive``;
2. choose the model: the only PMX or VRM, or the person's pick among several;
3. extract only that model, then the textures its PMX materials use (as
   ``pmx_avatar.js`` ``usedTextures`` reads them), into a private temporary
   folder: no shell, no console window, a dummy password so an encrypted
   archive fails instead of prompting, a timeout and a watchdog on the bytes
   written;
4. compare what is really on disk with what was asked (paths, types, sizes);
5. repack a deflate ZIP with UTF-8 names and run it through
   ``_validate_pmx_archive``, the check every stored PMX avatar passes.

The temporary folder is always deleted. A single VRM is handed back as is and
goes through the normal VRM upload.
"""

from __future__ import annotations

import io
import logging
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from core.asset_uploads import (
    AVATAR_MAX_BYTES,
    MAX_DECODED_BYTES,
    PMX_ARCHIVE_MAX_BYTES,
    AssetUploadError,
    _validate_pmx_archive,
)

logger = logging.getLogger(__name__)

MiB = 1024 * 1024
# What the browser accepts as a downloaded ZIP (pmx_archive.js PMX_PACKAGE_LIMIT).
ARCHIVE_MAX_BYTES = 128 * MiB
# Entries listed in the downloaded archive; only the model and its textures are extracted.
ARCHIVE_MAX_ENTRIES = 1024
# The stored ZIP's limits (_validate_pmx_archive): 256 entries, 32 MiB per file.
STORED_MAX_ENTRIES = 256
ENTRY_MAX_BYTES = 32 * MiB
LIST_TIMEOUT_SECONDS = 30
EXTRACT_TIMEOUT_SECONDS = 120
LIST_OUTPUT_MAX_BYTES = 4 * MiB
# RAR 5/7 can ask for dictionaries of many GB; avatars use 32 MB or less.
RAR_MEMORY_LIMIT = "1g"
# Any value: with it 7-Zip reports an encrypted archive instead of asking for a password.
DUMMY_PASSWORD = "IRIS-sin-contrasena"
SEVEN_ZIP_ENV = "IRIS_7ZIP"
# The image types pmx_avatar.js serves to MMDLoader (MIME), never anything else.
TEXTURE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "bmp", "tga", "sph", "spa"})
_STORED_EXTENSIONS = frozenset({"png", "jpg", "jpeg"})
_NOT_AVATARS = {
    "fbx": "FBX", "obj": "OBJ", "blend": "Blender", "uemodel": "Unreal", "uasset": "Unreal",
    "dae": "Collada", "3ds": "3DS", "max": "3ds Max", "ma": "Maya", "mb": "Maya",
}
_NESTED = frozenset({"zip", "rar", "7z"})
_SIGNATURES = (
    (b"Rar!\x1a\x07\x01\x00", "rar5"),
    (b"Rar!\x1a\x07\x00", "rar"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
)
_SPLIT_NAME = re.compile(r"(\.part\d+\.rar|\.r\d{2}|\.(7z|zip|rar)\.\d{3}|\.z\d{2})$", re.IGNORECASE)
_RESERVED = re.compile(r"(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(\..*)?", re.IGNORECASE)
_POSIX_MODE = re.compile(r"[-dlcbps][-rwxsStT]{9}")

MESSAGES = {
    "no_tool": (
        "Esta copia de IRIS no trae el lector de archivos RAR y 7z. Repara IRIS con su "
        "instalador o descomprime el avatar y elige el ZIP."
    ),
    "not_archive": "Este archivo no es un RAR ni un 7z válido. Vuelve a descargarlo y prueba otra vez.",
    "zip": "Este archivo ya es un ZIP: elígelo directamente.",
    "too_big": "El archivo pesa más de 128 MiB, lo máximo que IRIS puede preparar.",
    "split": (
        "Este avatar viene dividido en varias partes (.part1.rar, .part2.rar… o .7z.001, "
        ".7z.002…). IRIS necesita un solo archivo: descomprime las partes juntas con 7-Zip o "
        "WinRAR, comprime la carpeta que sale como ZIP y elige ese ZIP."
    ),
    "encrypted": (
        "Este archivo está protegido con contraseña. Descomprímelo con 7-Zip o WinRAR usando "
        "la contraseña que te dio quien lo publicó, comprime la carpeta como ZIP y elige ese ZIP."
    ),
    "incomplete": (
        "El archivo está incompleto o dañado. Si es una de varias partes, únelas primero; si "
        "no, vuelve a descargarlo y prueba otra vez."
    ),
    "damaged": "El archivo está dañado. Vuelve a descargarlo y prueba otra vez.",
    "memory": (
        "Este archivo pide demasiada memoria para descomprimirse. Descomprímelo con 7-Zip o "
        "WinRAR, comprime la carpeta como ZIP y elige ese ZIP."
    ),
    "timeout": (
        "Descomprimir el avatar tardó demasiado. Descomprímelo con 7-Zip o WinRAR, comprime la "
        "carpeta como ZIP y elige ese ZIP."
    ),
    "unreadable": "IRIS no pudo abrir este archivo. Vuelve a descargarlo y prueba otra vez.",
    "path": "El archivo comprimido contiene una ruta inválida.",
    "duplicate": "El archivo comprimido contiene rutas duplicadas.",
    "link": "El archivo comprimido contiene un enlace, que IRIS no abre por seguridad.",
    "entries": "El archivo comprimido tiene demasiados archivos dentro (más de 1024).",
    "textures": "El modelo usa demasiadas texturas (más de 255).",
    "entry_size": "Un archivo del avatar supera los 32 MiB permitidos.",
    "content_size": "El modelo con sus texturas supera los 128 MiB permitidos.",
    "stored_size": "Una vez preparado, el avatar ocupa más de 64 MiB, lo máximo que IRIS guarda.",
    "vrm_size": "El modelo VRM supera los 100 MiB permitidos.",
    "nothing": "Este archivo no trae ningún modelo PMX (MMD) ni VRM.",
    "choice": "Elige uno de los modelos de la lista.",
    "busy": "Ya estoy preparando otro avatar. Espera a que termine y vuelve a intentarlo.",
    "changed": "El contenido extraído no coincide con el archivo comprimido.",
}

_busy = threading.Lock()


def _fail(key: str, status: int = 400) -> AssetUploadError:
    return AssetUploadError(MESSAGES[key], status)


def archive_kind(content: bytes) -> str | None:
    """RAR 4, RAR 5 (also RAR 7) or 7z, by signature, never by file name."""
    for magic, kind in _SIGNATURES:
        if content.startswith(magic):
            return kind
    return None


def is_split_name(filename: str) -> bool:
    """One volume of a multi-part archive: .part1.rar, .r00, .7z.001, .zip.001, .z01."""
    return bool(_SPLIT_NAME.search(filename or ""))


# ── The decoder ───────────────────────────────────────────────────────────


def _ordinary(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (
        not valid
        or getattr(info, "st_file_attributes", 0) & 0x400
        or (not directory and (info.st_nlink != 1 or info.st_size == 0))
        or path.resolve(strict=True) != path
    ):
        raise ValueError("Not an ordinary package resource")


def packaged_archive_tool(base: Path) -> Path:
    """Only the attested layout of a packaged IRIS: tools/7zip with 7z.exe and 7z.dll."""
    try:
        if not base.is_absolute():
            raise ValueError("Invalid installation base")
        _ordinary(base, directory=True)
        folder = base
        for part in ("tools", "7zip"):
            folder /= part
            _ordinary(folder, directory=True)
        names = {item.name for item in folder.iterdir()}
        if names != {"7z.exe", "7z.dll"}:
            raise ValueError("Unexpected archive tool files")
        for name in names:
            _ordinary(folder / name, directory=False)
        return folder / "7z.exe"
    except (OSError, ValueError, RuntimeError) as exc:
        raise _fail("no_tool", 503) from exc


def archive_tool(runtime=None) -> Path:
    """Packaged: the bundled 7-Zip only. Source checkout: IRIS_7ZIP or an installed 7-Zip."""
    if runtime is None:
        from core.runtime_descriptor import get_runtime

        runtime = get_runtime()
    if runtime.packaged:
        return packaged_archive_tool(runtime.base)
    candidates = []
    configured = os.environ.get(SEVEN_ZIP_ENV, "").strip()
    if configured:
        candidates.append(Path(configured))
    for variable in ("ProgramW6432", "ProgramFiles"):
        if os.environ.get(variable):
            candidates.append(Path(os.environ[variable]) / "7-Zip" / "7z.exe")
    for candidate in candidates:
        if candidate.is_file() and (os.name != "nt" or candidate.with_name("7z.dll").is_file()):
            return candidate
    raise _fail("no_tool", 503)


# ── Running it ────────────────────────────────────────────────────────────


def _tool_env(work: Path) -> dict[str, str]:
    # No PATH, codec or profile variables: 7-Zip loads 7z.dll from its own folder.
    env = {"TEMP": str(work), "TMP": str(work)}
    for key in ("SystemRoot", "WINDIR", "SystemDrive"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    if os.name != "nt":
        env.update(PATH="/usr/bin:/bin", LANG="C.UTF-8", LC_ALL="C.UTF-8")
    return env


def _tree_bytes(root: Path) -> int:
    total, pending = 0, [root]
    while pending:
        try:
            with os.scandir(_long(pending.pop())) as items:
                for item in items:
                    if item.is_dir(follow_symlinks=False):
                        pending.append(Path(item.path))
                    else:
                        total += item.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def _run(tool: Path, args: list[str], work: Path, *, timeout: float, watch=None) -> tuple[int, str]:
    """Run 7-Zip; stdout and stderr go to files in ``work`` so neither can grow unbounded."""
    out_path, err_path = work / "tool.out", work / "tool.err"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with out_path.open("wb") as out, err_path.open("wb") as err:
        process = subprocess.Popen(
            [str(tool), *args], cwd=work, env=_tool_env(work), stdin=subprocess.DEVNULL,
            stdout=out, stderr=err, creationflags=flags, shell=False,
        )
        deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    code = process.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > deadline:
                        raise _fail("timeout", 504) from None
                    if out_path.stat().st_size + err_path.stat().st_size > LIST_OUTPUT_MAX_BYTES:
                        raise _fail("entries", 413) from None
                    if watch is not None:
                        watch()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    size = out_path.stat().st_size + err_path.stat().st_size
    if size > LIST_OUTPUT_MAX_BYTES:
        raise _fail("entries", 413)
    text = (out_path.read_bytes() + b"\n" + err_path.read_bytes()).decode("utf-8", "replace")
    return code, text


def _tool_error(code: int, output: str) -> AssetUploadError:
    lowered = output.casefold()
    # Never the bare word: RAR listings and extractions print "Encrypted = -".
    if "wrong password" in lowered or "encrypted archive" in lowered or "encrypted = +" in lowered:
        return _fail("encrypted")
    if "missing volume" in lowered or "first volume" in lowered:
        return _fail("split")
    if "memory usage limit" in lowered or "allocate required memory" in lowered or code == 8:
        return _fail("memory", 413)
    if "unexpected end" in lowered:
        return _fail("incomplete")
    if "data error" in lowered or "crc failed" in lowered or "headers error" in lowered:
        return _fail("damaged")
    return _fail("unreadable")


def _type_switch(kind: str) -> str:
    return {"rar": "-trar", "rar5": "-trar5", "7z": "-t7z"}[kind]


# ── The listing ───────────────────────────────────────────────────────────


@dataclass
class Entry:
    raw: str          # the path exactly as 7-Zip lists it, used to ask for this entry
    name: str         # with forward slashes
    directory: bool
    size: int | None
    fields: dict = field(repr=False, default_factory=dict)

    @property
    def extension(self) -> str:
        return PurePosixPath(self.name).suffix.lower().lstrip(".")

    @property
    def key(self) -> str:
        return self.name.casefold()


def _blocks(text: str) -> tuple[dict, list[dict]]:
    """The archive block between '--' and '----------', then one block per entry."""
    lines = text.splitlines()
    try:
        start = lines.index("--")
    except ValueError:
        return {}, []
    archive, entries, current, in_entries = {}, [], {}, False
    for line in lines[start + 1:]:
        if line == "----------":
            in_entries, current = True, {}
            continue
        if not line.strip():
            if in_entries and current:
                entries.append(current)
                current = {}
            continue
        key, separator, value = line.partition(" = ")
        if not separator:
            continue
        target = current if in_entries else archive
        if key in target and in_entries:
            # A second "Path" without a blank line: never merge two entries silently.
            entries.append(current)
            current = {}
            target = current
        target[key] = value
    if in_entries and current:
        entries.append(current)
    return archive, entries


def _attributes(value: str) -> tuple[str, list[str]]:
    """7-Zip's Windows attribute letters and any Unix mode it prints after them."""
    tokens = value.split()
    posix = [token for token in tokens if _POSIX_MODE.fullmatch(token)]
    windows = next((token for token in tokens if not _POSIX_MODE.fullmatch(token)), "")
    return windows, posix


def _attributes_link(value: str) -> bool:
    windows, posix = _attributes(value)
    if any(token[0] not in "-d" for token in posix):
        return True
    # 7-Zip's letters: L reparse point, d device, 8 volume label.
    return any(flag in windows for flag in "Ld8")


def _attributes_directory(value: str) -> bool:
    windows, posix = _attributes(value)
    return "D" in windows or any(token[0] == "d" for token in posix)


def _clean_name(raw: str) -> str:
    name = raw.replace("\\", "/")
    parts = name.split("/")
    if (
        not name
        or len(name) > 1024
        or name.startswith("/")
        or any(part in {"", ".", ".."} for part in parts)
        or any(ord(char) < 32 or ord(char) == 127 or char == ":" for char in name)
    ):
        raise _fail("path")
    return name


def _portable(entry: Entry) -> None:
    """Names that Windows writes unchanged; 7-Zip would otherwise rename them."""
    if len(entry.name) > 240:
        raise _fail("path")
    for part in entry.name.split("/"):
        if (
            part.rstrip(" .") != part
            or any(char in '<>"|?*' for char in part)
            or _RESERVED.fullmatch(part)
        ):
            raise _fail("path")


def _entries(archive: dict, blocks: list[dict]) -> list[Entry]:
    if archive.get("Encrypted") == "+":
        raise _fail("encrypted")
    volumes = archive.get("Volumes", "1")
    if archive.get("Multivolume") == "+" or (volumes.isdigit() and int(volumes) > 1):
        raise _fail("split")
    if len(blocks) > ARCHIVE_MAX_ENTRIES:
        raise _fail("entries", 413)
    entries, names, folders = [], set(), set()
    for block in blocks:
        raw = block.get("Path", "")
        if block.get("Split Before") == "+" or block.get("Split After") == "+":
            raise _fail("split")
        if block.get("Encrypted") == "+":
            raise _fail("encrypted")
        if (
            any("Link" in key and value for key, value in block.items())
            or _attributes_link(block.get("Attributes", ""))
        ):
            raise _fail("link")
        if block.get("Alternate Stream") == "+" or block.get("Anti") == "+":
            raise _fail("path")
        directory = block.get("Folder") == "+" or _attributes_directory(block.get("Attributes", ""))
        name = _clean_name(raw.rstrip("\\/") if directory else raw)
        size_text = block.get("Size", "")
        size = int(size_text) if size_text.isdigit() else None
        entry = Entry(raw, name, directory, size, block)
        if entry.key in names:
            raise _fail("duplicate")
        names.add(entry.key)
        parents = entry.key.split("/")[:-1]
        folders.update("/".join(parents[: index + 1]) for index in range(len(parents)))
        if directory:
            folders.add(entry.key)
        entries.append(entry)
    if any(not entry.directory and entry.key in folders for entry in entries):
        raise _fail("duplicate")
    return entries


def list_archive(tool: Path, kind: str, archive: Path, work: Path) -> list[Entry]:
    code, output = _run(
        tool, ["l", "-slt", "-sccUTF-8", "-bd", _type_switch(kind), f"-p{DUMMY_PASSWORD}", "--",
               archive.name],
        work, timeout=LIST_TIMEOUT_SECONDS,
    )
    header, blocks = _blocks(output)
    if code != 0 or not header:
        raise _tool_error(code, output)
    return _entries(header, blocks)


# ── Extraction ────────────────────────────────────────────────────────────


def _long(path: Path) -> str:
    """Windows' extended-length form, so deep archive folders never hit MAX_PATH."""
    text = str(path)
    return "\\\\?\\" + text if os.name == "nt" and not text.startswith("\\\\?\\") else text


def _read(path: Path) -> bytes:
    with open(_long(path), "rb") as handle:
        return handle.read()


def _on_disk(root: Path) -> dict[str, tuple[Path, int]]:
    """Every regular file under ``root``; a link, alias or special file fails."""
    found, pending = {}, [(root, "")]
    while pending:
        folder, prefix = pending.pop()
        with os.scandir(_long(folder)) as items:
            for item in items:
                # os.lstat, not DirEntry.stat: on Windows the latter leaves st_nlink at 0.
                info = os.lstat(item.path)
                if getattr(info, "st_file_attributes", 0) & 0x400 or stat.S_ISLNK(info.st_mode):
                    raise _fail("link")
                relative = prefix + item.name
                if stat.S_ISDIR(info.st_mode):
                    pending.append((folder / item.name, relative + "/"))
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    found[relative.casefold()] = (folder / item.name, info.st_size)
                else:
                    raise _fail("link")
    return found


def extract(tool: Path, kind: str, archive: Path, work: Path, entries: list[Entry], budget: int) -> dict[str, Path]:
    """Exactly ``entries`` into a new folder, checked on disk; keys are Entry.key."""
    for entry in entries:
        _portable(entry)
        if entry.size is None:
            raise _fail("unreadable")
    out = work / f"out{len(list(work.glob('out*')))}"
    out.mkdir()
    names = work / "names.txt"
    names.write_text("".join(entry.raw + "\n" for entry in entries), encoding="utf-8")
    limit = sum(entry.size for entry in entries)

    def watch():
        if _tree_bytes(out) > min(budget, limit) + MiB:
            raise _fail("content_size", 413)

    args = ["x", "-sccUTF-8", "-scsUTF-8", "-bd", "-spd", "-y", "-aos", _type_switch(kind),
            f"-p{DUMMY_PASSWORD}", f"-smemx{RAR_MEMORY_LIMIT}", f"-o{out}", f"-ir-@{names.name}",
            "--", archive.name]
    code, output = _run(tool, args, work, timeout=EXTRACT_TIMEOUT_SECONDS, watch=watch)
    if code != 0:
        raise _tool_error(code, output)
    found = _on_disk(out)
    wanted = {entry.key: entry for entry in entries}
    if found.keys() != wanted.keys():
        raise _fail("changed")
    result = {}
    for key, entry in wanted.items():
        path, size = found[key]
        if size != entry.size:
            raise _fail("changed")
        result[key] = path
    return result


# ── PMX textures ──────────────────────────────────────────────────────────


def pmx_textures(data: bytes) -> list[str]:
    """The texture paths a PMX's materials use, read as pmx_avatar.js usedTextures does."""
    position = 0

    def take(size: int) -> bytes:
        nonlocal position
        if size < 0 or position + size > len(data):
            raise ValueError("Truncated PMX")
        chunk = data[position:position + size]
        position += size
        return chunk

    def integer(fmt: str) -> int:
        return struct.unpack("<" + fmt, take(struct.calcsize(fmt)))[0]

    if take(4) != b"PMX ":
        raise ValueError("Not a PMX")
    take(4)  # version, checked by _validate_pmx_archive
    count = take(1)[0]
    if count < 8:
        raise ValueError("Short PMX globals")
    settings = take(count)
    encoding, extra_uv, vertex_size, texture_size, _material, bone_size = settings[:6]
    if encoding not in (0, 1) or extra_uv > 4 or any(
        size not in (1, 2, 4) for size in (vertex_size, texture_size, bone_size)
    ):
        raise ValueError("Unsupported PMX globals")
    index = {1: "b", 2: "h", 4: "i"}[texture_size]

    def text() -> str:
        return take(integer("i")).decode("utf-16-le" if encoding == 0 else "utf-8")

    for _ in range(4):  # model name and comment, local and universal
        text()
    vertices = integer("i")
    head = 12 + 12 + 8 + 16 * extra_uv
    weights = {0: bone_size, 1: 2 * bone_size + 4, 2: 4 * bone_size + 16,
               3: 2 * bone_size + 4 + 36, 4: 4 * bone_size + 16}
    if vertices < 0:
        raise ValueError("Invalid vertex count")
    for _ in range(vertices):
        take(head)
        kind = take(1)[0]
        if kind not in weights:
            raise ValueError("Unknown PMX weight")
        take(weights[kind] + 4)  # weights and edge scale
    take(integer("i") * vertex_size)  # faces
    textures = [text() for _ in range(integer("i"))]
    used: list[int] = []
    for _ in range(integer("i")):
        text()
        text()
        take(16 + 12 + 4 + 12 + 1 + 16 + 4)  # colours, flags, edge
        texture, sphere = integer(index), integer(index)
        sphere_mode, shared_toon = take(1)[0], take(1)[0]
        toon = take(1)[0] if shared_toon else integer(index)
        text()
        take(4)  # face count
        used.append(texture)
        if sphere_mode in (1, 2):
            used.append(sphere)
        if shared_toon == 0:
            used.append(toon)
    seen, result = set(), []
    for number in used:
        if number == -1 or number in seen:
            continue
        if not 0 <= number < len(textures):
            raise ValueError("Texture index out of range")
        seen.add(number)
        result.append(textures[number])
    return result


def texture_key(model: str, texture: str) -> str | None:
    """pmx_archive.js archiveKey(…, {texture: true}) for a path relative to the model."""
    folder = model.rsplit("/", 1)[0] + "/" if "/" in model else ""
    parts: list[str] = []
    for part in (folder + texture).replace("\\", "/").split("/"):
        if part == ".":
            continue
        if part == ".." and parts:
            parts.pop()
            continue
        if not part or part in {".", ".."} or re.search(r"[:\x00-\x1f]", part):
            return None
        parts.append(part)
    return "/".join(parts).lower() if parts else None


# ── Conversion ────────────────────────────────────────────────────────────


@dataclass
class ConvertedAvatar:
    kind: str                     # "pmx" (a ZIP), "vrm" (the model as is) or "choose"
    data: bytes = b""
    filename: str = ""
    label: str = ""
    models: list[dict] = field(default_factory=list)


def _models(entries: list[Entry]) -> list[Entry]:
    files = [entry for entry in entries if not entry.directory]
    pmx = [entry for entry in files if entry.extension == "pmx"]
    vrm = [entry for entry in files if entry.extension == "vrm"]
    return pmx + (vrm or [entry for entry in files if entry.extension == "glb"])


def _nothing(entries: list[Entry]) -> AssetUploadError:
    extensions = {entry.extension for entry in entries if not entry.directory}
    message = MESSAGES["nothing"]
    others = sorted({_NOT_AVATARS[ext] for ext in extensions if ext in _NOT_AVATARS})
    if "pmd" in extensions:
        message += (" Trae un modelo PMD, el formato antiguo de MMD: ábrelo con PMX Editor, "
                    "guárdalo como PMX y vuelve a comprimirlo.")
    elif others:
        kinds = f"un modelo {others[0]}" if len(others) == 1 else f"modelos {' y '.join(others)}"
        message += (f" Trae {kinds}, que IRIS no puede usar como avatar. "
                    "Busca la versión MMD (PMX) o VRM del personaje.")
    elif extensions & _NESTED:
        message += " Dentro hay otro archivo comprimido: descomprímelo primero y elige ese archivo."
    return AssetUploadError(message)


def _labels(models: list[Entry]) -> list[dict]:
    stems = [PurePosixPath(entry.name).stem for entry in models]
    kinds = {entry.extension == "pmx" for entry in models}
    rows = []
    for entry, stem in zip(models, stems):
        label = stem if stems.count(stem) == 1 else str(PurePosixPath(entry.name).with_suffix(""))
        if len(kinds) > 1 and entry.extension != "pmx":
            label += " (VRM)"
        rows.append({"id": entry.raw, "label": label, "kind": "pmx" if entry.extension == "pmx" else "vrm",
                     "size": entry.size or 0})
    return rows


def _output_name(source: str, models: list[Entry], chosen: Entry) -> str:
    stem = PurePosixPath(source.replace("\\", "/")).name
    stem = re.sub(r"\.(rar|7z|zip)$", "", stem, flags=re.IGNORECASE)[:52] or "avatar"
    if chosen.extension != "pmx":
        return PurePosixPath(chosen.name).name
    return f"{stem}-{models.index(chosen) + 1}.zip" if len(models) > 1 else f"{stem}.zip"


def _repack(files: list[tuple[str, Path]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, path in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            extension = PurePosixPath(name).suffix.lower().lstrip(".")
            info.compress_type = zipfile.ZIP_STORED if extension in _STORED_EXTENSIONS else zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.file_size = os.stat(_long(path)).st_size
            with open(_long(path), "rb") as source, archive.open(info, "w") as target:
                shutil.copyfileobj(source, target, MiB)
    return buffer.getvalue()


def _remove(work: Path) -> None:
    for attempt in range(5):
        try:
            shutil.rmtree(_long(work))
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.2 * (attempt + 1))
    logger.warning("No se pudo borrar la carpeta temporal del avatar: %s", work)


def _convert(tool: Path, kind: str, filename: str, work: Path, archive: Path, model: str | None) -> ConvertedAvatar:
    entries = list_archive(tool, kind, archive, work)
    models = _models(entries)
    if not models:
        raise _nothing(entries)
    if model is None and len(models) > 1:
        return ConvertedAvatar("choose", models=_labels(models))
    chosen = models[0] if model is None else next((entry for entry in models if entry.raw == model), None)
    if chosen is None:
        raise _fail("choice")
    label = PurePosixPath(chosen.name).stem
    output = _output_name(filename, models, chosen)
    if chosen.extension != "pmx":
        if chosen.size is None or chosen.size > AVATAR_MAX_BYTES:
            raise _fail("vrm_size", 413)
        path = extract(tool, kind, archive, work, [chosen], AVATAR_MAX_BYTES)[chosen.key]
        return ConvertedAvatar("vrm", _read(path), output, label)
    if chosen.size is None or chosen.size > ENTRY_MAX_BYTES:
        raise _fail("entry_size", 413)
    model_path = extract(tool, kind, archive, work, [chosen], ENTRY_MAX_BYTES)[chosen.key]
    content = _read(model_path)
    if content[:4] != b"PMX ":
        raise AssetUploadError("El archivo PMX no es válido.")
    images = {entry.name.lower(): entry for entry in entries
              if not entry.directory and entry.extension in TEXTURE_EXTENSIONS}
    try:
        keys = [texture_key(chosen.name, texture) for texture in pmx_textures(content)]
        textures = list({key: images[key] for key in keys if key in images}.values())
    except (ValueError, UnicodeError, struct.error):
        # Our reader is stricter than MMDLoader: keep every image, as a plain ZIP would.
        logger.warning("PMX sin tabla de texturas legible; se incluyen todas las imágenes.")
        textures = list(images.values())
    if len(textures) > STORED_MAX_ENTRIES - 1:
        raise _fail("textures", 413)
    if any(entry.size is None or entry.size > ENTRY_MAX_BYTES for entry in textures):
        raise _fail("entry_size", 413)
    budget = MAX_DECODED_BYTES - len(content)
    if sum(entry.size for entry in textures) > budget:
        raise _fail("content_size", 413)
    paths = extract(tool, kind, archive, work, textures, budget) if textures else {}
    files = [(chosen.name, model_path)] + [(entry.name, paths[entry.key]) for entry in textures]
    data = _repack(files)
    if len(data) > PMX_ARCHIVE_MAX_BYTES:
        raise _fail("stored_size", 413)
    _validate_pmx_archive(data)
    return ConvertedAvatar("pmx", data, output, label)


def convert_avatar_archive(content: bytes, filename: str, *, model: str | None = None,
                           tool: Path | None = None) -> ConvertedAvatar:
    """A RAR or 7z avatar as the PMX ZIP the browser reads, the VRM inside, or a choice."""
    if is_split_name(filename):
        raise _fail("split")
    if len(content) > ARCHIVE_MAX_BYTES:
        raise _fail("too_big", 413)
    kind = archive_kind(content)
    if kind is None:
        raise _fail("zip" if content[:4] in (b"PK\x03\x04", b"PK\x05\x06") else "not_archive")
    if model is not None and (not isinstance(model, str) or not model or len(model) > 1024):
        raise _fail("choice")
    tool = archive_tool() if tool is None else tool
    if not _busy.acquire(blocking=False):
        raise _fail("busy", 429)
    work = None
    try:
        work = Path(tempfile.mkdtemp(prefix="iris-av-"))
        archive = work / ("avatar.7z" if kind == "7z" else "avatar.rar")
        archive.write_bytes(content)
        return _convert(tool, kind, filename, work, archive, model)
    except OSError as exc:
        logger.warning("No se pudo preparar el avatar comprimido: %s", exc)
        raise _fail("unreadable", 500) from exc
    finally:
        if work is not None:
            _remove(work)
        _busy.release()
