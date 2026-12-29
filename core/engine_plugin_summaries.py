"""What each plugin of the engine's catalog is for, in Spanish, for its card in Iris Store.

The catalog is written in technical English. These lines are ours: one or two sentences with what the
plugin does and, when it matters to the person, what it needs or where their data goes. The card keeps
the original text under «Descripción original». A plugin that is not here shows the original alone.
"""

from __future__ import annotations

SUMMARIES: dict[str, str] = {
    "accent-picker": "Un selector para probar colores en vivo en la app de escritorio del motor de IA.",
    "adaption": "Prepara, traduce y amplía conjuntos de datos y entrena modelos con el servicio Adaption. Todo pasa por sus "
                "servidores y usa tu cuenta.",
    "advanced-delegation": "Dos formas más de repartir trabajo entre ayudantes de la IA: elegir un modelo distinto para cada "
                           "uno, o usar uno de tus perfiles del motor de IA.",
    "agent-importers": "Trae a tu motor de IA la configuración de otros asistentes, como Claude Code, Codex, Cursor u "
                       "OpenClaw. Antes de aplicar nada enseña los cambios y pregunta.",
    "apify": "Recoge información de redes sociales, Google Maps, buscadores y páginas web con las herramientas de Apify.",
    "blender": "Permite que la IA trabaje en Blender, el programa de 3D. Ejecuta código dentro de Blender con tus mismos "
               "permisos; necesita Git y uv.",
    "camofox": "Navega por internet con Camofox, un navegador basado en Firefox que instalas tú y que evita que las páginas "
               "detecten que es automático.",
    "claude-subscription-directsdk": "Usa tu suscripción de Claude Pro o Max como IA, por medio de Claude Code. Es "
                                     "experimental y gasta el cupo de esa suscripción.",
    "coreweave": "Usa los modelos de IA de CoreWeave. Tus mensajes se envían a su servicio con tu clave.",
    "cua-spaces": "Hace que la IA use la terminal, los archivos y el código en un equipo aislado que puedes ver en vivo, en "
                  "esta computadora o en la nube de Cua.",
    "elevenlabs-music": "Crea canciones con ElevenLabs: describes la canción o pegas la letra, y también puede alargarla, "
                        "corregir una parte o separar las voces. Usa tu clave de ElevenLabs.",
    "elevenlabs-sound-effects": "Crea efectos de sonido a partir de una descripción, de medio segundo a 30 segundos. Usa tu "
                                "clave de ElevenLabs.",
    "feishu": "Habla con tu IA desde Feishu o Lark, la mensajería para empresas, y le deja leer y responder comentarios de "
              "sus documentos.",
    "google": "Usa los modelos Gemini de Google, con tu plan Google AI Ultra o con una clave de Gemini.",
    "hermes-memory-wiki": "Ordena en páginas y diarios lo que has hablado con la IA y permite revisar lo que recuerda, desde "
                          "el panel del motor de IA.",
    "hermes-mobile-app-connector": "Conecta las apps de móvil del motor de IA: avisos en el teléfono y, si lo permites, su "
                                   "calendario, recordatorios, contactos o ubicación.",
    "hermes-security": "Revisa la seguridad del código de un proyecto de este equipo y entrega un informe con las pruebas de "
                       "lo que encontró.",
    "homeassistant": "Conecta Home Assistant: la IA puede consultar y manejar los dispositivos de tu casa, y recibir sus avisos.",
    "langfuse": "Registra en tu cuenta de Langfuse lo que hace la IA: respuestas, coste y herramientas usadas. De fábrica no "
                "envía el contenido de las conversaciones.",
    "mcp-serve": "Permite que otros programas de IA, como Claude Desktop o Cursor, lean tus conversaciones de mensajería, "
                 "envíen mensajes y respondan a sus permisos.",
    "meshy": "Crea modelos 3D a partir de texto o imágenes con Meshy, con texturas, animación y preparación para imprimir en "
             "3D. Gasta créditos de tu cuenta y pregunta antes.",
    "nvidia-app": "Maneja la app de NVIDIA: capturas, controladores, ajustes de tus juegos y abrirlos. Necesita NVIDIA App 11 "
                  "o posterior; nada sale de este equipo.",
    "nvidia-broadcast": "Maneja NVIDIA Broadcast: efectos de cámara, micrófono y altavoces. Necesita NVIDIA Broadcast 2.3 o "
                        "posterior; nada sale de este equipo.",
    "nvidia-compass": "Busca problemas que se repiten en tus conversaciones con la IA y escribe un informe en este equipo. "
                      "Para analizarlas las envía al modelo que tengas configurado.",
    "nvidia-nvflare": "Guías para que la IA prepare y revise entrenamientos de modelos repartidos entre varios equipos con "
                      "NVIDIA FLARE.",
    "nvidia-switchyard": "Prueba cada mensaje en un modelo de tu equipo y usa uno de la nube solo cuando hace falta. Es una "
                         "versión de prueba.",
    "obsidian": "Enseña a la IA a trabajar con Obsidian y sus notas. Puede leer, escribir, mover y borrar notas de tu bóveda.",
    "openshell": "Ejecuta la IA en un espacio protegido de NVIDIA: tú decides qué archivos y páginas puede usar, y no llega a "
                 "ver tus claves.",
    "pay": "Paga servicios de internet por cada uso, con dinero digital de tu cuenta de Pay. Los límites de gasto los pones tú.",
    "pay-cli": "Paga servicios de internet por cada uso, con dinero digital de una cartera guardada en este equipo. Necesita "
               "el programa Pay.",
    "qqbot": "Habla con tu IA desde QQ, la mensajería de Tencent. Los mensajes pasan por los servidores de Tencent.",
    "rea": "Analiza programas por dentro para entender cómo funcionan. Algunas de sus herramientas abren programas o cambian "
           "archivos y dispositivos conectados.",
    "reka-provider": "Usa los modelos de IA de Reka. Tus mensajes se envían a su servicio con tu clave.",
    "snyk": "Busca fallos de seguridad en código, dependencias y contenedores con Snyk. Necesita Node.js y una cuenta "
            "gratuita de Snyk.",
    "spotify": "Maneja Spotify: reproducir, buscar, cola, listas y biblioteca. Para controlar la música hace falta Spotify "
               "Premium.",
    "stream-platform": "Habla con tu IA desde un anillo de voz Stream. Las respuestas quedan como notas en la app de Stream.",
    "tavily-plugin": "Busca en internet y lee páginas con Tavily. Tus búsquedas se envían a su servicio con tu clave.",
    "teams-pipeline": "Resume las reuniones de Microsoft Teams a partir de su transcripción y envía el resumen a Teams.",
    "tinyfish": "Busca en internet y, si una página pide pulsar botones o iniciar sesión, lo hace en un navegador remoto. Los "
                "usos avanzados gastan créditos de TinyFish.",
    "together": "Usa los modelos de IA de Together AI. Tus mensajes se envían a su servicio con tu clave.",
    "touchdesigner": "Permite que la IA trabaje en una sesión abierta de TouchDesigner, el programa de efectos visuales.",
    "tripo": "Crea modelos 3D a partir de texto o imágenes con Tripo, con texturas, esqueleto y animación, y los descarga en "
             "los formatos habituales.",
    "weixin": "Habla con tu IA desde WeChat. Los mensajes pasan por los servidores de Tencent.",
    "xchat": "Habla con tu IA por los mensajes privados cifrados de X, con la cuenta de X que conectes.",
}
