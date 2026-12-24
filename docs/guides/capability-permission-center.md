# Permisos

[← Índice de documentación](../README.md)

En **Permisos** decides qué puede usar Iris: la cámara, tus archivos, internet, el
ratón y el teclado, y más. Lo que eliges aquí también lo cumple el motor de IA.

## Abrir Permisos

En IRIS OS abre **Aplicaciones › Permisos**. El centro de control de la habitación también
tiene un acceso. La lista se actualiza al abrir la app o al pulsar **Sincronizar**.

## Bloquear, Preguntar o Permitir

- **Bloquear:** Iris no puede hacerlo.
- **Preguntar:** Iris te lo pregunta cada vez, antes de hacerlo.
- **Permitir:** puede hacerlo sin preguntarte. Aun así, el motor de IA revisa las órdenes
  de consola peligrosas: puede preguntarte o dejarlas pasar si le parecen seguras, incluso
  si borran carpetas, y bloquea siempre las más destructivas.

**Nueve permisos solo tienen Bloquear y Permitir.** Son herramientas que el motor de IA
enciende o apaga enteras, así que no hay un momento en que pueda preguntarte. En la tabla
llevan la marca «sin Preguntar».

## Valores de fábrica

Estos son los 27 permisos y cómo vienen en un perfil nuevo. Una prueba automática compara
esta tabla con el código.

| Permiso | De fábrica | Para qué sirve | Nombre interno |
| --- | --- | --- | --- |
| **Sensores** | | | |
| Cámara | Bloquear | Abrir la cámara. Permitirla no la enciende ni envía imágenes. | `camera.capture` |
| Fotos a petición | Preguntar | Tomar una foto cuando le pides que mire algo. | `vision.snapshot` |
| Fotos que Iris decide pedir | Preguntar | Pedirte una foto cuando la necesita para responder. | `vision.ai_request` |
| Micrófono | Bloquear | Escucharte cuando pulsas Hablar o usas la activación por voz. | `microphone.capture` |
| **Datos locales** | | | |
| Correo y Calendario en el chat | Preguntar | Consultar desde el chat las cuentas que conectaste. | `google.read` |
| Contexto perceptivo | Bloquear | Adaptar la respuesta a una señal resumida de la cámara. | `vision.context` |
| Leer archivos | Permitir (sin Preguntar) | Leer y buscar archivos de tu equipo. | `files.read` |
| Modificar archivos | Permitir (sin Preguntar) | Crear, editar o borrar archivos. | `files.write` |
| Memoria a largo plazo | Permitir (sin Preguntar) | Guardar notas para recordarlas en otras conversaciones. | `memory.persist` |
| **Acciones** | | | |
| Terminal y código | Permitir (sin Preguntar) | Ejecutar órdenes y código en tu equipo. | `terminal.execute` |
| Automatizaciones | Preguntar | Ejecutar las reglas que habilitaste. Ver la nota de abajo. | `automations.run` |
| Capturas de pantalla a petición | Preguntar | Analizar la ventana o pantalla que elijas. | `screen.snapshot` |
| Capturas que Iris decide pedir | Preguntar | Pedirte una captura cuando la necesita. | `screen.ai_request` |
| Modo juego: compartir una ventana durante la sesión | Preguntar | Ver en el Companion la ventana que elijas mientras juegas. | `screen.game_session` |
| Control del equipo | Preguntar | Usar el ratón y el teclado. | `computer.control` |
| Controles multimedia | Preguntar | Pausar, pasar de canción o cambiar el volumen. | `desktop.media` |
| Ver tus ventanas abiertas | Preguntar | Leer el nombre y el título de tus ventanas. | `desktop.windows_list` |
| Minimizar, restaurar o traer ventanas al frente | Preguntar | Ordenar una ventana que nombres. | `desktop.windows_arrange` |
| Cerrar ventanas | Preguntar | Cerrar una ventana que nombres, como si pulsaras su X. | `desktop.windows_close` |
| Navegador del motor de IA | Permitir (sin Preguntar) | Navegar en un navegador aparte, que no es el tuyo. | `browser.control` |
| **Red y servicios** | | | |
| Búsqueda web y servicios en línea | Permitir (sin Preguntar) | Buscar en internet, leer páginas y crear imágenes, audio o vídeo. | `network.remote` |
| Herramientas MCP | Permitir (sin Preguntar) | Usar los servidores MCP que añadiste. | `mcp.execute` |
| Conectores en la nube | Bloquear (sin Preguntar) | Usar apps como Gmail, Drive, Notion o Slack a través de Nous. | `connectors.cloud` |
| **Automatización** | | | |
| Tareas en segundo plano | Permitir | Dejar un encargo largo trabajando y avisarte al terminar. | `agents.delegate` |
| Avisos que Iris muestra por su cuenta | Permitir (sin Preguntar) | Recordatorios y resultados que aparecen solos. | `notifications.proactive` |
| IRIS Player | Preguntar | Controlar la música de tu biblioteca. | `player.control` |
| Acciones de apps de IRIS OS | Preguntar | Usar las acciones de las apps incluidas o instaladas. | `apps.actions` |

**Conviene saber:**

- **Los archivos, la terminal, internet, el navegador y las herramientas MCP vienen
  permitidos.** Son lo que Iris usa para trabajar. Si prefieres que no los use, ponlos en Bloquear.
- **Archivos:** bloquear «Leer archivos» también impide escribir, y al revés, porque el
  motor de IA no separa las dos cosas. Si **Terminal y código** sigue en Permitir, Iris todavía
  puede leer, cambiar o borrar archivos con órdenes de la consola: para impedirlo, bloquea
  también ese permiso.
- **Terminal y código:** bloquearla apaga también las acciones de Iris que dependen de ella:
  fotos y capturas que pide, música, ventanas, apps y tareas en segundo plano. Lo mismo ocurre al
  bloquear los archivos.
- **Automatizaciones:** se ejecutan cuando no estás, así que nadie puede contestar
  «Preguntar». Solo funcionan con **Permitir**.
- **Conectores en la nube:** con Permitir, el motor de IA puede leer, enviar, cambiar o
  borrar en las apps que enlaces en Nous **sin preguntarte antes**, y los datos pasan por Nous.
- **Bloquear internet no corta tu proveedor de IA.** Lo que escribes en el chat le sigue llegando.

## Perfiles de confianza

Cambian todos los permisos a la vez, después de confirmarlo:

| Perfil | Qué hace |
| --- | --- |
| **Privado** | Bloquea los 27 permisos. |
| **Equilibrado** | Vuelve a los valores de fábrica de la tabla. |
| **Colaborativo** | Como Equilibrado, pero la cámara y el micrófono pasan a Preguntar, e IRIS Player a Permitir. |

**Permitir sección** pone en Permitir todos los permisos de una sección, con una sola
confirmación. No cambia las demás.

## Control del equipo

Con este permiso Iris puede mover el ratón, hacer clic y escribir en otros programas.

- **Antes de cada clic, tecla, texto, desplazamiento o arrastre** aparece «Iris quiere usar tu
  ratón o tu teclado», con **Permitir una vez** y **No**. Si no contestas en unos dos minutos,
  cuenta como No.
- **Poner el permiso en Permitir no quita esas preguntas.**
- **Mirar la pantalla no pregunta.** Mientras usa el ratón y el teclado, el motor de IA ve
  lo que hay en ella, y esa imagen llega a tu proveedor de IA. Por eso también se apaga si bloqueas
  «Capturas de pantalla a petición» o «Capturas que Iris decide pedir».
- El programa que lo hace viene incluido con IRIS. No se descarga nada al usarlo.
- Las preguntas aparecen en una conversación que empezaste en este equipo. En una automatización
  no hay quien conteste, así que no hace clic, y las tareas en segundo plano nunca lo usan.
- **Bloquear** lo apaga del todo y también las cuatro acciones de escritorio: teclas multimedia, ver,
  ordenar y cerrar ventanas.

## Plugins del motor de IA

Los plugins que instalas desde la [Iris Store](iris-store.md#plugins-del-motor-de-ia)
aparecen aquí, en **Plugins del motor de IA**, y empiezan bloqueados. **Permitir** pide una
confirmación en una ventana de Windows; **Bloquear** no.

Un plugin permitido tiene acceso completo a IRIS. Algunos actúan por su cuenta en cada
conversación, y los demás permisos de esta página no los limitan: solo bloquear el plugin lo
detiene.

## Permisos recordados

Cuando una app pide usar una acción tienes hasta dos minutos para decidir. Si caduca, no se
ejecuta.

Algunos avisos ofrecen **Permitir siempre esta operación**. Solo recuerda esa operación:

- En una app instalada vale para esa instalación. Al actualizarla o reinstalarla vuelve a
  preguntar.
- En Correo vale para esa cuenta y esa misma consulta.

Para quitarlo, usa **Permisos recordados › Volver a preguntar**. Bloquear un permiso manda
sobre lo recordado, y cambiarlo o aplicar un perfil de confianza borra lo recordado que dependa de él.

## Comprobaciones avanzadas

La app muestra también, para quien quiera revisarlo:

- las herramientas del motor de IA y sus protecciones propias;
- los servidores MCP configurados, con **Probar**;
- una revisión de dependencias, que consulta OSV.dev solo después de confirmarla;
- **Prueba un comando sin ejecutarlo**, que dice si el motor lo permitiría, lo preguntaría o lo
  bloquearía. Nunca lo ejecuta.

## Qué no hace un permiso

Permitir algo en IRIS:

- no enciende la cámara ni el micrófono;
- no instala ni conecta cuentas, plugins o servidores MCP;
- no quita las confirmaciones propias del motor de IA;
- no deja que otro dispositivo administre los permisos: solo se cambian desde este equipo.

Los permisos se guardan en `~/.iris/capability_permissions.json`, con un registro de hasta
160 decisiones que no incluye mensajes, comandos ni claves. Puedes borrarlo con **Limpiar**.

## Si el archivo de permisos se daña

IRIS guarda al lado una copia de la última versión sana (`capability_permissions-copia.json`).
Si el archivo se daña, usa esa copia: lo que tenías bloqueado sigue bloqueado. Si tampoco hay
copia, elige lo prudente hasta que tú decidas: pregunta en lo que admite preguntar y bloquea lo
que solo tiene **Permitir** o **Bloquear**. En los dos casos guarda aparte el archivo dañado
(`capability_permissions-danado-<fecha>.json`) y te lo cuenta en la Bandeja.

Si el archivo solo está ocupado un momento, por ejemplo por un antivirus, IRIS espera un poco y
vuelve a leerlo. Nunca escribe encima de un archivo que no pudo leer.

Más detalle: [Cámara](camera.md), [Automatizaciones](automations.md),
[Conexiones](google-connections.md) y [Privacidad y seguridad](privacy-security.md).
Qué versión trae cada cosa: [Estado actual](../estado-actual.md).

[← Volver a Funcionalidades](features.md)
