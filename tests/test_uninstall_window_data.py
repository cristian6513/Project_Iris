"""«Borrar también mi perfil de Iris y los datos de sus ventanas» (audit 2026-12-20).

Windows keeps a WebView2 profile, a log and the position of each window in %LOCALAPPDATA% and
%APPDATA%, outside the installation and the profile: hundreds of MB the uninstaller never
mentioned. Everything here uses disposable folders; tests/conftest.py hides the real ones.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import iris_installer as installer
from core import iris_updates as upd
from scripts import build_installer
from tests.test_iris_installer import _profile_format, quiet  # noqa: F401
from tests.test_iris_installer_review import _junction, _unjunction
from tests.test_iris_updates import installed, keypair, profile  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "desktop/installer/iris-os.nsi").read_text("utf-8")
IRIS, COMPANION = "os.iris.desktop", "os.iris.desktop-companion"


def _file(path: Path, text: str = "dato") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


@pytest.fixture
def windows(tmp_path, monkeypatch):
    """What both windows leave, next to folders of other programs that must stay."""
    local, roaming = tmp_path / "Local ñ", tmp_path / "Roaming"
    for identifier in (IRIS, COMPANION):
        _file(local / identifier / "EBWebView/Default/Cache/Cache_Data/data_0")
        _file(local / identifier / "EBWebView/Local State")
        _file(roaming / identifier / ".window-state.json", "{}")
    _file(local / IRIS / "logs/desktop.log")
    others = [_file(local / "os.iris.ktx2-qa/EBWebView/Local State"), _file(local / "IrisOS-Release/clave.txt"),
              _file(local / "os.iris.desktop.otro/EBWebView/Local State"), _file(roaming / "os.iris/ajeno.json")]
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setattr(installer, "_webviews_of", lambda folder: [])
    folders = {IRIS: [local / IRIS, roaming / IRIS], COMPANION: [local / COMPANION, roaming / COMPANION]}
    yield SimpleNamespace(local=local, roaming=roaming, others=others, folders=folders)
    assert all(path.is_file() for path in others)


def _left(windows, identifier: str) -> list[bool]:
    return [folder.exists() for folder in windows.folders[identifier]]


@pytest.fixture
def ready(installed, quiet, profile, windows, monkeypatch):  # noqa: F811
    """An installation and an idle profile, with no Companion installed."""
    _profile_format(profile.iris)
    monkeypatch.setattr(installer, "remove_companion", lambda: {"installed": False})
    return SimpleNamespace(root=installed.install.root, iris=profile.iris, hermes=profile.hermes, windows=windows)


def test_the_names_are_the_ones_tauri_uses():
    for app, identifier in (("desktop", IRIS), ("companion", COMPANION)):
        assert json.loads((ROOT / app / "src-tauri/tauri.conf.json").read_text("utf-8"))["identifier"] == identifier
    assert list(installer.WINDOWS) == [IRIS, COMPANION]
    source = (ROOT / "core/iris_installer.py").read_text("utf-8")
    assert "glob(" not in source[source.index("WINDOWS = {"):source.index("def deletion_summary")]


def test_other_tests_cannot_reach_the_real_folders():
    if os.name != "nt":
        pytest.skip("only Windows keeps these folders")
    assert os.environ.get("LOCALAPPDATA") and installer.window_data_base("LOCALAPPDATA") is None
    assert installer.window_folders(IRIS) == []


def test_without_the_choice_everything_stays(ready):
    report = installer.uninstall(ready.root, delete_data=False)
    assert "windows" not in report and report["warnings"] == [] and ready.iris.exists()
    assert _left(ready.windows, IRIS) == _left(ready.windows, COMPANION) == [True, True]


def test_with_the_choice_both_windows_go_with_the_profile_and_nothing_else(ready):
    _file(ready.hermes / ".env")
    report = installer.uninstall(ready.root, delete_data=True)
    assert report["warnings"] == [] and not ready.iris.exists() and (ready.hermes / ".env").exists()
    assert _left(ready.windows, IRIS) == _left(ready.windows, COMPANION) == [False, False]
    assert len(report["windows"]["deleted"]) == 4
    assert installer.uninstall(ready.root, delete_data=True)["windows"] == {"deleted": [], "warnings": []}


def test_a_folder_that_is_a_link_is_refused_and_its_target_untouched(ready, tmp_path):
    outside = _file(tmp_path / "fuera/EBWebView/importante.txt").parents[1]
    folder = ready.windows.folders[IRIS][0]
    installer.remove_tree(folder)
    _junction(folder, outside)
    try:
        report = installer.uninstall(ready.root, delete_data=True)
        assert (outside / "EBWebView/importante.txt").is_file() and installer.is_link(folder)
        assert len(report["warnings"]) == 1 and "es un enlace" in report["warnings"][0]
        assert _left(ready.windows, COMPANION) == [False, False]
    finally:
        _unjunction(folder)


def test_a_linked_entry_is_refused_before_anything_of_that_window_is_deleted(ready, tmp_path):
    outside = _file(tmp_path / "fuera/importante.txt").parent
    folder = ready.windows.folders[IRIS][0]
    installer.remove_tree(folder / "logs")
    _junction(folder / "logs", outside)
    try:
        report = installer.uninstall(ready.root, delete_data=True)
        assert (outside / "importante.txt").is_file() and (folder / "EBWebView/Local State").is_file()
        assert "es un enlace" in report["warnings"][0]
    finally:
        _unjunction(folder / "logs")


def test_a_link_deep_inside_is_unlinked_and_never_entered(ready, tmp_path):
    outside = _file(tmp_path / "fuera/importante.txt").parent
    folder = ready.windows.folders[IRIS][0]
    _junction(folder / "EBWebView/Default/enlace", outside)
    report = installer.uninstall(ready.root, delete_data=True)
    assert report["warnings"] == [] and not folder.exists() and (outside / "importante.txt").is_file()


def test_files_iris_does_not_know_stay_and_are_reported(ready):
    folder = ready.windows.folders[IRIS][0]
    note = _file(folder / "notas.txt", "algo de la persona")
    report = installer.uninstall(ready.root, delete_data=True)
    assert note.is_file() and [path.name for path in folder.iterdir()] == ["notas.txt"]
    assert str(folder) in report["warnings"][0] and "no reconoce" in report["warnings"][0]


def test_a_window_still_open_keeps_its_data_and_is_not_ended(ready, monkeypatch):
    class Webview:
        def terminate(self):
            raise AssertionError("the uninstaller must not end it")
        kill = terminate

    folder = ready.windows.folders[COMPANION][0]
    monkeypatch.setattr(installer, "_webviews_of", lambda asked: [Webview()] if asked == folder else [])
    monkeypatch.setattr(upd, "_wait_gone", lambda processes, timeout: processes)
    report = installer.uninstall(ready.root, delete_data=True)
    assert (folder / "EBWebView/Local State").is_file() and "sigue abierta" in report["warnings"][0]
    assert _left(ready.windows, IRIS) == [False, False]


def test_only_the_webviews_of_that_window_count(monkeypatch, tmp_path):
    import psutil

    def process(name, *arguments):
        return SimpleNamespace(info={"name": name}, cmdline=lambda: ["program.exe", *arguments])

    folder = tmp_path / IRIS
    own = process("msedgewebview2.exe", f"--user-data-dir={folder / 'EBWebView'}")
    others = [process("msedgewebview2.exe", f"--user-data-dir={tmp_path / COMPANION / 'EBWebView'}"),
              process("explorer.exe", str(folder / "EBWebView")), process(None)]
    monkeypatch.setattr(psutil, "process_iter", lambda _fields: [own, *others])
    assert installer._webviews_of(folder) == [own]


@pytest.mark.parametrize("companion", [{"installed": True, "kept": "instalado fuera de Iris OS"},
                                       {"installed": True, "warning": "No se pudo quitar el Companion."}])
def test_a_companion_that_stays_keeps_its_data(ready, monkeypatch, companion):
    monkeypatch.setattr(installer, "remove_companion", lambda: companion)
    report = installer.uninstall(ready.root, delete_data=True)
    assert _left(ready.windows, COMPANION) == [True, True] and _left(ready.windows, IRIS) == [False, False]
    assert any("el Companion sigue instalado" in warning for warning in report["warnings"])


def test_another_iris_using_the_profile_keeps_every_window(ready, monkeypatch):
    import core.profile_paths as paths

    monkeypatch.setattr(paths, "_existing_compatible_writer_pids", lambda home: {1234})
    report = installer.uninstall(ready.root, delete_data=True)
    assert ready.iris.exists() and _left(ready.windows, IRIS) == _left(ready.windows, COMPANION) == [True, True]
    assert len(report["warnings"]) == 5  # the profile and the four folders


def test_data_shared_with_the_engine_is_never_deleted(ready, monkeypatch):
    inside = ready.windows.folders[IRIS][0] / "EBWebView/motor"
    _file(inside / ".env")
    monkeypatch.setenv("HERMES_HOME", str(inside))
    report = installer.uninstall(ready.root, delete_data=True)
    assert (inside / ".env").is_file() and any("motor de IA" in warning for warning in report["warnings"])


@pytest.mark.parametrize("value", ["", "relativa", "C:/no/existe"])
def test_an_unusable_base_folder_deletes_nothing(ready, monkeypatch, value):
    monkeypatch.setenv("LOCALAPPDATA", value)
    monkeypatch.setenv("APPDATA", value)
    assert installer.uninstall(ready.root, delete_data=True)["windows"] == {"deleted": [], "warnings": []}
    assert _left(ready.windows, IRIS) == [True, True]


def test_the_confirmation_names_each_folder_it_will_delete(ready, capsys):
    installer.remove_tree(ready.windows.folders[COMPANION][1])
    assert installer.main(["profile"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [f"{ready.iris} (tu perfil)", *(f"{path} (la ventana de Iris)" for path in ready.windows.folders[IRIS]),
                     f"{ready.windows.folders[COMPANION][0]} (el Companion)"]


def test_a_kept_window_reaches_the_uninstaller_as_a_warning(ready, capsys):
    _file(ready.windows.folders[IRIS][0] / "notas.txt")
    assert installer.main(["uninstall", "--root", str(ready.root), "--delete-profile"]) == installer.WARNINGS
    assert str(ready.windows.folders[IRIS][0]) in capsys.readouterr().out


def test_the_uninstaller_page_says_what_stays_and_never_deletes_it_itself():
    page = SCRIPT[SCRIPT.index("Function un.DataPage"):SCRIPT.index("Function un.RunVersionPython")]
    for text in ("Se quedan en este PC", "Los datos de las ventanas de Iris y del Companion", "cientos de MB",
                 "Borrar también mi perfil de Iris y los datos de sus ventanas", "motor de IA nunca se borran"):
        assert text in page
    assert "Hermes" not in page
    section = SCRIPT[SCRIPT.index('Section "Uninstall"'):]
    # The script only looks and tells: every delete of that data is the version's own Python.
    assert not re.search(r"(RMDir|Delete)\b[^\n]*(LOCALAPPDATA|APPDATA|os\.iris\.desktop)", SCRIPT)
    assert all(name in section for name in installer.WINDOWS)


NSIS = build_installer.DEFAULT_NSIS / "makensis.exe"


@pytest.mark.skipif(os.name != "nt" or not NSIS.is_file(), reason="needs Windows and the reviewed NSIS")
@pytest.mark.parametrize("code, ticked, present, expected", [
    ("0", True, True, "Los datos de las ventanas de Iris"),  # the version that ran does not know them
    ("0", True, False, ""), ("0", False, True, ""), ("2", True, True, "un aviso"),
])
def test_data_an_older_version_left_is_mentioned(tmp_path, code, ticked, present, expected):
    section = SCRIPT[SCRIPT.index('Section "Uninstall"'):]
    block = section[section.index("    ${If} $0 = 2"):section.index('    SetOutPath "$TEMP"')]
    local = tmp_path / "Local"
    if present:
        _file(local / COMPANION / "EBWebView/Local State")
    # The real branch, with its folder disposable and its messages written down instead of shown.
    block = re.sub(r'MessageBox \S+ ("[^\n]*") /SD IDOK', r"StrCpy $Shown \1", block.replace("$LOCALAPPDATA", str(local)))
    assert "MessageBox" not in block
    (tmp_path / "probe.nsi").write_text("\n".join((
        "Unicode true", f'OutFile "{tmp_path / "probe.exe"}"', "RequestExecutionLevel user", "SilentInstall silent",
        "!include LogicLib.nsh", "!include nsDialogs.nsh", '!define PRODUCT "Iris OS"', "Var DeleteData", "Var Shown",
        "Section", f"  StrCpy $DeleteData ${{BST_{'CHECKED' if ticked else 'UNCHECKED'}}}", f"  StrCpy $0 '{code}'",
        "  StrCpy $1 'un aviso'", block, '  FileOpen $9 "$EXEDIR\\dicho.txt" w', "  FileWriteUTF16LE $9 $Shown",
        "  FileClose $9", "SectionEnd")), "utf-8")
    built = subprocess.run([str(NSIS), "/V1", "/INPUTCHARSET", "UTF8", str(tmp_path / "probe.nsi")],
                           capture_output=True, text=True)
    assert built.returncode == 0, built.stdout + built.stderr
    subprocess.run([str(tmp_path / "probe.exe"), "/S"], check=True, timeout=60)
    said = (tmp_path / "dicho.txt").read_bytes().decode("utf-16-le")
    assert said.startswith(expected) if expected else said == ""
