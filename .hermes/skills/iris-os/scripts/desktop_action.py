#!/usr/bin/env python3
"""Ask the local IRIS Core for one desktop action in this turn.

    python desktop_action.py --turn <código> --action media.play_pause
    python desktop_action.py --turn <código> --action media.volume_down --steps 3
    python desktop_action.py --turn <código> --action windows.list
    python desktop_action.py --turn <código> --action windows.minimize --window <id de windows.list>
    python desktop_action.py --turn <código> --action windows.focus --app brave --title "YouTube Music"

Only valid with the one-time code IRIS OS offered in this turn, at the end of the
user's message (``[IRIS OS · códigos de este mensaje…]``). Core checks the code,
the permissions and, under «Preguntar», the person's answer, then presses the
media key or acts on the window and says what happened. Like visual_request.py,
it talks only to loopback and prints only what IRIS OS answered.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_TURN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
ACTIONS = (
    "media.play_pause", "media.next", "media.previous", "media.volume_up", "media.volume_down",
    "media.mute", "windows.list", "windows.minimize", "windows.restore", "windows.focus",
    "windows.close",
)


def _sibling(name: str):
    """A script next to this one, by its exact path (Iris' private Python runs isolated)."""
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"iris_os_skill_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_iris_port = _sibling("control_player")._iris_port


def _ask(payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{_iris_port()}/api/desktop-actions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        # The person may take up to a minute to answer IRIS OS' dialog.
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read(262_144).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read(16_384).decode("utf-8")).get("detail")
        except Exception:
            detail = None
        if isinstance(detail, list):  # FastAPI's field errors: say which field, not the raw list
            detail = "La solicitud no es válida: revisa --action, --window, --app, --title y --steps."
        raise RuntimeError(str(detail or f"IRIS OS rechazó la solicitud ({exc.code}).")) from exc
    except (OSError, TimeoutError, urllib.error.URLError) as exc:
        raise RuntimeError("IRIS Core no está disponible en este equipo.") from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("IRIS Core devolvió una respuesta no válida.") from exc
    if not isinstance(body, dict) or body.get("schema") != "iris.desktop-result/v1":
        raise RuntimeError("IRIS Core devolvió un contrato no compatible.")
    return body


def main() -> int:
    parser = argparse.ArgumentParser(description="Pedir una acción de escritorio a IRIS OS en este turno")
    parser.add_argument("--turn", required=True, help="el código de turno que IRIS OS ofreció")
    parser.add_argument("--action", required=True, choices=ACTIONS)
    parser.add_argument("--window", help="el id de una ventana que devolvió windows.list")
    parser.add_argument("--app", help="el nombre de programa de la ventana (como lo da windows.list)")
    parser.add_argument("--title", help="parte del título de la ventana")
    parser.add_argument("--steps", type=int, help="pasos de volumen, de 1 a 10")
    args = parser.parse_args()
    try:
        if not _TURN.fullmatch(args.turn):
            raise RuntimeError(
                "El código de turno no es válido: usa el que trae el mensaje actual del usuario al "
                "final, en el aviso «[IRIS OS · códigos de este mensaje…]». Si no trae ninguno, no "
                "uses acciones de escritorio en este turno.")
        payload: dict[str, Any] = {"schema": "iris.desktop-action/v1", "turn": args.turn, "action": args.action}
        for name in ("window", "app", "title", "steps"):
            value = getattr(args, name)
            if value is not None:
                payload[name] = value
        body = _ask(payload)
    except RuntimeError as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(body, ensure_ascii=False))
    return 0 if body.get("status") == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
