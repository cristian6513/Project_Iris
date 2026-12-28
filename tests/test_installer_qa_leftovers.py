"""The QA script starts on a PC without the usual folders, and lists what the uninstaller left.

It runs in Windows PowerShell with every folder it reads redirected to disposable ones. The
registry entries it looks at are only read.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

INSTALLER = Path(__file__).resolve().parents[1] / "desktop" / "installer"
SCRIPT = INSTALLER / "verificar-instalacion.ps1"
POWERSHELL = shutil.which("powershell.exe")
WINDOWS = ("os.iris.desktop", "os.iris.desktop-companion")

pytestmark = pytest.mark.skipif(os.name != "nt" or not POWERSHELL, reason="needs Windows PowerShell")


def _file(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


@pytest.fixture
def pc(tmp_path):
    """A user folder without Desktop, Documents or Start menu."""
    user = tmp_path / "Usuario ñ"
    places = SimpleNamespace(user=user, local=user / "AppData/Local", roaming=user / "AppData/Roaming",
                             iris=user / ".iris", engine=user / "AppData/Local/hermes",
                             root=tmp_path / "Iris OS", reports=tmp_path / "informes")
    for folder in (places.local, places.roaming, places.reports):
        folder.mkdir(parents=True)
    return places


def _run(pc, phase: str, *arguments: str) -> dict:
    env = {**os.environ, "USERPROFILE": str(pc.user), "LOCALAPPDATA": str(pc.local), "APPDATA": str(pc.roaming),
           "IRIS_HOME": str(pc.iris), "HERMES_HOME": str(pc.engine)}
    env.pop("PSMODULEPATH", None)  # os.environ keeps names in capitals; without it, it finds its own modules
    run = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
                          "-Fase", phase, "-Carpeta", str(pc.root), "-CarpetaQa", str(pc.user / "qa"), *arguments],
                         cwd=pc.reports, env=env, capture_output=True, timeout=180)
    assert run.returncode == 0, run.stdout.decode("utf-8", "replace") + run.stderr.decode("utf-8", "replace")
    (report,) = pc.reports.glob(f"qa-iris-{phase}-*.json")
    answer = json.loads(report.read_text("utf-8-sig"))
    report.unlink()
    answer["estados"] = {check["prueba"]: check["estado"] for check in answer["pruebas"]}
    return answer


def _left(report: dict) -> dict[str, bool]:
    return {rest["que"]: rest["debe_quedar"] for rest in report["restos"]}


def _data(pc) -> None:
    _file(pc.iris / "memoria.db")
    _file(pc.engine / ".env")
    for name in WINDOWS:
        _file(pc.local / name / "EBWebView/Default/Cache/data_0", 3 * 1024 * 1024)
        _file(pc.roaming / name / ".window-state.json")


@pytest.mark.parametrize("known", ["", "Z:/no/existe"])
def test_the_folders_of_the_script_never_depend_on_them_existing(tmp_path, known):
    """H20: on a PC where one of these folders is missing, the script stopped on its first lines."""
    text = SCRIPT.read_text("utf-8-sig")
    lines = text[text.index("function KnownFolder"):text.index("$Fixtures =")]
    lines = lines.replace('[Environment]::GetFolderPath($Name, "DoNotVerify")', f"'{known}'")
    assert f"'{known}'" in lines
    script = tmp_path / "carpetas.ps1"
    script.write_text(f'$ErrorActionPreference = "Stop"\n$CarpetaQa = ""\n{lines}\n"$StartMenu|$Desktop|$QaFolder"\n',
                      "utf-8-sig")
    env = {**os.environ, "USERPROFILE": "C:\\Usuario", "APPDATA": "C:\\Usuario\\Roaming"}
    env.pop("PSMODULEPATH", None)
    run = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                         env=env, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    menu, desktop, qa = run.stdout.strip().split("|")
    if known:
        assert (menu, desktop, qa) == (f"{known}\\Iris OS.lnk", f"{known}\\Iris OS.lnk", f"{known}\\iris-qa")
    else:
        assert menu == "C:\\Usuario\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Iris OS.lnk"
        assert (desktop, qa) == ("C:\\Usuario\\Desktop\\Iris OS.lnk", "C:\\Usuario\\Documents\\iris-qa")


def test_uninstalled_keeping_the_data_lists_what_stays_with_its_size(pc):
    _run(pc, "preparar-datos")
    _data(pc)
    report = _run(pc, "desinstalado")
    assert report["estados"]["Sin restos en el disco"] == "ok"
    assert report["estados"]["Perfil de Iris conservado (datos de prueba idénticos)"] == "ok"
    left = _left(report)
    assert len(left) == 6 and all(left.values())
    window = next(rest for rest in report["restos"] if rest["que"] == "Datos de la ventana de Iris")
    assert (window["mb"], window["archivos"]) == (3.0, 1) and window["ruta"].endswith("os.iris.desktop")


def test_uninstalled_with_the_box_ticked_reports_every_leftover(pc):
    _run(pc, "preparar-datos")
    _data(pc)
    report = _run(pc, "desinstalado", "-BorreMisDatos")
    assert report["estados"]["Sin restos en el disco"] == "falla"
    assert "Perfil de Iris conservado (datos de prueba idénticos)" not in report["estados"]
    left = _left(report)
    assert left.pop("Datos del motor de IA") is True and len(left) == 5 and not any(left.values())

    shutil.rmtree(pc.iris)
    for base in (pc.local, pc.roaming):
        for name in WINDOWS:
            shutil.rmtree(base / name)
    report = _run(pc, "desinstalado", "-BorreMisDatos")
    assert report["estados"]["Sin restos en el disco"] == "ok" and _left(report) == {"Datos del motor de IA": True}
    assert report["estados"]["Datos de Hermes conservados (datos de prueba idénticos)"] == "ok"


def test_the_installation_and_the_companion_are_always_leftovers(pc, tmp_path):
    outside = _file(tmp_path / "fuera/grande.bin", 5 * 1024 * 1024).parent
    _file(pc.root / "v/abcd1234/algo.txt")
    managed = _file(pc.iris / "companion/app/iris-desktop-companion.exe").parent
    startup = pc.roaming / "Microsoft/Windows/Start Menu/Programs/Startup/IRIS-Desktop-Companion.vbs"
    startup.parent.mkdir(parents=True)
    startup.write_text(f'shell.Run """{managed / "iris-desktop-companion.exe"}""", 0, False\r\n', "utf-8")
    link = pc.root / "enlace"
    made = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
    report = _run(pc, "desinstalado")
    left = _left(report)
    assert left["Instalación"] is False and left["Companion instalado por Iris"] is False
    assert left["Perfil de Iris"] is True
    assert report["estados"]["Sin restos en el disco"] == "falla"
    assert report["estados"]["Inicio automático del Companion eliminado"] == "falla"
    if made.returncode == 0:  # what is behind a link is not counted
        assert next(rest for rest in report["restos"] if rest["que"] == "Instalación")["archivos"] == 1
        os.rmdir(link)


def test_the_copy_for_the_test_machine_is_the_same_script():
    copy = INSTALLER / "qa" / SCRIPT.name
    if not copy.is_file():
        pytest.skip("desktop/installer/qa is a local folder")
    assert copy.read_bytes() == SCRIPT.read_bytes(), f"copy {SCRIPT.name} to {copy.parent}"
