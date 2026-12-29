#!/usr/bin/env python3
"""Ask IRIS OS to install one AI skill, or to add one MCP server.

    python install_request.py --skill <id>
    python install_request.py --mcp-file <servidor.json>

``servidor.json``: ``{"name": "notion", "command": "npx", "args": ["-y", "@notionhq/notion-mcp-server"]}``
(and ``env``), or ``{"name": "linear", "url": "https://mcp.linear.app/mcp"}``.

This script installs nothing. IRIS OS downloads it, the engine's scanner reads it, and a Windows
box shows the person its name, its origin and what the scanner found, with «Instalar» and «No».
The script waits for that answer and prints it. Only the person can press the box. Like the other
scripts of this skill it talks only to loopback.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SCHEMA = "iris.install-request/v1"


def _sibling(name: str):
    """A script next to this one, by its exact path (Iris' private Python runs isolated)."""
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"iris_os_skill_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_player = _sibling("control_player")
_iris_port, _read_payload = _player._iris_port, _player._read_payload


def _ask(item: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{_iris_port()}/api/ai-installs",
        data=json.dumps({"schema": SCHEMA, **item}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        # Two and a half minutes to download and scan, two for the person, and the same again to install.
        with urllib.request.urlopen(request, timeout=440) as response:
            body = json.loads(response.read(65_536).decode("utf-8"))
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise RuntimeError("IRIS OS no está disponible en este equipo, así que no se instaló nada.") from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("IRIS OS devolvió una respuesta no válida.") from exc
    if not isinstance(body, dict) or body.get("schema") != SCHEMA:
        raise RuntimeError("Esta versión de IRIS OS no puede instalar habilidades desde el chat.")
    return body


def main() -> int:
    parser = argparse.ArgumentParser(description="Instalar una habilidad de IA o un servidor MCP con IRIS OS")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--skill", help="el identificador de la skill, tal como sale en su catálogo")
    what.add_argument("--mcp-file", type=Path, help="JSON con name y command/args/env, o name y url")
    args = parser.parse_args()
    try:
        body = _ask({"skill": args.skill} if args.skill else {"mcp": _read_payload(args.mcp_file.expanduser())})
    except (RuntimeError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(body, ensure_ascii=False))
    return 0 if body.get("status") in ("installed", "already_installed") else 2


if __name__ == "__main__":
    sys.exit(main())
