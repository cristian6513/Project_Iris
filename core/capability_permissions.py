"""Local capability policy and Hermes enforcement inventory for IRIS OS.

Every capability is enforced somewhere (``tests/test_capability_enforcement.py``):

- IRIS-side: Core evaluates it where IRIS starts the action (camera, screen, desktop
  actions, background tasks, notices...).
- Engine-side: ``engine_toolsets`` lists the Hermes toolsets the capability governs.
  ``engine_blocks()`` turns them into ``agent.disabled_toolsets`` entries, which
  ``core.hermes_api_tools`` writes into this PC's Hermes profile and verifies before
  every chat turn, automation and background task. Hermes subtracts that list on every
  surface (api_server, Telegram and other gateways, cron, CLI), so «Bloquear» blocks there too.
  Hermes has no "ask before this toolset" setting: such capabilities offer only
  «Permitir» and «Bloquear» (``modes``); Hermes' own approvals (dangerous commands,
  sensitive writes) still apply when they are on.

An ``allow`` decision never starts a sensor and never bypasses Hermes' guards.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC
from pathlib import Path
from typing import Any, Callable, Iterator

from core import permission_recovery
from core.config import get_iris_home
from core.file_lock import interprocess_file_lock
from core.hermes_compatibility import parse_hermes_version
from core.hermes_mcp import list_mcp_catalog
from core.hermes_runtime import resolve_hermes_cli, run_hermes_cli
from core.permission_recovery import DamagedPermissions, PermissionsUnavailable
from core.runtime_descriptor import get_runtime

logger = logging.getLogger("IRIS.permissions")
POLICY_SCHEMA = "iris.capability-policy/v1"
SNAPSHOT_SCHEMA = "iris.capability-center/v1"
ALLOWED_MODES = frozenset({"deny", "ask", "allow"})
MODE_ORDER = ("deny", "ask", "allow")
# Capabilities with nothing that can ask first: the engine's toolset switches (Hermes has no
# "ask before this toolset" setting) and IRIS' own notices (asking would itself be a notice).
NO_ASK_MODES = ("allow", "deny")
# In ``engine_toolsets``: every MCP server configured in the profile or brought by an enabled
# plugin package (the worker lists them).
MCP_ALL_SERVERS = "mcp:*"
# The engine's toolset for Nous' hosted connectors (``manage_connections``). While it is blocked
# the worker also writes ``tools.connectors.enabled: false``, the switch every connector path
# reads; «Permitir» puts back what that write replaced (core/hermes_api_tools_worker.py).
CLOUD_CONNECTORS_TOOLSET = "connections"
# The engine's mouse and keyboard (core.computer_use). It also takes screenshots without asking, so
# «Control del equipo» and both capture rows govern it: «Bloquear» in any of them turns it off.
COMPUTER_USE_TOOLSET = "computer_use"
# Capabilities shown without a selector: nothing in IRIS or the engine can apply a choice.
# Keep this list short and say why in the capability's note.
INFORMATIVE_CAPABILITIES: frozenset[str] = frozenset()
ALLOWED_TRIGGERS = frozenset({"manual", "suggested", "automatic", "system"})
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
_TOOL_ROW = re.compile(
    r"^\s*(?:✓|✗|x|OK)\s+(?P<state>enabled|disabled)\s+"
    r"(?P<name>[A-Za-z0-9_.:-]+)\s*(?P<description>.*)$",
    flags=re.IGNORECASE,
)


CAPABILITY_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "google.read", "category": "data", "category_label": "Datos locales",
        "label": "Correo y Calendario en el chat", "risk": "high", "default_mode": "ask",
        "hermes_tools": [],
        "description": "Consultar las cuentas, los correos y los eventos conectados en Iris desde una conversación.",
        "note": "El contenido seleccionado llega al proveedor de IA del chat. Conectar Google no concede este permiso; no permite enviar correos ni modificar eventos.",
    },
    {
        "id": "camera.capture",
        "category": "sensors",
        "category_label": "Sensores",
        "label": "Cámara",
        "risk": "high",
        "default_mode": "deny",
        "hermes_tools": [],
        "description": "Permite a una superficie local abrir la cámara y producir señales locales.",
        "note": "Permitir no enciende la cámara ni autoriza enviar imágenes al motor de IA.",
    },
    {
        "id": "vision.context",
        "category": "data",
        "category_label": "Datos locales",
        "label": "Contexto perceptivo",
        "risk": "high",
        "default_mode": "deny",
        "hermes_tools": [],
        "description": "Usar una señal emocional resumida para adaptar la siguiente respuesta.",
        "note": (
            "No envía vídeo, pero el resumen puede llegar al proveedor "
            "cuando el usuario conversa."
        ),
    },
    {
        "id": "vision.snapshot",
        "category": "sensors",
        "category_label": "Sensores",
        "label": "Fotos a petición",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Cuando le pides a Iris que mire algo, toma una foto de la cámara y la envía a tu modelo de visión."
        ),
        "note": (
            "Una foto por cada petición tuya, con el destino a la vista. No permite fotos periódicas ni en "
            "segundo plano; la cámara local y el contexto perceptivo no la autorizan."
        ),
    },
    {
        "id": "vision.ai_request",
        "category": "sensors",
        "category_label": "Sensores",
        "label": "Fotos que Iris decide pedir",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Iris puede pedir una foto de la cámara cuando considere que la necesita para responderte, "
            "en una conversación que empezaste en este equipo."
        ),
        "note": (
            "Preguntar: Iris OS te avisa antes de cada foto. Permitir: la toma sin preguntarte si la cámara "
            "ya está encendida; si está apagada, siempre hace falta tu clic. Verás un aviso cada vez. "
            "Una foto por turno; nunca desde Telegram ni automatizaciones. Bloquear «Fotos a petición» "
            "también la bloquea."
        ),
    },
    {
        "id": "microphone.capture",
        "category": "sensors",
        "category_label": "Sensores",
        "label": "Micrófono",
        "risk": "high",
        "default_mode": "deny",
        "hermes_tools": ["stt"],
        "description": "Autoriza solicitudes locales de captura de voz o wake word.",
        "note": "La voz del motor de IA sigue apagada hasta que la actives.",
    },
    {
        "id": "files.read",
        "category": "data",
        "category_label": "Datos locales",
        "label": "Leer archivos",
        "risk": "medium",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": ["file"],
        "engine_toolsets": ["file"],
        "description": "El motor de IA lee y busca archivos de tu equipo con sus herramientas de archivos.",
        "note": (
            "Bloquear apaga esas herramientas también para escribir: el motor de IA no separa leer de "
            "escribir. También para las acciones de Iris que las usan: fotos y capturas que pide, música, "
            "ventanas, apps y tareas en segundo plano. Si «Terminal y código» sigue en Permitir, Iris "
            "todavía puede leer archivos con órdenes de la consola."
        ),
    },
    {
        "id": "files.write",
        "category": "data",
        "category_label": "Datos locales",
        "label": "Modificar archivos",
        "risk": "high",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": ["file"],
        "engine_toolsets": ["file"],
        "description": "El motor de IA crea, edita o borra archivos con sus herramientas de archivos.",
        "note": (
            "Aunque lo permitas, el motor de IA pide permiso antes de escribir en algunos archivos delicados. "
            "Bloquear apaga sus herramientas de archivos, también para leer, y las acciones de Iris que las "
            "usan. Si «Terminal y código» sigue en Permitir, Iris todavía puede crear, cambiar o borrar "
            "archivos con órdenes de la consola: para impedirlo, bloquea también ese permiso."
        ),
    },
    {
        "id": "memory.persist",
        "category": "data",
        "category_label": "Datos locales",
        "label": "Memoria a largo plazo",
        "risk": "medium",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": ["memory"],
        "engine_toolsets": ["memory"],
        "description": "El motor de IA guarda notas sobre ti y tus gustos para recordarlas en otras conversaciones.",
        "note": (
            "Bloquear apaga su herramienta de memoria: no guarda notas nuevas ni cambia las que tiene. "
            "Las notas que ya existen no se borran, y el historial de conversaciones no cambia."
        ),
    },
    {
        "id": "terminal.execute",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Terminal y código",
        "risk": "critical",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": ["terminal", "code_execution"],
        "engine_toolsets": ["terminal", "code_execution"],
        "description": "El motor de IA ejecuta órdenes en la terminal y código en tu equipo.",
        "note": (
            "Aunque lo permitas, el motor de IA revisa las órdenes peligrosas: puede preguntarte o dejarlas "
            "pasar si le parecen seguras, incluso si borran carpetas, y bloquea siempre las más destructivas. "
            "Bloquear apaga la terminal y el código, "
            "y también las acciones de Iris: fotos y capturas que pide, música, ventanas, apps y tareas en "
            "segundo plano, porque las ejecuta con la terminal. Permitida, también sirve para leer y "
            "cambiar archivos, aunque bloquees los permisos de archivos."
        ),
    },
    {
        "id": "automations.run",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Automatizaciones",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "El motor de IA hace la tarea de una automatización que habilitaste cuando se cumple su condición."
        ),
        "note": (
            "Ocurre sin que estés, así que «Preguntar» no puede confirmarse: solo «Permitir» deja ejecutar. "
            "Cada regla conserva sus límites, y los demás permisos de esta página también valen para ella."
        ),
    },
    {
        "id": "screen.snapshot",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Capturas de pantalla a petición",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        # The engine's computer use looks at the screen without asking: blocking captures turns it off.
        "engine_toolsets": [COMPUTER_USE_TOOLSET],
        "description": "Analizar una captura de la ventana o pantalla que elijas para responder a tu pregunta.",
        "note": (
            "Siempre eliges el origen y revisas la imagen antes de enviarla. No autoriza ratón, teclado ni "
            "captura continua. Bloquearlo también apaga «Control del equipo», porque el motor de IA mira la "
            "pantalla sin preguntar cuando usa el ratón y el teclado."
        ),
    },
    {
        "id": "screen.ai_request",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Capturas que Iris decide pedir",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        "engine_toolsets": [COMPUTER_USE_TOOLSET],  # as in «Capturas de pantalla a petición»
        "description": (
            "Iris puede pedirte una captura de pantalla cuando considere que la necesita para responderte, "
            "en una conversación que empezaste en este equipo."
        ),
        "note": (
            "Siempre eliges la ventana o pantalla con un clic: lo exige Windows. Preguntar: revisas la imagen "
            "antes de enviarla. Permitir: se envía sin esa revisión. Verás un aviso cada vez. Una captura por "
            "turno; nunca desde Telegram ni automatizaciones. Bloquear «Capturas de pantalla a petición» "
            "también la bloquea. Bloquear esta también apaga «Control del equipo», porque el motor de IA mira "
            "la pantalla sin preguntar cuando usa el ratón y el teclado."
        ),
    },
    {
        "id": "screen.game_session",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Modo juego: compartir una ventana durante la sesión",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Mantener abierta la ventana que elijas en Companion "
            "y analizar una imagen cuando preguntas o si activas los comentarios automáticos."
        ),
        "note": (
            "Empieza solo al activarlo y elegir una ventana. Se muestra el destino de visión "
            "y se pide confirmación en cada sesión. No graba vídeo ni controla el juego. "
            "El análisis usa imágenes "
            "temporales que se eliminan al terminar o cancelar; el proveedor aplica sus políticas. "
            "Bloquear Capturas de pantalla a petición también detiene este modo."
        ),
    },
    {
        "id": "computer.control",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Control del equipo",
        "risk": "critical",
        "default_mode": "ask",
        "hermes_tools": [COMPUTER_USE_TOOLSET],
        "engine_toolsets": [COMPUTER_USE_TOOLSET],
        "description": "Mover el cursor, escribir o interactuar con aplicaciones visibles.",
        "note": (
            "El ratón y el teclado funcionan con un controlador que viene incluido con IRIS: no se "
            "descarga nada al usarlo. El motor de IA te pregunta antes de cada clic, tecla o texto, y "
            "«Permitir una vez» vale solo para ese paso. Mirar la pantalla o listar ventanas no pregunta: "
            "por eso también se apaga si bloqueas «Capturas de pantalla a petición» o «Capturas que Iris "
            "decide pedir». No se habilita automáticamente para Vision Assistant, y las tareas en segundo "
            "plano nunca lo usan. Bloquearlo apaga el control del equipo del motor de IA y las acciones de "
            "escritorio que Iris decide hacer (teclas multimedia y ventanas)."
        ),
        # Shown when the person picks «Permitir» (face/js/capability_center.js).
        "allow_notice": (
            "Permitir no quita las preguntas: Iris te pregunta antes de cada clic, tecla o texto, y cada "
            "respuesta vale solo para ese paso. Puedes volver a Bloquear cuando quieras."
        ),
    },
    {
        "id": "desktop.media",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Controles multimedia",
        "risk": "low",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Iris puede pulsar las teclas multimedia de Windows: reproducir o pausar, siguiente, "
            "anterior, subir, bajar o silenciar el volumen, en una conversación que empezaste en este equipo."
        ),
        "note": (
            "Es como pulsar esas teclas: las recibe la app que Windows elija, normalmente la que suena. "
            "Preguntar: IRIS OS te pregunta antes. Permitir: lo hace sin preguntar. Verás un aviso cada vez. "
            "Nunca desde Telegram ni automatizaciones. Bloquear «Control del equipo» también la bloquea."
        ),
    },
    {
        "id": "desktop.windows_list",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Ver tus ventanas abiertas",
        "risk": "medium",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Iris puede consultar qué ventanas tienes abiertas: el nombre de cada app y el título de cada "
            "ventana, en una conversación que empezaste en este equipo."
        ),
        "note": (
            "Los títulos llegan al proveedor de IA del chat y pueden decir qué documento, página o correo "
            "tienes abierto; no ve lo que muestran. Las ventanas de IRIS OS, de administrador y de Windows "
            "no aparecen. Verás un aviso cada vez. Bloquear «Control del equipo» también la bloquea."
        ),
    },
    {
        "id": "desktop.windows_arrange",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Minimizar, restaurar o traer ventanas al frente",
        "risk": "medium",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Iris puede minimizar, restaurar o traer al frente una ventana que nombres, en una conversación "
            "que empezaste en este equipo."
        ),
        "note": (
            "No mueve el ratón, no escribe ni lee la ventana. Nunca toca las ventanas de IRIS OS, de "
            "administrador ni de Windows. Preguntar: IRIS OS te pregunta antes. Permitir: lo hace sin preguntar. "
            "Verás un aviso cada vez. Bloquear «Control del equipo» también la bloquea."
        ),
    },
    {
        "id": "desktop.windows_close",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Cerrar ventanas",
        "risk": "high",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Iris puede cerrar una ventana que nombres, como si pulsaras su X, en una conversación que "
            "empezaste en este equipo."
        ),
        "note": (
            "Si hay cambios sin guardar, la app puede preguntarte; si no pregunta, podrían perderse. "
            "Nunca cierra ventanas de IRIS OS, de administrador ni de Windows. Preguntar: IRIS OS te pregunta "
            "antes. Permitir: lo hace sin preguntar. Verás un aviso cada vez. Bloquear «Control del equipo» "
            "también la bloquea."
        ),
    },
    {
        "id": "browser.control",
        "category": "actions",
        "category_label": "Acciones",
        "label": "Navegador del motor de IA",
        "risk": "high",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": ["browser"],
        "engine_toolsets": ["browser"],
        "description": "El motor de IA abre un navegador propio para navegar, hacer clic y escribir en páginas web.",
        "note": (
            "Es un navegador aparte, con sus propias sesiones; no toca el tuyo. Bloquear lo apaga."
        ),
    },
    {
        "id": "network.remote",
        "category": "network",
        "category_label": "Red y servicios",
        "label": "Búsqueda web y servicios en línea",
        "risk": "high",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": ["web", "image_gen", "tts"],
        "engine_toolsets": ["web", "image_gen", "tts", "video_gen", "x_search"],
        "description": (
            "El motor de IA busca en internet, lee páginas y crea imágenes, audio o vídeo con servicios en línea."
        ),
        "note": (
            "Bloquear apaga esas herramientas. No corta tu proveedor de IA: lo que escribes en el chat le sigue "
            "llegando. La terminal y el navegador tienen su propio permiso."
        ),
    },
    {
        "id": "mcp.execute",
        "category": "network",
        "category_label": "Red y servicios",
        "label": "Herramientas MCP",
        "risk": "high",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": [],
        "engine_toolsets": [MCP_ALL_SERVERS],
        "description": "El motor de IA usa las herramientas de los servidores MCP que le añadiste.",
        "note": (
            "Bloquear apaga todos tus servidores MCP en el motor de IA, también los que añadas después "
            "y los que traiga un plugin habilitado. Instalarlos y conectarlos sigue igual."
        ),
    },
    {
        # Owner decision D1 (2026-12-09): allowed only through Permisos, blocked by default.
        "id": "connectors.cloud",
        "category": "network",
        "category_label": "Red y servicios",
        "label": "Conectores en la nube",
        "risk": "high",
        "default_mode": "deny",
        "modes": NO_ASK_MODES,
        "hermes_tools": [CLOUD_CONNECTORS_TOOLSET],
        "engine_toolsets": [CLOUD_CONNECTORS_TOOLSET],
        # What «Permitir» gives today (engine 1.0.0): every tool of every app linked in the Nous
        # account, read and write, through Tool Search and ``manage_connections``. The engine asks
        # nothing before a connector call, so these texts say so (study conectores-nous-todos-20261217).
        "description": (
            "El motor de IA usa apps como Gmail, Google Drive, Notion o Slack a través de la nube de Nous: "
            "puede leer y también enviar, cambiar o borrar."
        ),
        "note": (
            "Bloquear: no puede conectar cuentas ni usar esas apps. Permitir: vinculas tus cuentas en el "
            "portal de Nous, con una cuenta de Nous, y el motor de IA puede leer, enviar, cambiar o borrar en "
            "ellas sin preguntarte antes. Tus datos y los accesos a esas cuentas pasan por Nous, no se quedan "
            "en este equipo. Incluye Gmail y Google Calendar si los vinculas en Nous, aunque «Correo y "
            "Calendario en el chat» esté en Preguntar."
        ),
        # Shown when the person picks «Permitir» (face/js/capability_center.js).
        "allow_notice": (
            "El motor de IA podrá usar las apps que vincules en tu cuenta de Nous: leer, y también enviar, "
            "cambiar o borrar, sin preguntarte antes. Lo que lea en esas apps (un correo, una página) puede "
            "intentar engañarlo para que haga algo que no pediste. Tus datos y los accesos a esas cuentas "
            "pasan por los servidores de Nous, no por IRIS. Puedes volver a Bloquear cuando quieras."
        ),
    },
    {
        "id": "agents.delegate",
        "category": "automation",
        "category_label": "Automatización",
        "label": "Tareas en segundo plano",
        "risk": "high",
        # What happened before this was enforced: tasks started without a dialog.
        "default_mode": "allow",
        "hermes_tools": ["delegation"],
        "engine_toolsets": ["delegation"],
        # Telegram, other gateways and engine cron have nobody here to ask: only «Permitir» delegates there.
        "engine_off_when": ["deny", "ask"],
        "description": (
            "Iris deja un encargo largo trabajando en segundo plano y te avisa al terminar, "
            "en una conversación que empezaste en este equipo."
        ),
        "note": (
            "Preguntar: IRIS OS te pregunta antes de empezar cada tarea; sin una ventana de Iris abierta no "
            "empieza. Permitir: empieza sin preguntar. Bloquear: no empieza ninguna. En Telegram y en las "
            "tareas programadas no hay a quién preguntar: el motor de IA solo crea subagentes allí con Permitir."
        ),
    },
    {
        "id": "notifications.proactive",
        "category": "automation",
        "category_label": "Automatización",
        "label": "Avisos que Iris muestra por su cuenta",
        "risk": "low",
        "default_mode": "allow",
        "modes": NO_ASK_MODES,
        "hermes_tools": [],
        "description": (
            "Recordatorios del calendario y los que le pidas a Iris, avisos de apps, resultados de tareas "
            "programadas, de tareas y de automatizaciones, y avisos de Vision Assistant que aparecen solos."
        ),
        "note": (
            "Bloquear: no aparecen ni se leen solos; esperan en la Bandeja, también los resultados de tareas. "
            "Los avisos de privacidad (cuando Iris usa la cámara, la pantalla o el escritorio) siguen apareciendo."
        ),
    },
    {
        "id": "player.control",
        "category": "automation",
        "category_label": "Automatización",
        "label": "IRIS Player",
        "risk": "low",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": (
            "Controlar reproducción dentro de la biblioteca local elegida por el usuario."
        ),
        "note": "No amplía la carpeta autorizada y evita reintentos automáticos ambiguos.",
    },
    {
        # F09.4: actions that reviewed IRIS OS apps register for Hermes.
        "id": "apps.actions",
        "category": "automation",
        "category_label": "Automatización",
        "label": "Acciones de apps de IRIS OS",
        "risk": "medium",
        "default_mode": "ask",
        "hermes_tools": [],
        "description": "Usar las acciones registradas de las apps incluidas o instaladas explícitamente en Iris Store.",
        "note": "Solo acciones registradas y validadas por Core; cada una se confirma en el equipo si lo pides.",
    },
)

_CAPABILITIES_BY_ID = {item["id"]: item for item in CAPABILITY_DEFINITIONS}
# IRIS checks these where it starts the action, and the engine turns its own toolsets off too.
# Both capture rows: IRIS asks for its own captures; the engine's computer use, which also looks at
# the screen, goes off with either of them.
_ENFORCED_BY_BOTH = frozenset({"computer.control", "agents.delegate", "screen.snapshot", "screen.ai_request"})


def capability_modes(capability_id: str) -> tuple[str, ...]:
    """The modes a capability offers, in display order; none for an informative one."""
    if capability_id in INFORMATIVE_CAPABILITIES:
        return ()
    offered = _CAPABILITIES_BY_ID[capability_id].get("modes") or MODE_ORDER
    return tuple(mode for mode in MODE_ORDER if mode in offered)


def capability_enforcement(capability_id: str) -> str:
    """Where a choice applies: ``iris``, ``engine``, ``both`` or ``info`` (no selector)."""
    if capability_id in INFORMATIVE_CAPABILITIES:
        return "info"
    if capability_id in _ENFORCED_BY_BOTH:
        return "both"
    return "engine" if _CAPABILITIES_BY_ID[capability_id].get("engine_toolsets") else "iris"


def _effective_mode(capability_id: str, mode: str) -> str:
    """``mode`` as this capability can apply it.

    «Preguntar» saved before a capability lost it (IRIS OS 0.9.12 showed it everywhere) is
    read as «Permitir»: that is what the engine really did then, so nothing changes silently.
    """
    modes = capability_modes(capability_id)
    if mode in modes:
        return mode
    if "allow" in modes and mode == "ask":
        return "allow"
    return _CAPABILITIES_BY_ID[capability_id]["default_mode"]


DEFAULT_POLICIES = {item["id"]: item["default_mode"] for item in CAPABILITY_DEFINITIONS}
PRESETS: dict[str, dict[str, str]] = {
    name: {capability: _effective_mode(capability, mode) for capability, mode in policy.items()}
    for name, policy in {
        "strict": {item["id"]: "deny" for item in CAPABILITY_DEFINITIONS},
        "balanced": dict(DEFAULT_POLICIES),
        "collaborative": {
            **DEFAULT_POLICIES,
            "camera.capture": "ask",
            "microphone.capture": "ask",
            "files.read": "allow",
            "browser.control": "allow",
            "notifications.proactive": "allow",
            "player.control": "allow",
        },
    }.items()
}


def _check_mode(capability_id: str, mode: str) -> None:
    if capability_id not in _CAPABILITIES_BY_ID:
        raise ValueError("Capacidad desconocida.")
    if mode not in ALLOWED_MODES:
        raise ValueError("Modo de permiso no válido.")
    modes = capability_modes(capability_id)
    if not modes:
        raise ValueError("Este permiso es informativo: no tiene opciones que elegir.")
    if mode not in modes:
        raise ValueError("Este permiso solo tiene Permitir o Bloquear: no hay forma de preguntarte antes.")


def engine_blocks(store: "CapabilityPermissionStore | None" = None) -> tuple[str, ...]:
    """The engine toolsets Permisos turns off now, sorted (``agent.disabled_toolsets``).

    ``MCP_ALL_SERVERS`` stands for every MCP server of the profile; the worker lists them.
    """
    off: set[str] = set()
    for row in (store or CapabilityPermissionStore()).snapshot()["capabilities"]:
        if row["mode"] in row["engine_off_when"]:
            off.update(row["engine_toolsets"])
    return tuple(sorted(off))


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now(UTC).isoformat()


def _clean_text(value: Any, limit: int = 280) -> str:
    return " ".join(str(value or "").split())[:limit]


def _hermes_version_label(output: Any) -> str:
    text = str(output or "")
    parsed = parse_hermes_version(text)
    if parsed is not None:
        return f"Motor de IA {parsed[0]}.{parsed[1]}.{parsed[2]}"
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return _clean_text(first_line, 96)


class CapabilityPermissionStore:
    """Atomic, bounded and secret-free local permission ledger.

    A file that is damaged or that cannot be read is never taken for an empty one
    (``core.permission_recovery``).
    """

    _protected: set[Path] = set()  # files whose copy this process has already compared once

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (get_iris_home() / "capability_permissions.json")
        self.lock_path = self.path.with_suffix(f"{self.path.suffix}.lock")

    @staticmethod
    def _blank() -> dict[str, Any]:
        return {"schema": POLICY_SCHEMA, "policies": {}, "audit": [], "action_grants": {}}

    @contextmanager
    def _locked(self) -> Iterator[None]:
        try:
            with interprocess_file_lock(self.lock_path):
                yield
        finally:
            permission_recovery.tell(self.path.parent)  # outside the lock: the Bandeja has its own

    def _read_unlocked(self) -> dict[str, Any]:
        """The person's choices. With ``unreadable``, the file could not be read and must not be written."""
        try:
            document = self._valid(permission_recovery.read(self.path))
        except FileNotFoundError:
            saved = permission_recovery.read_copy(self.path)
            return self._blank() if saved is None else self._recover(self._valid(saved), damaged=False)
        except DamagedPermissions:
            saved = permission_recovery.read_copy(self.path)
            return self._recover(None if saved is None else self._valid(saved), damaged=True)
        except OSError:
            saved = permission_recovery.read_copy(self.path)
            return {**(self._cautious() if saved is None else self._valid(saved)), "unreadable": True}
        if self.path not in self._protected:
            self._protected.add(self.path)
            permission_recovery.protect(self.path, document)  # a profile from before the copy existed
        return document

    def _read_for_change(self) -> dict[str, Any]:
        """The choices about to be written again; raises PermissionsUnavailable before losing any."""
        document = self._read_unlocked()
        if document.get("unreadable"):
            raise PermissionsUnavailable()
        return document

    @classmethod
    def _cautious(cls) -> dict[str, Any]:
        """Nothing is known of what the person chose: ask, or block where nothing can ask."""
        now = _now_iso()
        modes = {item["id"]: capability_modes(item["id"]) for item in CAPABILITY_DEFINITIONS}
        return {**cls._blank(), "review": now, "policies": {
            capability_id: {"mode": "ask" if "ask" in offered else "deny", "updated_at": now}
            for capability_id, offered in modes.items() if offered}}

    def _recover(self, saved: dict[str, Any] | None, *, damaged: bool) -> dict[str, Any]:
        document = self._cautious() if saved is None else saved
        try:
            kept = permission_recovery.set_aside(self.path) if damaged else ""
            self._append_audit(document, kind="permissions_recovered", verdict="ask" if saved is None else "copy",
                               detail=kept or "Faltaba el archivo de permisos.")
            self._write_unlocked(document)
        except OSError:
            logger.warning("The permissions could not be recovered yet", exc_info=True)
            permission_recovery.rest(self.path)
            return {**document, "unreadable": True}
        permission_recovery.recovered(self.path, kept=kept, cautious=bool(document.get("review")))
        return document

    @staticmethod
    def _valid(raw: dict[str, Any]) -> dict[str, Any]:
        policies: dict[str, dict[str, str]] = {}
        for capability_id, value in raw["policies"].items():
            if capability_id not in _CAPABILITIES_BY_ID or not isinstance(value, dict):
                continue
            mode = str(value.get("mode") or "").lower()
            if mode not in ALLOWED_MODES:
                continue
            policies[capability_id] = {
                "mode": _effective_mode(capability_id, mode),
                "updated_at": _clean_text(value.get("updated_at"), 64),
            }
        audit: list[dict[str, str]] = []
        rows = raw.get("audit") if isinstance(raw.get("audit"), list) else []
        for row in rows[-160:]:
            if not isinstance(row, dict):
                continue
            audit.append(
                {
                    "at": _clean_text(row.get("at"), 64),
                    "kind": _clean_text(row.get("kind"), 48),
                    "capability": _clean_text(row.get("capability"), 96),
                    "verdict": _clean_text(row.get("verdict"), 32),
                    "detail": _clean_text(row.get("detail"), 240),
                }
            )
        grants = {}
        raw_grants = raw.get("action_grants")
        grant_rows = list(raw_grants.items())[-160:] if isinstance(raw_grants, dict) else []
        for key, row in grant_rows:
            if (isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) and isinstance(row, dict)
                    and row.get("capability") in _CAPABILITIES_BY_ID):
                grants[key] = {name: _clean_text(row.get(name), 160) for name in
                               ("app", "action", "capability", "label", "updated_at")}
        document = {"schema": POLICY_SCHEMA, "policies": policies, "audit": audit, "action_grants": grants}
        if raw.get("review"):  # the cautious values of _cautious(), until the person chooses in Permisos
            document["review"] = _clean_text(raw["review"], 64)
        return document

    def _write_unlocked(self, document: dict[str, Any]) -> None:
        permission_recovery.protect(self.path, document)  # first: a power cut can catch one of the two, not both
        permission_recovery.write(self.path, document)

    @staticmethod
    def _append_audit(
        document: dict[str, Any],
        *,
        kind: str,
        capability: str = "",
        verdict: str = "",
        detail: str = "",
    ) -> None:
        rows = document.setdefault("audit", [])
        rows.append(
            {
                "at": _now_iso(),
                "kind": _clean_text(kind, 48),
                "capability": _clean_text(capability, 96),
                "verdict": _clean_text(verdict, 32),
                "detail": _clean_text(detail, 240),
            }
        )
        document["audit"] = rows[-160:]

    def snapshot(self) -> dict[str, Any]:
        with self._locked():
            document = self._read_unlocked()
        policies = document["policies"]
        capabilities = []
        for definition in CAPABILITY_DEFINITIONS:
            saved = policies.get(definition["id"], {})
            capabilities.append(
                {
                    **definition,
                    "mode": saved.get("mode") or definition["default_mode"],
                    "updated_at": saved.get("updated_at") or "",
                    "modes": list(capability_modes(definition["id"])),
                    "enforcement": capability_enforcement(definition["id"]),
                    "engine_toolsets": list(definition.get("engine_toolsets") or ()),
                    "engine_off_when": list(definition.get("engine_off_when") or ("deny",)),
                }
            )
        counts = {
            mode: sum(1 for row in capabilities if row["mode"] == mode) for mode in ALLOWED_MODES
        }
        return {
            "schema": POLICY_SCHEMA,
            "capabilities": capabilities,
            "counts": counts,
            "audit": list(reversed(document["audit"][-80:])),
            "presets": ["strict", "balanced", "collaborative"],
            "notice": (permission_recovery.UNREADABLE if document.get("unreadable")
                       else permission_recovery.REVIEW if document.get("review") else ""),
            "action_grants": [{"id": key, **row} for key, row in document["action_grants"].items()],
        }

    def action_grants(self, app: str, action: str) -> dict[str, dict]:
        with self._locked():
            rows = self._read_unlocked()["action_grants"]
        return {key: row for key, row in rows.items() if row["app"] == app and row["action"] == action}

    def remember_action(self, key: str, *, app: str, action: str, capability: str,
                        label: str, expected: tuple[str, str]) -> bool:
        """Remember a reviewed operation/scope, never change the global policy."""
        if not re.fullmatch(r"[0-9a-f]{64}", key) or capability not in _CAPABILITIES_BY_ID:
            raise ValueError("Permiso recordado no válido.")
        with self._locked():
            document = self._read_unlocked()
            if document.get("unreadable"):
                return False  # nothing is remembered; the answer of this time stands
            saved = document["policies"].get(capability, {})
            current = (saved.get("mode") or DEFAULT_POLICIES[capability], saved.get("updated_at") or "")
            if current != expected or current[0] != "ask":
                return False
            rows = document["action_grants"]
            rows[key] = {"app": app, "action": action, "capability": capability,
                         "label": _clean_text(label, 160), "updated_at": _now_iso()}
            while len(rows) > 160:
                del rows[next(iter(rows))]
            self._append_audit(document, kind="action_remembered", capability=capability,
                               verdict="allow", detail=f"{app}.{action}")
            self._write_unlocked(document)
        return True

    def forget_action(self, key: str) -> dict:
        with self._locked():
            document = self._read_for_change()
            document["action_grants"].pop(key, None)
            self._write_unlocked(document)
        return self.snapshot()

    def set_mode(self, capability_id: str, mode: str) -> dict[str, Any]:
        capability_id = str(capability_id or "").strip()
        mode = str(mode or "").strip().lower()
        _check_mode(capability_id, mode)
        with self._locked():
            document = self._read_for_change()
            document.pop("review", None)
            previous = (
                document["policies"].get(capability_id, {}).get("mode")
                or DEFAULT_POLICIES[capability_id]
            )
            document["policies"][capability_id] = {"mode": mode, "updated_at": _now_iso()}
            document["action_grants"] = {key: row for key, row in document["action_grants"].items()
                                         if row["capability"] != capability_id}
            self._append_audit(
                document,
                kind="policy_changed",
                capability=capability_id,
                verdict=mode,
                detail=f"{previous} -> {mode}",
            )
            self._write_unlocked(document)
        return self.snapshot()

    def set_section(self, category: str, mode: str) -> dict[str, Any]:
        # A capability without that mode keeps its own choice.
        ids = [row["id"] for row in CAPABILITY_DEFINITIONS
               if row["category"] == category and mode in capability_modes(row["id"])]
        if not ids or mode not in ALLOWED_MODES:
            raise ValueError("Sección o modo de permiso no válido.")
        now = _now_iso()
        with self._locked():
            document = self._read_for_change()
            document.pop("review", None)
            for capability in ids:
                document["policies"][capability] = {"mode": mode, "updated_at": now}
            document["action_grants"] = {key: row for key, row in document["action_grants"].items()
                                         if row["capability"] not in ids}
            self._append_audit(document, kind="section_changed", verdict=mode,
                               detail=f"{category}: {', '.join(ids)}")
            self._write_unlocked(document)
        return self.snapshot()

    def set_mode_if_unchanged(
        self,
        capability_id: str,
        mode: str,
        *,
        expected: tuple[str, str],
        on_commit: Callable[[], None] | None = None,
    ) -> bool:
        """Compare-and-set: write ``mode`` only while the capability is still at
        ``expected`` (its ``(mode, updated_at)``), reading and writing under one
        interprocess lock. ``on_commit`` runs inside that lock after the write.

        An answer given under an older policy never overwrites a newer choice:
        it returns False and changes nothing.
        """
        capability_id = str(capability_id or "").strip()
        mode = str(mode or "").strip().lower()
        _check_mode(capability_id, mode)
        with self._locked():
            document = self._read_unlocked()
            if document.get("unreadable"):
                return False  # nothing is remembered; the answer of this time stands
            saved = document["policies"].get(capability_id, {})
            current = (saved.get("mode") or DEFAULT_POLICIES[capability_id], saved.get("updated_at") or "")
            if current != tuple(expected):
                return False
            document["policies"][capability_id] = {"mode": mode, "updated_at": _now_iso()}
            self._append_audit(
                document,
                kind="policy_changed",
                capability=capability_id,
                verdict=mode,
                detail=f"{current[0]} -> {mode}",
            )
            self._write_unlocked(document)
            if on_commit is not None:
                on_commit()
        return True

    def apply_preset(self, preset: str) -> dict[str, Any]:
        preset = str(preset or "").strip().lower()
        if preset not in PRESETS:
            raise ValueError("Preset de permisos desconocido.")
        now = _now_iso()
        with self._locked():
            document = self._read_for_change()
            document.pop("review", None)
            document["policies"] = {
                capability_id: {"mode": mode, "updated_at": now}
                for capability_id, mode in PRESETS[preset].items()
            }
            document["action_grants"] = {}
            self._append_audit(
                document,
                kind="preset_applied",
                verdict=preset,
                detail="Política completa reemplazada por un preset reversible.",
            )
            self._write_unlocked(document)
        return self.snapshot()

    def record_event(
        self,
        kind: str,
        *,
        capability: str = "",
        verdict: str = "",
        detail: str = "",
    ) -> None:
        with self._locked():
            document = self._read_unlocked()
            if document.get("unreadable"):
                logger.warning("A permission event was not recorded: the file cannot be read now")
                return
            self._append_audit(
                document,
                kind=kind,
                capability=capability,
                verdict=verdict,
                detail=detail,
            )
            self._write_unlocked(document)

    def clear_audit(self) -> dict[str, Any]:
        with self._locked():
            document = self._read_for_change()
            document["audit"] = []
            self._write_unlocked(document)
        return self.snapshot()

    def evaluate(
        self,
        capability_id: str,
        *,
        trigger: str = "manual",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        capability_id = str(capability_id or "").strip()
        trigger = str(trigger or "manual").strip().lower()
        if capability_id not in _CAPABILITIES_BY_ID:
            raise ValueError("Capacidad desconocida.")
        if trigger not in ALLOWED_TRIGGERS:
            raise ValueError("Origen de acción desconocido.")
        row = next(item for item in self.snapshot()["capabilities"] if item["id"] == capability_id)
        mode = row["mode"]
        if mode == "deny":
            verdict = "deny"
        elif mode == "ask" and not confirmed:
            verdict = "ask"
        else:
            verdict = "allow"
        return {
            "capability": capability_id,
            "mode": mode,
            "updated_at": row.get("updated_at", ""),
            "trigger": trigger,
            "verdict": verdict,
            "requires_confirmation": verdict == "ask",
            "sensor_activation": False,
            "bypasses_hermes_approvals": False,
        }


def parse_hermes_tools(output: str) -> list[dict[str, Any]]:
    """Parse the stable human CLI list without reading Hermes config internals."""
    source = "builtin"
    rows: list[dict[str, Any]] = []
    for raw in str(output or "").splitlines():
        line = raw.strip()
        lower = line.lower()
        if lower.startswith("built-in toolsets"):
            source = "builtin"
            continue
        if lower.startswith("plugin toolsets"):
            source = "plugin"
            continue
        if lower.startswith("mcp tools"):
            source = "mcp"
            continue
        match = _TOOL_ROW.match(raw)
        if not match:
            continue
        description = match.group("description").strip()
        description = re.sub(r"^[^A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+", "", description).strip()
        rows.append(
            {
                "name": match.group("name"),
                "enabled": match.group("state").lower() == "enabled",
                "source": source,
                "platform": "cli",
                "description": _clean_text(description, 180),
            }
        )
    return rows


def parse_egress_status(output: str) -> dict[str, Any]:
    values: dict[str, str] = {}
    for raw in str(output or "").splitlines():
        match = re.match(r"^\s*([A-Za-z][A-Za-z ]+?)\s{2,}(.+?)\s*$", raw)
        if not match:
            continue
        key = re.sub(r"[^a-z0-9]+", "_", match.group(1).strip().lower()).strip("_")
        values[key] = _clean_text(match.group(2), 120)
    enabled = values.get("enabled", "").lower() in {"yes", "true", "enabled", "on"}
    listening = values.get("listening", "").lower() in {"yes", "true", "enabled", "on"}
    return {
        "enabled": enabled,
        "listening": listening,
        "process": values.get("process", "unknown"),
        "binary": values.get("binary", "unknown"),
        "docker_enforce": values.get("docker_enforce", "unknown"),
    }


def _public_mcp_snapshot() -> dict[str, Any]:
    raw = list_mcp_catalog()
    entries = []
    for item in raw.get("catalog") or []:
        if not isinstance(item, dict) or not item.get("installed"):
            continue
        entries.append(
            {
                "name": _clean_text(item.get("name"), 96),
                "enabled": bool(item.get("enabled")),
                "installed": True,
                "transport": _clean_text(item.get("transport"), 32),
                "auth": _clean_text(item.get("auth"), 32),
                "enabled_tools": len(item.get("enabled_tools") or []),
            }
        )
    return {
        "available": bool(raw.get("success")),
        "installed": entries,
        "installed_count": len(entries),
        "enabled_count": sum(1 for item in entries if item["enabled"]),
        "source": _clean_text(raw.get("source_mode"), 48),
    }


def _hermes_version_result() -> dict[str, Any]:
    """The included engine is pinned: its version needs no Hermes process (qa9)."""
    runtime = get_runtime()
    if runtime.packaged and runtime.hermes is not None:
        return {"success": True, "output": f"Hermes Agent v{runtime.hermes.version}"}
    return run_hermes_cli(["--version"], timeout=10)


def capability_center_snapshot(
    hermes_capabilities: dict[str, Any] | None = None,
    *,
    store: CapabilityPermissionStore | None = None,
) -> dict[str, Any]:
    store = store or CapabilityPermissionStore()
    with ThreadPoolExecutor(max_workers=6) as executor:
        tools_future = executor.submit(run_hermes_cli, ["tools", "list"], timeout=18)
        egress_future = executor.submit(run_hermes_cli, ["egress", "status"], timeout=12)
        version_future = executor.submit(_hermes_version_result)
        mcp_future = executor.submit(_public_mcp_snapshot)
        approvals_help_future = executor.submit(
            run_hermes_cli,
            ["approvals", "test", "--help"],
            timeout=10,
        )
        security_help_future = executor.submit(
            run_hermes_cli,
            ["security", "audit", "--help"],
            timeout=10,
        )
        tools_result = tools_future.result()
        egress_result = egress_future.result()
        version_result = version_future.result()
        approvals_help_result = approvals_help_future.result()
        security_help_result = security_help_future.result()
        try:
            mcp = mcp_future.result()
        except Exception as exc:
            mcp = {
                "available": False,
                "installed": [],
                "installed_count": 0,
                "enabled_count": 0,
                "source": "unavailable",
                "error": _clean_text(exc, 240),
            }

    tools = parse_hermes_tools(tools_result.get("output", ""))
    tool_inventory_available = bool(tools_result.get("success") and tools)
    tool_state = {item["name"]: item["enabled"] for item in tools}
    policy = store.snapshot()
    for capability in policy["capabilities"]:
        mapped = capability.get("hermes_tools") or []
        mapped_enabled = sum(1 for name in mapped if tool_state.get(name) is True)
        capability["runtime_enabled"] = (
            None if not mapped or not tool_inventory_available else mapped_enabled > 0
        )
        capability["tool_gate"] = {
            "mapped": len(mapped),
            "enabled": mapped_enabled,
            "status": (
                "local"
                if not mapped
                else "unknown"
                if not tool_inventory_available
                else "active"
                if mapped_enabled == len(mapped)
                else "partial"
                if mapped_enabled
                else "off"
            ),
        }

    cli_path = resolve_hermes_cli()
    version_output = version_result.get("output")
    version_tuple = parse_hermes_version(str(version_output or ""))
    has_pantheon_guards = bool(version_tuple and version_tuple >= (0, 21, 0))
    approvals_available = bool(
        cli_path and has_pantheon_guards and approvals_help_result.get("success")
    )
    security_audit_available = bool(
        cli_path and has_pantheon_guards and security_help_result.get("success")
    )
    caps = hermes_capabilities if isinstance(hermes_capabilities, dict) else {}
    supports = caps.get("supports") if isinstance(caps.get("supports"), dict) else {}
    return {
        "schema": SNAPSHOT_SCHEMA,
        "generated_at": _now_iso(),
        "policy": policy,
        "hermes": {
            "installed": bool(cli_path),
            "version": _hermes_version_label(version_output),
            "reachable": bool(caps.get("reachable")),
            "capabilities_available": bool(caps.get("capabilities_available")),
            "supports": {key: bool(value) for key, value in supports.items()},
            "tools_available": tool_inventory_available,
            "tools_error": _clean_text(
                tools_result.get("error")
                or (
                    "El motor de IA no entregó una lista de herramientas compatible."
                    if tools_result.get("success") and not tools
                    else ""
                ),
                240,
            ),
        },
        "tools": tools,
        "tool_summary": {
            "total": len(tools),
            "enabled": sum(1 for item in tools if item["enabled"]),
            "disabled": sum(1 for item in tools if not item["enabled"]),
        },
        "mcp": mcp,
        "guards": {
            "approvals": {
                "available": approvals_available,
                "mode": "hermes-native",
                "detail": (
                    "Dry-run oficial; nunca ejecuta el comando."
                    if approvals_available
                    else "El motor de IA no responde a la prueba de confirmaciones."
                    if has_pantheon_guards
                    else "Requiere una versión más reciente del motor de IA."
                ),
            },
            "egress": {
                "available": bool(egress_result.get("success")),
                **parse_egress_status(egress_result.get("output", "")),
            },
            "security_audit": {
                "available": security_audit_available,
                "automatic": False,
                "detail": (
                    "Consulta OSV.dev solo cuando el usuario la inicia."
                    if security_audit_available
                    else "El motor de IA no responde a la revisión de dependencias."
                    if has_pantheon_guards
                    else "Requiere una versión más reciente del motor de IA."
                ),
            },
        },
        "invariants": {
            "starts_sensors": False,
            "bypasses_hermes_approvals": False,
            "stores_secrets": False,
            "remote_administration": False,
        },
    }


def set_hermes_tool_enabled(name: str, enabled: bool) -> dict[str, Any]:
    name = str(name or "").strip()
    if not _SAFE_NAME.fullmatch(name):
        raise ValueError("Nombre de tool no válido.")
    inventory_result = run_hermes_cli(["tools", "list", "--platform", "cli"], timeout=18)
    inventory = parse_hermes_tools(inventory_result.get("output", ""))
    current = next((item for item in inventory if item["name"] == name), None)
    if not inventory_result.get("success") or current is None:
        return {
            "success": False,
            "name": name,
            "enabled": bool(enabled),
            "message": "El motor de IA no reconoce esa herramienta en su consola.",
        }
    if current["enabled"] is bool(enabled):
        return {
            "success": True,
            "name": name,
            "enabled": bool(enabled),
            "message": (
                f"{name} ya estaba "
                f"{'habilitado' if enabled else 'deshabilitado'} en la consola del motor de IA."
            ),
        }

    action = "enable" if enabled else "disable"
    result = run_hermes_cli(["tools", action, "--platform", "cli", name], timeout=25)
    verification_result = run_hermes_cli(["tools", "list", "--platform", "cli"], timeout=18)
    verified = next(
        (
            item
            for item in parse_hermes_tools(verification_result.get("output", ""))
            if item["name"] == name
        ),
        None,
    )
    success = bool(
        result.get("success")
        and verification_result.get("success")
        and verified is not None
        and verified["enabled"] is bool(enabled)
    )
    evidence = _clean_text(result.get("error") or result.get("output"), 500)
    if success:
        message = (
            evidence
            or f"{name} quedó {'habilitado' if enabled else 'deshabilitado'} en la consola del motor de IA."
        )
    else:
        message = "El motor de IA no confirmó el estado final de la herramienta."
        if evidence:
            message += f" Respuesta CLI: {evidence}"
    return {
        "success": success,
        "name": name,
        "enabled": bool(enabled),
        "message": message,
    }


def approval_dry_run(command: str) -> dict[str, Any]:
    command = str(command or "").strip()
    if not command or len(command) > 320 or "\n" in command or "\r" in command:
        raise ValueError("Escribe un comando de una sola línea (máximo 320 caracteres).")
    try:
        parts = shlex.split(command, posix=os.name != "nt")
    except ValueError as exc:
        raise ValueError("El comando tiene comillas incompletas.") from exc
    if not parts:
        raise ValueError("Escribe un comando para evaluar.")
    result = run_hermes_cli(["approvals", "test", "--json", "--", *parts], timeout=20)
    if result.get("returncode") not in {0, 2, 3}:
        return {
            "success": False,
            "verdict": "error",
            "detail": _clean_text(result.get("error") or "El motor de IA no pudo evaluar el comando.", 500),
            "rule": "",
            "normalized_variants": [],
        }
    try:
        raw = json.loads(result.get("stdout") or result.get("output") or "{}")
    except json.JSONDecodeError:
        return {
            "success": False,
            "verdict": "error",
            "native_verdict": "",
            "detail": "El motor de IA devolvió un diagnóstico no válido.",
            "rule": "",
            "normalized_variants": [],
        }
    if not isinstance(raw, dict):
        raw = {}
    native_verdict = _clean_text(raw.get("verdict"), 32)
    verdict = {0: "allow", 2: "ask", 3: "deny"}.get(result.get("returncode"), "error")
    variants = (
        raw.get("normalized_variants") if isinstance(raw.get("normalized_variants"), list) else []
    )
    return {
        "success": verdict != "error",
        "verdict": verdict,
        "native_verdict": native_verdict,
        "detail": _clean_text(raw.get("detail"), 500),
        "rule": _clean_text(raw.get("rule"), 160),
        "normalized_variants": [_clean_text(item, 260) for item in variants[:6]],
    }


def test_mcp_server(name: str) -> dict[str, Any]:
    name = str(name or "").strip()
    if not _SAFE_NAME.fullmatch(name):
        raise ValueError("Nombre de servidor MCP no válido.")
    result = run_hermes_cli(["mcp", "test", name], timeout=35)
    message = _clean_text(result.get("output") or result.get("error"), 800)
    lower = message.casefold()
    # Hermes 0.21's mcp test handler currently returns process exit 0 even
    # for unknown servers and connection failures. Require its two positive
    # completion markers instead of trusting only the return code.
    connected = "connected (" in lower and "tools discovered:" in lower
    return {
        "success": bool(result.get("success") and connected),
        "name": name,
        "message": message or "El motor de IA no confirmó la conexión con el servidor MCP.",
    }


def run_security_audit() -> dict[str, Any]:
    result = run_hermes_cli(["security", "audit", "--json"], timeout=120)
    output = result.get("stdout") or result.get("output") or result.get("error") or ""
    try:
        raw = json.loads(output)
    except json.JSONDecodeError:
        raw = {}
    findings = (
        raw.get("findings")
        if isinstance(raw, dict) and isinstance(raw.get("findings"), list)
        else []
    )
    returncode = result.get("returncode")
    completed = bool(
        returncode in {0, 1}
        and isinstance(raw, dict)
        and isinstance(raw.get("total_components_scanned"), int)
        and isinstance(raw.get("finding_count"), int)
    )
    severity_counts = {"low": 0, "moderate": 0, "high": 0, "critical": 0}
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        severity = str(finding.get("severity") or "").strip().lower()
        if severity in severity_counts:
            severity_counts[severity] += 1
    total_components = int(raw.get("total_components_scanned") or 0) if completed else 0
    finding_count = int(raw.get("finding_count") or 0) if completed else 0
    if completed and finding_count:
        breakdown = ", ".join(
            f"{name}: {count}" for name, count in reversed(severity_counts.items()) if count
        )
        detail = (
            f"{total_components} componentes revisados · {finding_count} hallazgos"
            f"{f' ({breakdown})' if breakdown else ''}."
        )
        verdict = "warning"
    elif completed:
        detail = f"{total_components} componentes revisados · sin vulnerabilidades conocidas."
        verdict = "clean"
    else:
        detail = _clean_text(output, 1000) or "La auditoría no pudo completarse."
        verdict = "error"
    return {
        # Hermes returns 1 when a completed audit finds a critical issue. That
        # is a diagnostic result, not a transport failure.
        "success": completed,
        "returncode": returncode,
        "verdict": verdict,
        "detail": detail,
        "summary": {
            "scanned": total_components,
            "total": finding_count,
            **severity_counts,
        },
        "message": detail,
    }


__all__ = [
    "ALLOWED_MODES",
    "CAPABILITY_DEFINITIONS",
    "CapabilityPermissionStore",
    "CLOUD_CONNECTORS_TOOLSET",
    "INFORMATIVE_CAPABILITIES",
    "MCP_ALL_SERVERS",
    "PRESETS",
    "capability_enforcement",
    "capability_modes",
    "engine_blocks",
    "approval_dry_run",
    "capability_center_snapshot",
    "parse_egress_status",
    "parse_hermes_tools",
    "run_security_audit",
    "set_hermes_tool_enabled",
    "test_mcp_server",
]
