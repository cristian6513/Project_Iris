# Instalación y primeros pasos

[← Índice de documentación](../README.md)

Esta guía tiene dos partes: **instalar IRIS OS en Windows**, para usarla, y
**ejecutarla desde el código**, para desarrollarla. Qué trae la versión publicada
está en [Estado actual](../estado-actual.md).

## Requisitos

IRIS OS se instala en Windows 10 u 11 de 64 bits. Estos números son **estimaciones**:
IRIS todavía no se ha medido en un equipo de gama baja.

| Componente | Mínimo (estimado) | Recomendado (estimado) |
| --- | --- | --- |
| Windows | Windows 10 de 64 bits | Windows 11 |
| Procesador | Intel i5 de 8.ª generación o Ryzen 3 3000 | Intel i5 de 11.ª generación o Ryzen 5 5000 |
| Memoria RAM | 8 GB | 12 GB |
| Gráficos | Intel UHD 630 o Radeon Vega 8, con DirectX 11 | GTX 1650 o RX 6500 XT |
| Disco | 3 GB libres; 4 GB para actualizar | 5 GB libres en un SSD |
| Internet | Necesario para la IA y las voces en línea | Lo mismo |

Las voces y los modelos de IA que funcionan en tu propio equipo piden bastante más.

## Instalar en Windows

1. Descarga el instalador (`.exe`) desde la beta que enlaza
   [Estado actual](../estado-actual.md).
2. Ábrelo. La beta no tiene firma digital, así que Windows puede mostrar un aviso de
   SmartScreen. Continúa solo si lo descargaste de ahí.
3. Elige la carpeta y si quieres un acceso en el escritorio. Se instala solo para tu usuario,
   sin permisos de administrador.
4. Abre IRIS OS. La configuración te guía en cinco pasos. Si dejas la IA para después, dentro de
   IRIS verás el botón **Configura tu IA**.

No necesitas instalar Python, Git ni otro motor de IA. Si a Windows le falta WebView2, un
componente gratuito de Microsoft, el instalador te lo dice y te ofrece la página oficial.

**Lo único que necesitas tener es una cuenta o una clave de un proveedor de IA**, como
Nous Portal, OpenRouter, ChatGPT o Grok, o un modelo que ya funcione en tu equipo. Nous Portal
y OpenRouter tienen modelos gratuitos, con límites y una lista que cambia.

## Actualizar

IRIS avisa cuando hay una beta nueva y la instala solo si lo aceptas. También puedes ejecutar
el instalador nuevo encima. Tu perfil se conserva en los dos casos.

## Desinstalar

1. En Windows abre **Configuración › Aplicaciones › Aplicaciones instaladas**, busca **Iris OS** y
   elige **Desinstalar**.
2. En la página **Tus datos** decide si marcas la casilla para borrar también tus datos. Viene
   sin marcar. Si la marcas, el desinstalador te enseña lo que va a borrar y pide confirmarlo.

| Qué | Sin marcar la casilla | Con la casilla marcada |
| --- | --- | --- |
| IRIS OS, sus versiones, el Companion que instaló y los accesos | Se borran | Se borran |
| Tu perfil, en la carpeta `.iris` de tu usuario | Se queda | Se borra |
| Datos de las ventanas: `os.iris.desktop` y `os.iris.desktop-companion`, en `%LOCALAPPDATA%` y `%APPDATA%` | Se quedan | Se borran |
| Datos del motor de IA, en `%LOCALAPPDATA%\hermes` | Se quedan | Se quedan, porque otros programas pueden usarlos |

La casilla se llama «Borrar también mi perfil de Iris y los datos de sus ventanas». En la 0.9.13 y
anteriores solo borraba el perfil.

## Ejecutar desde el código

Necesitas:

- Python 3.11 o superior.
- Windows 10/11, Linux/WSL2 o macOS con Apple Silicon.
- Conexión a internet para instalar el motor (Hermes Agent) o usar proveedores remotos.
- Git cuando la plataforma o el flujo de instalación lo requiera.
- GPU opcional. Un proveedor remoto sigue siendo válido en equipos modestos.

Con un Hermes instalado aparte, IRIS acepta desde la versión `0.19.0` y comprueba en
ejecución qué puede hacer. El paquete de Windows fija su propia versión, indicada en
[Estado actual](../estado-actual.md); sus funciones avanzadas no se dan por compatibles con
cualquier motor que supere ese mínimo.

### Instalar las dependencias

La opción recomendada usa [`uv`](https://docs.astral.sh/uv/):

```bash
uv sync
uv run python -m wizard.app
```

El wizard se abre en:

```text
http://127.0.0.1:8000/ui/
```

También puedes usar un entorno virtual:

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python -m wizard.app
```

Linux o macOS:

```bash
source .venv/bin/activate
python -m pip install -e .
python -m wizard.app
```

## El asistente de configuración

Un perfil sin configurar abre primero **Apariencia**, antes de la bienvenida: Cyber, Sakura, Hacker o Classic. La elección
cambia los colores al momento y se guarda. Una configuración existente conserva
su edición. Después, **Configurar IRIS** recorre cinco pasos:

1. **Tu asistente:** nombre y base; personalidad e importación son opcionales.
2. **Inteligencia artificial:** proveedor, sesión o clave y modelo. El equipo
   se comprueba automáticamente; mensajería y diagnóstico se despliegan si hacen falta.
3. **Voz:** motor y voz, con su credencial en el mismo lugar. Escuchar una prueba,
   instalar un extra o clonar requieren pulsar su acción; no se ejecutan al elegir.
4. **Avatar:** IRIS (incluida) o el tuyo (`.vrm`, `.glb`, `.zip`, `.rar` o `.7z`). Recursos y animaciones quedan como opciones.
5. **Resumen y abrir:** confirma el guardado real y el estado de la IA; ofrece
   corregir cada sección y, por separado, Desktop Companion opcional.

**Cambiar una configuración** abre directamente Apariencia, Asistente, IA, Voz o Avatar.
**Diagnóstico y reparación** abre IA con sus detalles; entrar no inicia ni
reinicia el motor. La activación por voz se configura desde IRIS OS y una
configuración existente se conserva.

Arriba del asistente puedes cambiar el **Tamaño del texto**: Normal, Grande o Muy grande.

### Desde el código

| Estado detectado | Comportamiento esperado |
| --- | --- |
| Hermes no existe | Ofrece el instalador oficial y verifica el launcher al terminar. |
| Hermes funciona y está configurado | Permite un recorrido rápido sin reescribir credenciales. |
| Hermes funciona pero falta proveedor/modelo | Conserva la instalación y completa la configuración. |
| Launcher o runtime incompletos | Ofrece diagnóstico y reparación con el instalador oficial. |
| Plataforma no compatible | Explica el bloqueo; no promete una instalación que no puede completar. |

La reparación debe conservar la información administrada de Hermes. Aun así,
conviene respaldar configuraciones personalizadas antes de reparar un runtime
que ya fue modificado manualmente.

### Versión instalada de Iris

La tabla anterior describe la ejecución desde el código, que trabaja con un
Hermes instalado aparte. La versión instalada ya incluye Hermes Agent y sus
dependencias esenciales, así que el asistente no instala ni actualiza otro
Hermes, no comprueba Python, Git ni uv y no crea un arranque automático externo:

| Estado detectado | Comportamiento esperado |
| --- | --- |
| Motor incluido sin proveedor | **Configurar proveedor de IA**; no se instala nada. |
| Motor incluido configurado y detenido | **Iniciar IRIS** con la configuración guardada, o cambiar de proveedor. |
| Motor incluido activo | Continuar a voz y avatar, o cambiar de proveedor. |
| Motor incluido ausente o dañado | Indica que hay que reparar o reinstalar Iris. Mientras tanto se puede configurar voz y avatar. |

El proveedor se guarda antes de ofrecer el arranque del motor. Mensajería es opcional. El
resumen final comprueba de verdad el proveedor: no se conforma con que exista un archivo guardado.

Antes de iniciar o reiniciar el motor por primera vez (desde Inteligencia artificial,
Canales o «Abrir IRIS OS»), el asistente pide aceptar el aviso de seguridad de
IRIS (que integra Hermes Agent); la respuesta se guarda en el perfil y no se vuelve a preguntar. Sin
ella, Iris Desktop no inicia el motor y abre Configuración. Las
licencias de los componentes incluidos están en **Licencias**, en la cabecera
del asistente (ver [Licencias de terceros](licenses.md)).

## Iniciar el asistente y abrir el escritorio

**Iniciar IRIS** activa el servicio de IA con el
proveedor guardado. Cuando está activo, el control pasa a **Reiniciar IRIS**:
aplica cambios del proveedor o de la mensajería sin cerrar tus ventanas, pero
puede interrumpir una respuesta en curso. **Abrir IRIS OS** abre el escritorio;
no es el nombre del reinicio del servicio.

La atribución del motor se consulta en **Ajustes → Sistema → Acerca de IRIS OS**
y las licencias completas en la cabecera del asistente. Los diagnósticos,
comandos y rutas conservan el nombre técnico Hermes. La frase nativa
**Hey Hermes** tampoco cambia.

## Elegir proveedor

El asistente muestra primero **Nous Portal**, **OpenRouter**, **ChatGPT**
y **Grok**. Nous Portal y OpenRouter llevan la etiqueta **Tiene modelos
gratuitos**: tienen límites y la lista cambia. ChatGPT requiere acceso a Codex
en la cuenta. Cada proveedor indica qué acceso admite.

Los pasos son cuatro y una barra te dice siempre cuál falta: conecta tu cuenta
(o pega tu clave), elige un modelo, pulsa **Guardar proveedor** y pulsa
**Iniciar IRIS**. **Solo gratuitos** deja en la lista los modelos sin costo.

En **Más proveedores** puedes elegir otra ruta. **Cargar
modelos** consulta el catálogo. **Probar respuesta**, tras guardar el proveedor
principal, envía una frase de prueba y puede usar parte de tu cuota.

El wizard distingue tres familias:

1. **Proveedor remoto con API key.** Recomendado cuando el equipo tiene poca
   RAM o no dispone de aceleración local.
2. **OAuth gestionado por Hermes.** Solo aparece como utilizable cuando Hermes
   dispone del adaptador correspondiente. La sesión pertenece a Hermes.
3. **Proveedor local.** Ollama o LM Studio solo se recomiendan si el endpoint
   responde y hay modelos disponibles. IRIS no instala estas aplicaciones ni
   descarga sus modelos.

Consulta [Configuración](configuration.md) para entender credenciales, modelos
y proveedores locales.

## Completar la experiencia

El recorrido empieza por apariencia e identidad y luego ofrece IA, voz y avatar.
Puedes personalizar:

- tema visual;
- nombre y perfil;
- personalidad, rasgos y backstory;
- voz. Prueba la **Voz de Microsoft** con **Escuchar a Iris**: necesita internet y no pide
  clave. **Ver más voces** despliega los demás motores, como la **Voz de Windows**, que
  funciona sin internet;
- Desktop Companion opcional en Windows.

Después, desde Ajustes de IRIS OS, puedes preparar la activación por voz nativa
de Hermes. Está apagada inicialmente; el asistente conserva la preferencia de
un perfil existente y ya no añade una pantalla obligatoria para ello.

Guardar una frase de activación no abre el micrófono. La escucha solo empieza
después de habilitarla expresamente y de que Hermes confirme que el motor y el
dispositivo están listos.

## Iniciar IRIS desde el código

El botón final del asistente abre IRIS OS. También puedes iniciarlo a mano:

```bash
uv run python -m core.agent
```

Abre:

```text
http://127.0.0.1:8765/face/
```

El Core puede usar HTTPS cuando habilitas acceso LAN, porque cámara y micrófono
requieren un contexto seguro fuera de loopback.

## Diagnóstico rápido

Si IRIS no responde:

1. Abre **Diagnóstico y reparación** y despliega **Equipo, conexión y diagnóstico**.
2. Comprueba por separado launcher, configuración, credenciales, Gateway
   `8642` e IRIS Core `8765`.
3. Un Gateway detenido no significa que Hermes esté mal instalado.
4. Una sesión OAuth no equivale a una API key; el diagnóstico debe validar el
   método elegido.
5. Si el catálogo parece antiguo, utiliza **Actualizar catálogo** y revisa el
   origen/fecha mostrados antes de guardar un modelo.

No compartas la salida completa si contiene rutas personales. El diagnóstico
de IRIS redacta secretos, pero conviene revisar cualquier captura antes de
publicarla.

## Siguientes lecturas

- [Manual integrado de IRIS OS](../../wizard/ui/help.html): apariencia inicial, requisitos, cinco pasos, uso del
  escritorio, cuentas, voz, cámara, control del equipo, tareas, Store y desinstalación. En Iris se abre con **Manual**
  desde la cabecera de Configuración.
- [Configuración](configuration.md)
- [Privacidad y seguridad](privacy-security.md)
- [Funcionalidades](features.md)
