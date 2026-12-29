"""The code of one reviewed engine plugin, without Git: GitHub's archive of the catalog's exact commit.

The engine's own installer clones the plugin's repository with Git (a shallow, sparse checkout). A
normal Windows PC has no Git for Windows, so Iris Store (``core.engine_plugins``) does this instead,
only after «Instalar» in the Windows box:

1. Download ``https://codeload.github.com/<owner>/<repo>/tar.gz/<sha>``: the archive GitHub builds
   with ``git archive`` at the catalog's 40-character pin. It is the same kind of archive the build
   already uses for the engine itself (``scripts/hermes_source.py``). HTTPS only, that one host, no
   redirects, a size limit and a time limit.
2. Check that it is that commit: its single top folder is ``<repo>-<sha>`` and the commit id that
   ``git archive`` writes in the archive's pax header (``comment``) is the pin. When a content hash
   is known for the archive it is checked too. No catalog entry carries one today, so the trust anchor
   is the pinned commit, fetched from GitHub over TLS (the same anchor the engine's Git clone has).
3. Extract only the plugin's folder (the catalog's ``subdir``) into a new, empty folder: regular files
   and folders only (no links of any kind, no devices), no absolute paths and no ``..`` anywhere in the
   archive, names Windows can hold, and limits on files and bytes.
4. Keep each checked archive for the rest of Core's session: many official plugins share one
   repository (``NousResearch/hermes-official-plugins``), so a second plugin of the same repository
   and pin does not download it again.

The engine's installer then receives that folder (``core.engine_plugins_worker`` with ``--source``)
and records the plugin exactly as it records a Git install of the same pin.
"""

from __future__ import annotations

import atexit
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CODELOAD = "https://codeload.github.com"
SOURCE_FILE = "source.json"  # next to the extracted tree, never inside it
TREE_DIR = "tree"
CACHE_PREFIX = "iris-plugin-archives-"
STAGING_PREFIX = "iris-plugin-"

_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_REPO = re.compile(r"[A-Za-z0-9._-]{1,100}")
_SHA = re.compile(r"[0-9a-f]{40}")
_HASH = re.compile(r"[0-9a-f]{64}")
_BAD_CHARS = re.compile(r'[<>:"|?*\\\x00-\x1f]')
_RESERVED = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in "123456789¹²³"),
                       *(f"lpt{i}" for i in "123456789¹²³")})


@dataclass(frozen=True)
class Limits:
    archive_bytes: int = 128 * 1024 * 1024      # the download (the whole repository at the pin)
    archive_members: int = 100_000
    archive_unpacked: int = 1024 * 1024 * 1024   # sizes the archive declares, all members (gzip bombs)
    plugin_files: int = 5_000                   # what is extracted: the plugin's folder only
    plugin_bytes: int = 64 * 1024 * 1024
    file_bytes: int = 32 * 1024 * 1024
    connect_s: float = 15.0
    read_s: float = 60.0
    total_s: float = 600.0


LIMITS = Limits()


class SourceError(Exception):
    """``code`` is a key of ``core.engine_plugins.ERRORS``.

    ``fallback`` is True when the engine's own Git path could still do it right where Git exists: it
    checks the commit itself, fetches only the plugin's folder and peels an annotated-tag pin. A refusal
    about the archive's content (links, ``..``, limits of the plugin's folder) never falls back.
    """

    def __init__(self, code: str, *, fallback: bool = False):
        super().__init__(code)
        self.code = code
        self.fallback = fallback


# ── The archive's address ──


def github_repo(repo: str) -> tuple[str, str] | None:
    """``(owner, name)`` of an ``https://github.com/<owner>/<name>`` URL, else None."""
    text = (repo or "").strip()
    if not text.startswith("https://github.com/") or any(ch in text for ch in "?#@\\ "):
        return None
    parts = text[len("https://github.com/"):].strip("/").split("/")
    if len(parts) != 2:
        return None
    owner, name = parts[0], parts[1].removesuffix(".git")
    if not (_OWNER.fullmatch(owner) and _REPO.fullmatch(name)) or name in {".", ".."}:
        return None
    return owner, name


def codeload_url(repo: str, sha: str) -> str | None:
    """The archive of *repo* at commit *sha*, or None when Iris cannot download it without Git."""
    found = github_repo(repo)
    sha = (sha or "").lower()
    if found is None or not _SHA.fullmatch(sha):
        return None
    return f"{CODELOAD}/{found[0]}/{found[1]}/tar.gz/{sha}"


def repo_key(repo: str) -> str:
    """How two spellings of one GitHub repository compare (GitHub ignores case and ``.git``)."""
    found = github_repo(repo)
    if found is not None:
        return f"github.com/{found[0]}/{found[1]}".lower()
    return (repo or "").strip().rstrip("/").removesuffix(".git").lower()


def subdir_parts(subdir: str) -> tuple[str, ...]:
    """The catalog's ``subdir`` as safe path parts (``""`` is the repository's root)."""
    text = (subdir or "").strip().strip("/")
    if not text:
        return ()
    parts = tuple(text.split("/"))
    if any(not _windows_name_ok(part) for part in parts):
        raise SourceError("invalid_source")
    return parts


# ── Download ──


def download(url: str, target: Path, *, limits: Limits = LIMITS, expected_sha256: str | None = None,
             progress: Callable[[int, int], None] | None = None, client: Any = None,
             clock: Callable[[], float] = time.monotonic) -> tuple[str, int]:
    """Stream *url* (``https://codeload.github.com/…`` only) to *target*; ``(sha256, bytes)``."""
    import httpx

    if not url.startswith(CODELOAD + "/"):
        raise SourceError("source_unsupported", fallback=True)
    partial = target.with_name(target.name + ".part")
    partial.unlink(missing_ok=True)
    owned = client is None
    if owned:
        client = httpx.Client(timeout=httpx.Timeout(limits.read_s, connect=limits.connect_s),
                              follow_redirects=False)
    deadline = clock() + limits.total_s
    digest, written = hashlib.sha256(), 0
    try:
        # The bytes exactly as GitHub sends them (no transfer decoding): they are the .tar.gz.
        headers = {"Accept": "application/x-gzip", "Accept-Encoding": "identity"}
        with client.stream("GET", url, headers=headers) as response:
            if response.status_code != 200:
                raise SourceError("download_failed", fallback=True)
            declared = response.headers.get("content-length", "")
            total = int(declared) if declared.isdigit() else 0
            if total > limits.archive_bytes:
                raise SourceError("too_big", fallback=True)
            with partial.open("xb") as output:
                for chunk in response.iter_raw(256 * 1024):
                    written += len(chunk)
                    if written > limits.archive_bytes:
                        raise SourceError("too_big", fallback=True)
                    if clock() > deadline:
                        raise SourceError("download_failed", fallback=True)
                    digest.update(chunk)
                    output.write(chunk)
                    if progress is not None:
                        progress(written, total)
        if total and written != total:
            raise SourceError("download_failed", fallback=True)
        hexdigest = digest.hexdigest()
        if expected_sha256 and hexdigest != expected_sha256.lower():
            raise SourceError("archive_invalid")
        os.replace(partial, target)
        return hexdigest, written
    except httpx.HTTPError as exc:
        raise SourceError("download_failed", fallback=True) from exc
    except OSError as exc:
        raise SourceError("filesystem_error") from exc
    finally:
        partial.unlink(missing_ok=True)
        if owned:
            client.close()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# ── Check and extract ──


def _windows_name_ok(part: str) -> bool:
    if not part or part in {".", ".."} or len(part) > 255 or part.endswith((".", " ")):
        return False
    if _BAD_CHARS.search(part):
        return False
    return part.split(".", 1)[0].rstrip(" ").casefold() not in _RESERVED


def _archive_parts(name: str) -> list[str]:
    """Every member's name, inside the plugin's folder or not: never absolute, never ``..``."""
    if not name or name.startswith("/") or "\x00" in name or re.match(r"[A-Za-z]:", name):
        raise SourceError("unsafe_archive")
    parts = name.rstrip("/").split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise SourceError("unsafe_archive")
    return parts


def extract_plugin(archive: Path, *, repo_name: str, sha: str, subdir: str, destination: Path,
                   limits: Limits = LIMITS) -> dict[str, int]:
    """Check *archive* is ``<repo_name>-<sha>`` and extract only *subdir* into *destination* (new).

    One pass over the archive. Members outside the plugin's folder are only checked (top folder,
    path), never written. On any refusal *destination* is removed again.
    """
    sha = sha.lower()
    expected_top = f"{repo_name}-{sha}".casefold()
    inner_root = subdir_parts(subdir)
    destination = Path(destination)
    destination.mkdir()  # must be new and empty: a leftover folder is never merged into
    files = total = members = declared = 0
    seen: dict[str, bool] = {}
    top: str | None = None
    found = not inner_root
    try:
        try:
            with tarfile.open(archive, "r:gz") as tar:
                if str(tar.pax_headers.get("comment", "")).strip().lower() != sha:
                    raise SourceError("not_pinned_commit", fallback=True)
                for member in tar:
                    members += 1
                    declared += max(int(member.size), 0)
                    if members > limits.archive_members or declared > limits.archive_unpacked:
                        raise SourceError("too_big", fallback=True)
                    parts = _archive_parts(member.name)
                    if top is None:
                        if parts[0].casefold() != expected_top:
                            raise SourceError("archive_invalid")
                        top = parts[0]
                    elif parts[0] != top:
                        raise SourceError("archive_invalid")
                    rel = parts[1:]
                    if not rel:
                        if not member.isdir():
                            raise SourceError("archive_invalid")
                        continue
                    if tuple(rel[:len(inner_root)]) != inner_root:
                        continue  # elsewhere in the repository: never extracted
                    inner = rel[len(inner_root):]
                    if member.issym() or member.islnk() or not (member.isreg() or member.isdir()):
                        raise SourceError("unsafe_archive")  # links (also the folder itself), devices, FIFOs
                    found = True
                    if not inner:
                        continue
                    if any(not _windows_name_ok(part) for part in inner):
                        raise SourceError("unsafe_archive")
                    key = "/".join(inner).casefold()
                    if key in seen and not (seen[key] and member.isdir()):
                        raise SourceError("unsafe_archive")  # the same path twice (or twice by letter case)
                    seen[key] = member.isdir()
                    target = destination.joinpath(*inner)
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    files += 1
                    total += member.size
                    if files > limits.plugin_files or total > limits.plugin_bytes or member.size > limits.file_bytes:
                        raise SourceError("plugin_too_big")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source = tar.extractfile(member)
                    if source is None:
                        raise SourceError("unsafe_archive")
                    written = 0
                    with source, target.open("xb") as output:
                        for block in iter(lambda: source.read(1024 * 1024), b""):
                            written += len(block)
                            if written > member.size:
                                raise SourceError("archive_invalid")
                            output.write(block)
                    if written != member.size:
                        raise SourceError("archive_invalid")
        except (tarfile.TarError, EOFError, zlib.error, ValueError, gzip.BadGzipFile) as exc:
            raise SourceError("archive_invalid") from exc
        except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
            raise SourceError("unsafe_archive") from exc  # one path as a file and as a folder
        except OSError as exc:
            raise SourceError("filesystem_error") from exc
        if top is None:
            raise SourceError("archive_invalid")
        if not found or not files:
            raise SourceError("missing_subdir")
    except BaseException:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    return {"files": files, "bytes": total}


def refuse_links(tree: Path) -> None:
    """Raise unless *tree* holds only regular files and folders (no symlinks, junctions or others)."""
    for root, dirs, names in os.walk(tree):
        for name in [*dirs, *names]:
            info = os.lstat(os.path.join(root, name))
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise SourceError("unsafe_archive")
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise SourceError("unsafe_archive")


# ── Session cache and staging ──


def _forget_old_caches(parent: Path, keep: Path, older_than_s: float = 24 * 3600) -> None:
    """Archives and staging folders left in the temporary folder by a Core that did not exit cleanly.

    ``STAGING_PREFIX`` also covers ``CACHE_PREFIX``. A day is far longer than any install may run.
    """
    now = time.time()
    try:
        candidates = list(parent.glob(STAGING_PREFIX + "*"))
    except OSError:
        return
    for folder in candidates:
        try:
            if folder != keep and folder.is_dir() and not folder.is_symlink() \
                    and now - folder.stat().st_mtime > older_than_s:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            continue


class PluginSources:
    """Downloads, checks and extracts plugin code; keeps checked archives while Core runs."""

    def __init__(self, *, client_factory: Callable[[], Any] | None = None, root: Path | None = None,
                 limits: Limits = LIMITS, known_hashes: Callable[[str, str], str | None] | None = None) -> None:
        self.client_factory, self.limits = client_factory, limits
        self.known_hashes = known_hashes or (lambda _repo, _sha: None)
        self._root = Path(root) if root is not None else None
        self._cache: Path | None = None
        self._archives: dict[tuple[str, str], tuple[Path, str, int]] = {}
        self._lock = threading.Lock()

    def _cache_dir(self) -> Path:
        if self._cache is None or not self._cache.is_dir():
            parent = self._root or Path(tempfile.gettempdir())
            parent.mkdir(parents=True, exist_ok=True)
            self._cache = Path(tempfile.mkdtemp(prefix=CACHE_PREFIX, dir=parent))
            atexit.register(shutil.rmtree, str(self._cache), True)
            _forget_old_caches(parent, self._cache)
        return self._cache

    def cached(self, repo: str, sha: str) -> Path | None:
        """The archive of *repo* at *sha* already downloaded in this session, if it is still intact."""
        with self._lock:
            return self._cached_locked((repo_key(repo), sha.lower()))

    def _cached_locked(self, key: tuple[str, str]) -> Path | None:
        found = self._archives.get(key)
        if found is None:
            return None
        path, digest, size = found
        try:
            intact = (path.is_file() and not path.is_symlink() and path.stat().st_size == size
                      and file_sha256(path) == digest)
        except OSError:
            intact = False
        if not intact:
            self._archives.pop(key, None)
            Path(path).unlink(missing_ok=True)
            return None
        return path

    def forget(self, repo: str, sha: str) -> None:
        with self._lock:
            found = self._archives.pop((repo_key(repo), sha.lower()), None)
        if found is not None:
            found[0].unlink(missing_ok=True)

    def archive(self, repo: str, sha: str, *, progress: Callable[[int, int], None] | None = None,
                on_cached: Callable[[], None] | None = None) -> tuple[Path, str]:
        """``(archive, sha256)`` of *repo* at *sha*: from this session's cache, else downloaded."""
        url = codeload_url(repo, sha)
        found = github_repo(repo)
        if url is None or found is None:
            raise SourceError("source_unsupported", fallback=True)
        key = (repo_key(repo), sha.lower())
        expected = self.known_hashes(repo, sha.lower())
        if expected is not None and not _HASH.fullmatch(expected.lower()):
            expected = None
        with self._lock:
            path = self._cached_locked(key)
            if path is not None:
                if on_cached is not None:
                    on_cached()
                return path, self._archives[key][1]
            target = self._cache_dir() / f"{found[0]}-{found[1]}-{sha.lower()}.tar.gz"
            client = self.client_factory() if self.client_factory is not None else None
            try:
                digest, size = download(url, target, limits=self.limits, expected_sha256=expected,
                                        progress=progress, client=client)
            finally:
                if client is not None:
                    client.close()
            self._archives[key] = (target, digest, size)
            return target, digest

    def prepare(self, repo: str, sha: str, subdir: str, *, progress: Callable[[int, int], None] | None = None,
                on_cached: Callable[[], None] | None = None, on_verify: Callable[[], None] | None = None) -> Path:
        """A new staging folder: ``tree/`` (the plugin's files) and ``source.json`` (what it is).

        The caller removes it (``discard``) once the engine's installer has copied ``tree/``.
        """
        found = github_repo(repo)
        if found is None or not _SHA.fullmatch((sha or "").lower()):
            raise SourceError("source_unsupported", fallback=True)
        subdir_parts(subdir)
        archive, digest = self.archive(repo, sha, progress=progress, on_cached=on_cached)
        if on_verify is not None:
            on_verify()
        staging = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=self._root))
        try:
            counts = extract_plugin(archive, repo_name=found[1], sha=sha, subdir=subdir,
                                    destination=staging / TREE_DIR, limits=self.limits)
            refuse_links(staging / TREE_DIR)
            (staging / SOURCE_FILE).write_text(json.dumps({
                "repo": repo, "sha": sha.lower(), "subdir": "/".join(subdir_parts(subdir)),
                "archive_sha256": digest, **counts,
            }, sort_keys=True), encoding="utf-8")
        except SourceError as exc:
            discard(staging)
            if exc.code not in ("filesystem_error",):
                self.forget(repo, sha)  # a refused archive is never reused
            raise
        except BaseException:
            discard(staging)
            raise
        return staging


def discard(staging: Path | None) -> None:
    if staging is not None:
        shutil.rmtree(staging, ignore_errors=True)
