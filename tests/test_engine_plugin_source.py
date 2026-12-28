"""Engine plugins without Git (core/engine_plugin_source.py, 2026-12-14).

Every archive here is a small fake built in a temporary folder, shaped like GitHub's
``codeload`` archives (``git archive``: one ``<repo>-<sha>`` top folder and the commit id in the pax
header). The network is an ``httpx.MockTransport``: nothing leaves the test.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import tarfile
import time
from pathlib import Path

import httpx
import pytest

from core import engine_plugin_source as source
from core.engine_plugin_source import (
    Limits,
    PluginSources,
    SourceError,
    codeload_url,
    download,
    extract_plugin,
    github_repo,
    refuse_links,
)

SHA = "f814c83d070944b376f16b20379867d64cef3d4b"
OTHER = "0123456789abcdef0123456789abcdef01234567"
REPO = "https://github.com/NousResearch/hermes-official-plugins"
TOP = f"hermes-official-plugins-{SHA}"
URL = f"https://codeload.github.com/NousResearch/hermes-official-plugins/tar.gz/{SHA}"


def _tar(path: Path, members: list[tuple], *, comment: str | None = SHA, top: str = TOP) -> Path:
    """members: ``(name, kind, payload)``; kind is file, dir, sym, link or fifo. Names are under *top*."""
    headers = {"comment": comment} if comment is not None else {}
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT, pax_headers=headers) as tar:
        root = tarfile.TarInfo(top)
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        for name, kind, payload in members:
            raw = name.startswith(("/", "..", "!")) or name.startswith(top)
            info = tarfile.TarInfo(name.removeprefix("!") if raw else f"{top}/{name}")
            if kind == "file":
                data = payload if isinstance(payload, bytes) else str(payload).encode()
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
                continue
            info.type = {"dir": tarfile.DIRTYPE, "sym": tarfile.SYMTYPE, "link": tarfile.LNKTYPE,
                         "fifo": tarfile.FIFOTYPE}[kind]
            if kind in ("sym", "link"):
                info.linkname = payload
            tar.addfile(info)
    return path


def _good(tmp_path: Path, **kwargs) -> Path:
    return _tar(tmp_path / "good.tar.gz", [
        ("README.md", "file", "repo readme"),
        ("hermes-security", "dir", None),
        ("hermes-security/plugin.yaml", "file", "name: hermes-security\nversion: 1.0.0\n"),
        ("hermes-security/__init__.py", "file", "def register(ctx):\n    pass\n"),
        ("hermes-security/rules/basic.yaml", "file", "rules: []\n"),
        ("other-plugin/plugin.yaml", "file", "name: other\n"),
        ("other-plugin/link-elsewhere", "sym", "../README.md"),  # outside the plugin: never extracted
        ("third-plugin/plugin.yaml", "file", "name: third\n"),
    ], **kwargs)


def _extract(archive: Path, tmp_path: Path, *, subdir: str = "hermes-security", sha: str = SHA,
             limits: Limits = source.LIMITS) -> tuple[dict, Path]:
    destination = tmp_path / "staging" / "tree"
    destination.parent.mkdir(exist_ok=True)
    counts = extract_plugin(archive, repo_name="hermes-official-plugins", sha=sha, subdir=subdir,
                            destination=destination, limits=limits)
    return counts, destination


def _refused(code: str, archive: Path, tmp_path: Path, **kwargs) -> SourceError:
    with pytest.raises(SourceError) as caught:
        _extract(archive, tmp_path, **kwargs)
    assert caught.value.code == code
    assert not (tmp_path / "staging" / "tree").exists(), "a refused archive leaves nothing behind"
    return caught.value


# ── The archive's address ──


def test_only_github_https_repositories_and_full_pins_have_an_archive():
    assert codeload_url(REPO, SHA) == URL
    assert codeload_url(REPO + ".git/", SHA.upper()) == URL
    assert github_repo("https://github.com/NVIDIA/skills") == ("NVIDIA", "skills")
    for repo in ("http://github.com/a/b", "https://gitlab.com/a/b", "https://github.com/a",
                 "https://github.com/a/b/tree/main", "https://github.com/a/b?x=1", "https://github.com/a/..",
                 "https://user@github.com/a/b", "git@github.com:a/b.git"):
        assert codeload_url(repo, SHA) is None, repo
    assert codeload_url(REPO, "f814c83d") is None


# ── Check and extract ──


def test_a_good_archive_gives_only_the_plugin_folder(tmp_path):
    counts, tree = _extract(_good(tmp_path), tmp_path)
    assert counts == {"files": 3, "bytes": len("name: hermes-security\nversion: 1.0.0\n")
                      + len("def register(ctx):\n    pass\n") + len("rules: []\n")}
    found = sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*"))
    assert found == ["__init__.py", "plugin.yaml", "rules", "rules/basic.yaml"]
    assert (tree / "plugin.yaml").read_bytes() == b"name: hermes-security\nversion: 1.0.0\n"


def test_a_plugin_at_the_repository_root_takes_every_file(tmp_path):
    archive = _tar(tmp_path / "root.tar.gz", [("plugin.yaml", "file", "name: root\n"), ("tools/a.py", "file", "x = 1\n")])
    counts, tree = _extract(archive, tmp_path, subdir="")
    assert counts["files"] == 2 and (tree / "tools" / "a.py").is_file()


def test_the_wrong_top_folder_is_refused(tmp_path):
    archive = _tar(tmp_path / "top.tar.gz", [("hermes-security/plugin.yaml", "file", "x")],
                   top=f"other-repo-{SHA}")
    error = _refused("archive_invalid", archive, tmp_path)
    assert error.fallback is False


def test_a_second_top_folder_is_refused(tmp_path):
    archive = _tar(tmp_path / "two.tar.gz", [("hermes-security/plugin.yaml", "file", "x"),
                                             (f"!elsewhere-{SHA}/evil.py", "file", "x")])
    _refused("archive_invalid", archive, tmp_path)


def test_another_commit_is_refused_and_git_may_try(tmp_path):
    error = _refused("not_pinned_commit", _good(tmp_path, comment=OTHER), tmp_path)
    assert error.fallback is True  # an annotated-tag pin: the engine's Git path peels it itself
    _refused("not_pinned_commit", _good(tmp_path, comment=None), tmp_path)


@pytest.mark.parametrize("name", [
    "../escape.py",
    "/etc/escape.py",
    f"{TOP}/hermes-security/../../escape.py",
    f"{TOP}/other-plugin/../../escape.py",  # outside the plugin folder too: the whole archive is refused
    f"{TOP}/./hermes-security/x.py",
])
def test_path_traversal_anywhere_is_refused(tmp_path, name):
    archive = _tar(tmp_path / "trav.tar.gz", [("hermes-security/plugin.yaml", "file", "x"), (name, "file", "evil")])
    error = _refused("unsafe_archive", archive, tmp_path)
    assert error.fallback is False
    assert not (tmp_path / "escape.py").exists() and not (tmp_path / "staging" / "escape.py").exists()


@pytest.mark.parametrize("kind,payload", [("sym", "../../README.md"), ("sym", "/etc/passwd"),
                                          ("link", f"{TOP}/README.md"), ("fifo", None)])
def test_links_and_devices_inside_the_plugin_are_refused(tmp_path, kind, payload):
    archive = _tar(tmp_path / "link.tar.gz", [("hermes-security/plugin.yaml", "file", "x"),
                                              ("hermes-security/innocent", kind, payload)])
    assert _refused("unsafe_archive", archive, tmp_path).fallback is False


def test_the_plugin_folder_itself_as_a_link_is_refused(tmp_path):
    archive = _tar(tmp_path / "dirlink.tar.gz", [("hermes-security", "sym", "other-plugin")])
    _refused("unsafe_archive", archive, tmp_path)


@pytest.mark.parametrize("name", ["hermes-security/CON.py", "hermes-security/a:b.py", "hermes-security/trailing.",
                                  "hermes-security/back\\slash.py", "hermes-security/nul.txt"])
def test_names_windows_cannot_hold_are_refused(tmp_path, name):
    archive = _tar(tmp_path / "names.tar.gz", [("hermes-security/plugin.yaml", "file", "x"), (name, "file", "x")])
    _refused("unsafe_archive", archive, tmp_path)


def test_the_same_path_twice_by_letter_case_is_refused(tmp_path):
    archive = _tar(tmp_path / "case.tar.gz", [("hermes-security/Plugin.yaml", "file", "a"),
                                              ("hermes-security/plugin.yaml", "file", "b")])
    _refused("unsafe_archive", archive, tmp_path)


def test_too_many_files_or_bytes_in_the_plugin_is_refused(tmp_path):
    archive = _good(tmp_path)
    assert _refused("plugin_too_big", archive, tmp_path, limits=Limits(plugin_files=2)).fallback is False
    _refused("plugin_too_big", archive, tmp_path, limits=Limits(plugin_bytes=20))
    _refused("plugin_too_big", archive, tmp_path, limits=Limits(file_bytes=10))


def test_an_archive_that_declares_too_much_is_refused(tmp_path):
    archive = _good(tmp_path)
    assert _refused("too_big", archive, tmp_path, limits=Limits(archive_members=3)).fallback is True
    _refused("too_big", archive, tmp_path, limits=Limits(archive_unpacked=40))


def test_a_missing_plugin_folder_is_refused(tmp_path):
    assert _refused("missing_subdir", _good(tmp_path), tmp_path, subdir="not-there").fallback is False
    empty = _tar(tmp_path / "empty.tar.gz", [("hermes-security", "dir", None), ("README.md", "file", "x")])
    _refused("missing_subdir", empty, tmp_path)


def test_something_that_is_not_a_tar_gz_is_refused(tmp_path):
    (tmp_path / "html.tar.gz").write_bytes(b"<html>rate limited</html>")
    _refused("archive_invalid", tmp_path / "html.tar.gz", tmp_path)
    good = _good(tmp_path).read_bytes()
    (tmp_path / "cut.tar.gz").write_bytes(good[: len(good) // 2])
    _refused("archive_invalid", tmp_path / "cut.tar.gz", tmp_path)
    (tmp_path / "plain.tar.gz").write_bytes(gzip.compress(b"not a tar at all" * 40))
    _refused("archive_invalid", tmp_path / "plain.tar.gz", tmp_path)


def test_a_leftover_destination_is_never_merged_into(tmp_path):
    destination = tmp_path / "staging" / "tree"
    destination.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        extract_plugin(_good(tmp_path), repo_name="hermes-official-plugins", sha=SHA, subdir="hermes-security",
                       destination=destination)


def test_refuse_links_finds_a_link_planted_after_extraction(tmp_path):
    (tmp_path / "tree").mkdir()
    (tmp_path / "tree" / "ok.py").write_text("x", encoding="utf-8")
    refuse_links(tmp_path / "tree")
    try:
        (tmp_path / "tree" / "planted").symlink_to(tmp_path)
    except OSError:
        pytest.skip("this Windows account cannot create symlinks")
    with pytest.raises(SourceError) as caught:
        refuse_links(tmp_path / "tree")
    assert caught.value.code == "unsafe_archive"


# ── Download ──


def _serving(body: bytes, *, status: int = 200, headers: dict | None = None, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        chunks = [body[i:i + 4096] for i in range(0, len(body), 4096)]
        return httpx.Response(status, content=iter(chunks), headers=headers or {})  # streamed, like the network

    return lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_download_streams_with_progress_and_a_hash(tmp_path):
    body = _good(tmp_path).read_bytes()
    seen, progress = [], []
    client = _serving(body, headers={"content-length": str(len(body))}, seen=seen)()
    digest, size = download(URL, tmp_path / "a.tar.gz", client=client, progress=lambda d, t: progress.append((d, t)))
    assert size == len(body) and (tmp_path / "a.tar.gz").read_bytes() == body
    assert digest == source.file_sha256(tmp_path / "a.tar.gz")
    assert progress[-1] == (len(body), len(body))
    assert str(seen[0].url) == URL and seen[0].headers["accept-encoding"] == "identity"
    assert not list(tmp_path.glob("*.part"))


def test_download_refuses_other_hosts_redirects_and_errors(tmp_path):
    with pytest.raises(SourceError) as caught:
        download("http://codeload.github.com/a/b/tar.gz/" + SHA, tmp_path / "x", client=_serving(b"")())
    assert caught.value.code == "source_unsupported"
    with pytest.raises(SourceError):
        download("https://example.test/a/b/tar.gz/" + SHA, tmp_path / "x", client=_serving(b"")())
    for status in (302, 404, 500):
        with pytest.raises(SourceError) as caught:
            download(URL, tmp_path / "x", client=_serving(b"", status=status, headers={"location": "https://x.test"})())
        assert caught.value.code == "download_failed" and caught.value.fallback is True
    assert not (tmp_path / "x").exists()


def test_a_network_error_is_a_download_failure(tmp_path):
    def broken(request):
        raise httpx.ConnectError("no route", request=request)

    client = httpx.Client(transport=httpx.MockTransport(broken))
    with pytest.raises(SourceError) as caught:
        download(URL, tmp_path / "x", client=client)
    assert caught.value.code == "download_failed" and caught.value.fallback is True
    assert not list(tmp_path.iterdir())


def test_a_download_over_the_limit_stops(tmp_path):
    body = b"x" * 5000
    with pytest.raises(SourceError) as caught:  # said up front
        download(URL, tmp_path / "x", client=_serving(body, headers={"content-length": "5000"})(),
                 limits=Limits(archive_bytes=1000))
    assert caught.value.code == "too_big" and caught.value.fallback is True
    with pytest.raises(SourceError) as caught:  # not said: counted while streaming
        download(URL, tmp_path / "x", client=_serving(body)(), limits=Limits(archive_bytes=1000))
    assert caught.value.code == "too_big"
    assert not list(tmp_path.iterdir())


def test_a_slow_download_stops_at_the_time_limit(tmp_path):
    ticks = iter([0.0, 1000.0, 2000.0, 3000.0])
    with pytest.raises(SourceError) as caught:
        download(URL, tmp_path / "x", client=_serving(b"x" * 600_000)(), clock=lambda: next(ticks),
                 limits=Limits(total_s=10))
    assert caught.value.code == "download_failed"


def test_a_known_content_hash_is_checked(tmp_path):
    body = _good(tmp_path).read_bytes()
    with pytest.raises(SourceError) as caught:
        download(URL, tmp_path / "x", client=_serving(body)(), expected_sha256="0" * 64)
    assert caught.value.code == "archive_invalid" and caught.value.fallback is False
    assert not (tmp_path / "x").exists()


# ── Session cache and staging ──


def _sources(tmp_path: Path, body: bytes, seen: list, **kwargs) -> PluginSources:
    return PluginSources(client_factory=_serving(body, seen=seen), root=tmp_path / "temp", **kwargs)


def test_prepare_gives_a_staging_folder_and_reuses_the_archive_in_this_session(tmp_path):
    seen = []
    sources = _sources(tmp_path, _good(tmp_path).read_bytes(), seen)
    cached = []
    first = sources.prepare(REPO, SHA, "hermes-security", on_cached=lambda: cached.append(1))
    meta = json.loads((first / "source.json").read_text("utf-8"))
    assert meta["repo"] == REPO and meta["sha"] == SHA and meta["subdir"] == "hermes-security"
    assert meta["files"] == 3 and len(meta["archive_sha256"]) == 64
    assert sorted(p.name for p in first.iterdir()) == ["source.json", "tree"]
    second = sources.prepare(REPO.upper().replace("HTTPS://GITHUB.COM", "https://github.com"), SHA, "third-plugin",
                             on_cached=lambda: cached.append(1))
    assert len(seen) == 1 and cached == [1]  # one download for two plugins of the same repository and pin
    assert (second / "tree" / "plugin.yaml").read_text("utf-8") == "name: third\n"
    assert first != second
    source.discard(first)
    source.discard(second)
    assert not first.exists() and not second.exists()


def test_a_cached_archive_that_changed_on_disk_is_downloaded_again(tmp_path):
    seen = []
    sources = _sources(tmp_path, _good(tmp_path).read_bytes(), seen)
    source.discard(sources.prepare(REPO, SHA, "hermes-security"))
    archive = sources.cached(REPO, SHA)
    assert archive is not None
    archive.write_bytes(archive.read_bytes() + b"tampered")
    assert sources.cached(REPO, SHA) is None
    source.discard(sources.prepare(REPO, SHA, "hermes-security"))
    assert len(seen) == 2


def test_a_refused_archive_is_not_kept(tmp_path):
    seen = []
    sources = _sources(tmp_path, _good(tmp_path, comment=OTHER).read_bytes(), seen)
    with pytest.raises(SourceError):
        sources.prepare(REPO, SHA, "hermes-security")
    assert sources.cached(REPO, SHA) is None
    assert not [p for p in (tmp_path / "temp").rglob("*") if p.is_file()], "no archive or staging is left"


def test_prepare_refuses_sources_it_cannot_download_before_any_request(tmp_path):
    seen = []
    sources = _sources(tmp_path, b"", seen)
    for repo, subdir in (("https://gitlab.com/a/b", ""), (REPO, "../escape")):
        with pytest.raises(SourceError):
            sources.prepare(repo, SHA, subdir)
    assert seen == []


def test_folders_a_crashed_core_left_are_cleaned_after_a_day(tmp_path):
    day_old = time.time() - 25 * 3600
    old_archives = tmp_path / "iris-plugin-archives-old"
    old_staging = tmp_path / "iris-plugin-abc123"
    fresh_staging = tmp_path / "iris-plugin-fresh"
    other = tmp_path / "someone-else"
    for folder in (old_archives, old_staging, fresh_staging, other):
        (folder / "tree").mkdir(parents=True)
    for folder in (old_archives, old_staging, other):
        os.utime(folder, (day_old, day_old))
    stray_file = tmp_path / "iris-plugin-note.txt"
    stray_file.write_text("not a folder", encoding="utf-8")
    os.utime(stray_file, (day_old, day_old))
    sources = PluginSources(root=tmp_path)
    cache = sources._cache_dir()
    assert cache.is_dir() and fresh_staging.is_dir() and other.is_dir() and stray_file.is_file()
    assert not old_archives.exists() and not old_staging.exists()
