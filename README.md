<p align="center">
  <img src="face/public/assets/os/iris-profile-icon-v1.png" width="150" alt="IRIS OS">
</p>

<h1 align="center">IRIS OS</h1>

<p align="center"><strong>Una asistente de IA con presencia propia: habla, recuerda y vive en tu escritorio.</strong></p>

<p align="center">
  <a href="https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.16-beta.qa37"><img alt="Beta publicada 0.9.16" src="https://img.shields.io/badge/beta-0.9.16-ff78cb?style=flat-square"></a>
  <a href="#instalar-en-windows"><img alt="Windows 10 y 11 de 64 bits" src="https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-48cae4?style=flat-square"></a>
  <a href="pyproject.toml"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-48cae4?style=flat-square&amp;logo=python&amp;logoColor=white"></a>
  <a href="scripts/runtime_sources.json"><img alt="Hermes fijado 1.0.0" src="https://img.shields.io/badge/Hermes-1.0.0-9b5de5?style=flat-square"></a>
  <a href="LICENSE"><img alt="Licencia MIT" src="https://img.shields.io/badge/licencia-MIT-5dd39e?style=flat-square"></a>
</p>

IRIS OS es una asistente de IA para Windows con un avatar 3D, una habitación, voz,
memoria y sus propias aplicaciones. La configuración es guiada y puedes elegir el
proveedor de IA. Su motor es [Hermes Agent](https://github.com/NousResearch/hermes-agent),
de Nous Research, y viene incluido.

**Beta publicada: [0.9.16](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.16-beta.qa37)**,
del 27 de diciembre de 2026. El [estado actual](docs/estado-actual.md) separa lo que trae esa
versión, lo que está solo en este código y lo que falta.

Tus ajustes, tu memoria y tus conversaciones se guardan en tu PC. Si usas un
proveedor de IA por internet, lo que le envías sale de tu equipo.

## Qué puedes hacer

| Área | Qué ofrece |
| --- | --- |
| [Conversar](docs/guides/features.md) | Por texto o por voz, con memoria a largo plazo y una personalidad que tú eliges. |
| [Avatar y habitación](docs/guides/room.md) | Iris se mueve, reacciona y descansa. También puedes usar tu propio avatar VRM o MMD (`.vrm`, `.glb`, `.zip`, `.rar` o `.7z`). |
| [Voz](docs/guides/configuration.md) | Voz de Microsoft (Edge TTS) sin clave, y otros motores locales o por internet. La activación por voz empieza apagada. |
| [Aplicaciones](docs/guides/desktop-home.md) | Calendario, Correo, IRIS Player, Theme Studio, Cámara, Notificaciones y más. |
| [Juegos y lectores](docs/guides/iris-store.md#los-juegos-y-lectores-de-iris) | Ajedrez contra Iris, un huerto y una carrera sin fin. Y dos lectores: Word, Excel, PowerPoint y PDF. Funcionan sin internet. |
| [Iris Store](docs/guides/iris-store.md) | Instala apps desde un archivo o una carpeta, y plugins oficiales o verificados del motor de IA. |
| [Conexiones](docs/guides/google-connections.md) | Google y otras cuentas con Nous, o Google directamente en tu PC con solo lectura. |
| [Automatizaciones](docs/guides/automations.md) | Reglas que se ejecutan cuando no estás hablando con Iris, con resultados en la Bandeja. |
| [Permisos](docs/guides/capability-permission-center.md) | Decides qué puede usar Iris: cámara, archivos, internet, ratón y teclado, y más. |
| [Desktop Companion](docs/guides/desktop-companion.md) | Iris en una ventana flotante sobre tu escritorio. Es opcional. |
| [Crear apps](docs/guides/community-apps-python.md) | Un kit para añadir apps con interfaz, widgets, Python y una skill opcional. |

Algunas funciones dependen de tu equipo, de una cuenta o de un servicio externo. Iris
no descarga modelos locales ni instala Ollama o LM Studio sin que lo pidas.

## Instalar en Windows

Necesitas Windows 10 u 11 de 64 bits, internet y una cuenta o clave de un proveedor de
IA (o un modelo local que ya tengas funcionando).

1. Abre la [página de la beta](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.16-beta.qa37)
   y descarga el archivo que termina en `setup.exe`.
2. Ejecútalo. Todavía no lleva firma digital, así que Windows puede mostrar «Windows
   protegió su PC». Comprueba que lo descargaste de esa página y pulsa **Más información ›
   Ejecutar de todas formas**.
3. Abre Iris y sigue el asistente: apariencia, nombre, inteligencia artificial, voz y avatar.

No hace falta instalar Python, Git ni Hermes. Consulta los
[requisitos y la guía completa](docs/guides/getting-started.md); dentro de Iris, el
[Manual](wizard/ui/help.html) explica cada parte.

> IRIS OS es una aplicación de Windows, no un sistema operativo ni una distribución Linux.

## Ejecutar desde el código

Requiere Python 3.11 o superior y [`uv`](https://docs.astral.sh/uv/):

```bash
uv sync
uv run python -m wizard.app
```

El asistente se abre en `http://127.0.0.1:8000/ui/`. Desde allí puedes instalar o
reparar Hermes con su instalador oficial y configurar IRIS. Después:

```bash
uv run python -m core.agent
```

IRIS OS queda en `http://127.0.0.1:8765/face/`. La
[guía de instalación](docs/guides/getting-started.md) explica la alternativa con `venv` y `pip`.

Para generar tu propio instalador Windows x64 usa **[COMPILAR.cmd](COMPILAR.cmd)**. La
[guía de compilación](docs/guides/build-from-source.md) detalla los requisitos y sus límites.

## Arquitectura

```mermaid
flowchart LR
    U[Usuario] --> W[Wizard]
    U --> F[IRIS OS]
    U --> D[Desktop Companion]
    F <-->|WebSocket| C[IRIS Core :8765]
    D <-->|Superficie local| C
    W --> C
    W --> H[Hermes]
    C <-->|Gateway :8642| H
    H --> P[Proveedor + tools]
```

| Componente | Responsabilidad |
| --- | --- |
| `wizard/` | Instalación, reparación y configuración inicial. |
| `core/` | Bridge de Hermes, memoria, voz, API y superficies. |
| `face/` | IRIS OS, avatar, temas y aplicaciones web. |
| `apps/` | Manifiestos, módulos propios y plantillas del kit de apps; exportados a Face. |
| `games/` | Los tres juegos y los dos lectores que vienen con IRIS, como paquetes de Iris Store. |
| `desktop/` | Aplicación principal Windows y su instalador versionado. |
| `companion/` | Ventana flotante opcional basada en Tauri. |

La [documentación de arquitectura](docs/guides/architecture.md) explica puertos,
persistencia, flujos de conversación y límites de confianza.

## Compatibilidad

| Componente | Política actual |
| --- | --- |
| Python | 3.11 o superior; declarado para 3.11–3.13. |
| Hermes del paquete Windows | `1.0.0` fijado por revisión, con cuatro parches revisados, el plugin oficial `google` (Gemini con clave de API) y Python privado `3.14.8`; Iris usa Python privado `3.11.16`. |
| Hermes externo en desarrollo | Compatibilidad base mínima `0.19.0`, con capacidades negociadas; no garantiza los contratos avanzados de cualquier versión. |
| Instalador de Iris | Windows 10/11 **x64**, en beta y sin firma digital. No hay versión ARM64. |
| Linux/WSL2 y macOS | Solo desarrollo desde el código. No hay instalador. |
| GPU | Opcional; sin aceleración se recomienda proveedor remoto o un modelo acorde al equipo. |
| Companion | Paquete actual para Windows x64. |

Consulta la
[matriz oficial de Hermes](https://hermes-agent.nousresearch.com/docs/getting-started/installation)
antes de preparar una distribución.

## Documentación

| Tema | Guía |
| --- | --- |
| Consultar la ayuda de Iris | [Manual integrado](wizard/ui/help.html) |
| Instalar, reparar o arrancar | [Instalación y primeros pasos](docs/guides/getting-started.md) |
| Proveedores, modelos, voz e identidad | [Configuración](docs/guides/configuration.md) |
| Inventario de capacidades | [Funcionalidades](docs/guides/features.md) |
| Qué versión hay y qué falta | [Estado actual](docs/estado-actual.md) |
| Modelos, reglas y cuentas conectadas | [Modelos](docs/guides/models.md), [Automatizaciones](docs/guides/automations.md), [Conexiones](docs/guides/google-connections.md) y [Calendario](docs/guides/calendar.md) |
| Perfiles y sesiones | [Perfiles y sesiones](docs/guides/continuity-center.md) |
| Qué puede usar Iris | [Permisos](docs/guides/capability-permission-center.md) |
| Instalar apps y plugins | [Iris Store](docs/guides/iris-store.md) |
| Componentes y flujos | [Arquitectura](docs/guides/architecture.md) |
| Micrófono, cámara, claves y LAN | [Privacidad y seguridad](docs/guides/privacy-security.md) |
| Ventana flotante | [Desktop Companion](docs/guides/desktop-companion.md) |
| Música local y control mediante Hermes | [IRIS Player](docs/guides/iris-player.md) |
| Pruebas, repositorio y releases | [Desarrollo y publicación](docs/guides/development.md) |
| Crear un instalador personal desde el código | [Compilar Iris](docs/guides/build-from-source.md) |
| Copias del producto, kit de apps y kit de transiciones | [Repositorios de publicación](docs/guides/publication-repositories.md) |
| Alice, IRIS e influencias | [Historia e inspiración](docs/guides/project-history.md) |
| Arte de terceros y sus licencias | [Recursos artísticos](docs/guides/art-credits.md) |

El [índice de documentación](docs/README.md) también enlaza el documento
maestro, auditorías, investigación y planes técnicos.

## Pruebas

IRIS OS está en beta. El [estado actual](docs/estado-actual.md) dice qué se comprobó en la
versión publicada y qué falta por probar con cuentas, micrófonos y equipos reales.

Para ejecutar las pruebas:

```bash
uv sync --extra dev
uv run pytest -q
node --test tests/js/*.test.mjs apps/*/tests/*.test.mjs
```

Consulta [Desarrollo y publicación](docs/guides/development.md) para pruebas del
Companion, `IRIS_WEB_ASSETS_ROOT`, política de archivos y checklist de release.

## Historia del nombre

**Alice** fue el nombre provisional del asistente original. Al crecer hacia un
sistema con identidad, escritorio y varias superficies, el proyecto adoptó
IRIS. El comando `alice` permanece temporalmente como alias de compatibilidad,
no como identidad vigente.

La IA/NPC **I.R.I.S.** de Lahai-Roi en *Wuthering Waves* fue una referencia
creativa posterior para la idea de una inteligencia visible dentro de un
entorno. IRIS OS tiene su propio nombre, historia, personalidad e interfaz, y no está
afiliado con Kuro Games. Más detalles en la
[historia completa](docs/guides/project-history.md).

El nombre también tiene un significado propio: el iris como visión y
percepción, y la Iris mitológica como puente entre mundos.

## Contribuir

Los cambios deben ser enfocados, incluir pruebas pertinentes y mantener
actualizada la documentación. No confirmes credenciales, modelos descargados,
avatares (salvo el de IRIS, ya incluido), archivos de Blender ni salidas de compilación.

Consulta la [guía de desarrollo](docs/guides/development.md) y el
[documento maestro](docs/iris_os_master.md) antes de modificar contratos
centrales.

## Licencia

El código propio de IRIS OS se distribuye bajo la [licencia MIT](LICENSE).
El avatar de IRIS (`face/animations/iris.vrm`) tiene su propia licencia y no es
MIT: [LICENSE-IRIS-VRM.txt](face/animations/LICENSE-IRIS-VRM.txt). Los recursos artísticos
que vienen de terceros, como la silla gamer, están en
[Recursos artísticos](docs/guides/art-credits.md).
Dependencias, fuentes, modelos, avatares y animaciones de terceros conservan sus
licencias respectivas. Las referencias a otros proyectos describen inspiración
o dependencias y no implican afiliación ni aprobación.
