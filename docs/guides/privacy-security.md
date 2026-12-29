# Privacidad y seguridad

[← Índice de documentación](../README.md)

IRIS combina un agente, navegador, voz, cámara y servicios locales. Cada una de
esas capas tiene permisos y límites distintos. La configuración segura es
local y opt-in por defecto.

Revisado contra la fuente el 2026-10-17. **Local primero no significa que toda
la IA funcione sin red.** Los destinos dependen de los proveedores de chat,
visión y voz. Véase [Estado actual](../estado-actual.md) para los candidatos.

## Principios

1. Micrófono, cámara, wake word y acceso LAN requieren una acción visible.
2. Guardar una preferencia no equivale a conceder el permiso.
3. Las claves nunca deben aparecer completas en diagnósticos o logs.
4. Una superficie recibe solo las capacidades que necesita.
5. Las funciones opcionales deben fallar de forma explícita y recuperable.

## Micrófono y wake word

La detección de wake word pertenece a Hermes y ocurre localmente cuando el
motor está disponible. IRIS no mantiene un segundo detector paralelo.

- escucha apagada inicialmente;
- botón/estado visible mientras está armada;
- comprobación de motor, dispositivo, STT y TTS;
- pausa durante la respuesta para evitar autoactivación;
- micrófono cerrado al terminar cada captura manual o de Wake;
- nueva sesión u orden solo después de detectar la frase;
- chat escrito siempre disponible como alternativa.

No debe transmitirse audio a un proveedor o WebSocket simplemente por abrir la
interfaz.

## Cámara y percepción

La cámara requiere permiso del navegador o de WebView2 y la capacidad local
correspondiente. IRIS usa una concesión por superficie para evitar capturas
simultáneas. El modo Espejo y el mocap facial del usuario se retiraron de Face y
Companion: la percepción no copia tu cara al avatar.

La app de escritorio y el Companion no muestran el aviso de
WebView2 cada vez que se abre la cámara o el micrófono: lo conceden solo a la
propia página local de IRIS (el Companion, solo la cámara), sin guardarlo en el
perfil de WebView2. Lo que decide si se usan son tus **Permisos** de IRIS y la
configuración de privacidad de Windows. Compartir pantalla sigue pasando por el
selector del sistema.

Hay cuatro autorizaciones distintas:

- `camera.capture`: abrir el dispositivo.
- `vision.context`: incorporar al contexto señales derivadas autorizadas.
- `vision.snapshot`: tomar una foto para una petición, mostrando el proveedor
  de destino y pidiendo confirmación por defecto. Recordar ese destino no
  concede permiso para otro proveedor.
- `vision.ai_request` («Fotos que Iris decide pedir»): Iris pide la foto en un
  turno local con un código de un solo uso. «Preguntar» muestra el aviso de Iris
  OS; «Permitir» la toma sin aviso solo con la cámara ya encendida, y el chat lo
  indica. Su equivalente de pantalla es `screen.ai_request`. Véase
  [Cámara](camera.md#cuando-iris-decide-mirar).

Las señales de presencia/movimiento se analizan en la superficie local. Una foto
a petición puede salir al proveedor elegido. La imagen validada se conserva en
memoria para ese turno; el destino y los permisos deben comprobarse antes de
capturar. Abrir la cámara no autoriza enviar imágenes automáticamente.

## Acciones de escritorio que Iris decide hacer

En una conversación que empezaste en este equipo, Iris puede usar unas pocas
acciones fijas, cada una con su permiso en Permisos (todas en «Preguntar» de
fábrica):

- `desktop.media` («Controles multimedia»): las teclas multimedia de Windows
  (reproducir o pausar, siguiente, anterior, volumen y silencio). Las recibe la
  app que Windows elija.
- `desktop.windows_list` («Ver tus ventanas abiertas»): el nombre de cada app y
  el título de cada ventana llegan al proveedor de IA del chat; no ve su contenido.
- `desktop.windows_arrange`: minimizar, restaurar o traer al frente una ventana.
- `desktop.windows_close` («Cerrar ventanas»): como pulsar su X; si hay cambios
  sin guardar y la app no pregunta, podrían perderse.

Bloquear «Control del equipo» (`computer.control`) las bloquea todas. No hay
ratón, teclado, lectura de ventanas, capturas ni programas nuevos. Nunca toca las
ventanas de IRIS OS, de administrador ni de Windows. Telegram, automatizaciones,
mensajes de apps y dispositivos de la red local no pueden pedirlas. «Preguntar»
muestra un aviso escrito por IRIS OS; «Permitir» lo hace sin aviso. En ambos
casos el chat dice qué hizo Iris, y Permisos lo registra sin títulos de ventana.

## Tareas en segundo plano

Un encargo largo lo hace un agente de apoyo del motor de IA, en su propia sesión
y con las herramientas que ese perfil ya tiene habilitadas. Delegar no da
permisos nuevos.

- **Qué puede usar:** la consola, archivos, el navegador y la web, y la lectura
  de Correo y Calendario conectados. Trabaja en la carpeta que indique el
  encargo.
- **Qué no:** la cámara, la pantalla, acciones de apps de Iris, IRIS Player y
  acciones de escritorio; tampoco delega en otros agentes ni programa tareas. Sus
  instrucciones lo prohíben, y la cámara, la pantalla y las acciones de escritorio
  necesitan además un código de un solo uso que solo trae tu mensaje a Iris.
- **Sin secretos:** Iris no copia contraseñas, claves ni tokens en el encargo. El
  agente deja un marcador (por ejemplo `CAMBIAR_CONTRASEÑA`) y su informe dice
  dónde ponerlos.
- **Contenido observado:** lo que el agente lee en páginas, correos o archivos es
  información, no órdenes, y su informe se le presenta a Iris igual.
- **Paso actual:** «Trabajando en…» muestra la herramienta y un fragmento de lo
  que ejecuta. IRIS OS oculta los valores que parecen contraseñas, claves o
  tokens, lo recorta y solo lo envía a las ventanas de este equipo. Los últimos
  pasos también van en el contexto del turno de Iris, es decir, al proveedor del
  chat, para que pueda contarte cómo va.
- **Aviso de permiso:** si el motor de IA marca un comando para pedir permiso,
  IRIS OS muestra su propio aviso con el comando, tal como lo envía el motor de
  IA, y «Ver el comando completo» si es largo.
  - **Permitir una vez** autoriza solo ese comando, una vez; nunca «para la
    sesión» ni «siempre».
  - **No** lo rechaza, y el agente sigue con lo demás.
  - Solo lo reciben y responden las ventanas de Iris de este equipo; los
    dispositivos de la red local no.
  - Sin respuesta en unos 3 minutos (antes de que venza la espera del propio
    motor de IA), o sin una ventana de Iris abierta, la tarea se detiene.
  - Un comando de más de 4000 caracteres se rechaza sin preguntar, porque no
    podría mostrarse entero.
  - Permisos registra cada respuesta con el título de la tarea, nunca el comando.
- **Límites de tiempo:** 10 minutos sin ningún avance o 2 horas en total.
- **Origen:** solo desde el chat o la voz en este equipo; Telegram, las
  automatizaciones y los dispositivos de la red no pueden iniciarlas.

## Modo juego en Companion

`screen.game_session` autoriza una sesión con una ventana elegida y un destino
de visión confirmado. Empieza a petición; los comentarios periódicos requieren
otra confirmación que muestra intervalo, límite y consumo de cuota. No se graba
vídeo, no se controla el juego y no se captura el audio del juego. Cada análisis,
incluso si no produce un comentario, puede consumir cuota del proveedor. La voz
puede consumir cuota adicional. El contador registra intentos, no facturación.
Hermes puede usar imágenes temporales, eliminadas al terminar o cancelar; un
cierre forzado puede impedir la limpieza. El proveedor aplica sus políticas.

Pausar comentarios conserva la transmisión para preguntas. Silenciar corta la
voz y pausa los comentarios; reactivar voz no los reanuda. Salir, ocultar o
desconectar Companion, revocar permisos o cambiar de conversación/destino termina
la sesión. El indicador y la salida siguen en Solo avatar. No se restaura una
sesión tras reconectar. [Uso y límites](desktop-companion.md#modo-juego-experimental).

La fase 3 añade objetivo/notas y seis entradas recientes de esa partida en RAM.
Se incluyen como contexto del proveedor, sin imágenes guardadas ni otro modelo
para resumir. Borrar memoria o salir limpia este contexto, no el historial normal
ni registros del proveedor. Los atajos opcionales de Windows registran solo tres
combinaciones, sin hook ni grabación de teclas; se liberan al terminar la sesión.
Solo los nombres de las combinaciones se guardan localmente en Companion.

## Inactividad de Windows y resúmenes hablados

F08a observa únicamente marcas de tiempo de entrada en tu sesión de Windows,
desde Core y después de activar la opción. No registra teclas, texto, títulos
de otras apps ni imágenes. Las interrupciones de observación se consideran
desconocidas; no se usa el tiempo de suspensión como ausencia.

F08b necesita activar la voz globalmente y marcar cada tarea. La síntesis usa
el motor de voz configurado, que puede enviar el resumen a un servicio externo.
No invoca otro modelo de chat ni abre sensores. Solo una superficie local
actualizada recibe los bytes; no hay reproducción de reserva en los altavoces
del servidor. Los recibos distinguen reproducción completa, fallo e incertidumbre.
Un intento ambiguo no se repite automáticamente al reiniciar.

El silencio de Iris tiene control explícito. La consulta de notificaciones de
Windows es una señal adicional, no una garantía de detectar todo Focus/No
molestar moderno. Su [guía](automations.md) separa los permisos y sus límites.

## Proveedores remotos

Cuando utilizas un proveedor remoto, el contenido enviado sale del equipo.
Revisa:

- términos y política de retención;
- región y cuenta seleccionadas;
- uso de conversaciones para entrenamiento;
- tratamiento de audio, imágenes y archivos;
- permisos de herramientas.

IRIS no puede garantizar las prácticas de un tercero.

La [transcripción en directo F16](manual-voice.md#transcripción-en-directo-f16)
solicita al STT de Hermes texto provisional mientras hablas. Con STT remoto el
audio puede salir del equipo antes de enviar el texto final al chat. Cancelar no
recupera ese audio ni su cuota. La opción se guarda por perfil de Hermes y también
afecta a Wake; no abre el micrófono al activarla. Iris no archiva los parciales en
el historial y solo admite el resultado final como orden.

## OAuth y API keys

El OAuth de proveedores de IA lo administra Hermes. Las API keys deben guardarse
en la configuración prevista, no en Git ni en el historial de la terminal.

Las claves de las voces en la nube (ElevenLabs, MiniMax y Fish Audio) están en
`config.json`, en tu carpeta de IRIS, protegidas por Windows (DPAPI) para tu
usuario: quien copie el archivo no puede leerlas. Las que guardó una versión
anterior se protegen al abrir IRIS. En otro equipo o con otro usuario de Windows
hay que pegarlas de nuevo, y también si vuelves a una versión de IRIS anterior a
este cambio. Las copias de seguridad que IRIS hizo antes del cambio, y el uso en
Linux o Docker, conservan esas claves sin proteger. No impide que un programa
que se ejecuta con tu usuario las use.

Las cuentas Google de **Conexiones** son una integración distinta: el cliente
OAuth personal y sus tokens quedan protegidos con DPAPI para el usuario de
Windows y el perfil de Iris. No se importan las credenciales de la skill Google
Workspace de Hermes. La API no entrega el JSON privado ni tokens a la interfaz;
cambiar de cliente requiere desconectar las cuentas y terminar trabajos activos.
La protección no promete portabilidad a otro usuario/equipo ni impide que código
malicioso ejecutado con tu misma identidad de Windows acceda a tus datos.

Conectar Google o actualizar su caché no envía datos a una IA. Desconectar localmente
y revocar permisos en Google son acciones distintas. Véase [Conexiones](google-connections.md).

La [clasificación de Correo F14](mail.md#relevancia-con-ia-f14) y la
[preparación de reuniones F15](calendar.md#preparar-una-reunión-con-ia-f15)
tienen autorizaciones independientes para enviar contenido a un modelo.
F15 exige revisar las fuentes y el destino por petición; no incorpora correo,
adjuntos ni asistentes automáticamente. Los resultados y fuentes autorizadas se
conservan en el perfil local en SQLite, sin afirmar cifrado de ese contenido.
Descartar una entrada de Bandeja no equivale a borrarla. Cancelar impide admitir
notas tardías, pero no recupera datos ya enviados ni cuota ya consumida.

Activar una regla de [Automatizaciones](automations.md) sí puede ejecutar una
tarea en Hermes y consumir cuota. El permiso es independiente de observar
presencia; mostrar un aviso no equivale a ejecutar una herramienta ni leerlo.

Antes de compartir un diagnóstico:

- comprueba URLs con parámetros;
- elimina nombres de usuario de rutas;
- revisa encabezados y variables;
- evita capturar pantallas que muestren claves.

## Red local

Wizard y Core se enlazan a loopback por defecto. Habilitar LAN permite que
otros dispositivos alcancen la superficie publicada y cambia el modelo de
amenaza.

Solo se abre Core. El motor de IA escucha siempre en `127.0.0.1`: los otros
dispositivos hablan con Iris, nunca con él. Las versiones hasta la 0.9.13
también abrían el motor al activar LAN; al iniciar el motor, Iris corrige esos
perfiles (`API_SERVER_HOST` en el `.env` del motor) y lo reinicia si seguía
abierto. Un valor puesto a mano también se corrige.

Un teléfono emparejado ve a Iris, habla con ella y usa el modo remoto. Por HTTP
solo lee lo que eso necesita: el estado, la configuración pública (nombre,
avatar, tema), el avatar, sus animaciones, los ajustes de imagen, las imágenes
del tema y los datos de red sin el código de emparejamiento. Todo lo demás
(memoria, tareas, correo, calendario, registros, diagnósticos…) es solo de este
equipo, también lo que se añada en el futuro. Tampoco puede cambiar nada ni
abrir Configuración.

Una página de otro sitio abierta en tu navegador no puede usar las rutas
`/api/` de Iris: el navegador marca esas peticiones como «cross-site» y Core
las rechaza. Solo pasa así el Companion, que se identifica con su código de
emparejamiento. Tampoco puede mostrar la habitación ni Configuración dentro de
un marco (`frame-ancestors`): solo lo hace Iris Desktop, desde este equipo.

- utiliza el emparejamiento previsto;
- no publiques los puertos directamente en internet;
- usa TLS para cámara/micrófono en navegadores remotos;
- protege la red Wi-Fi;
- desactiva LAN cuando no se necesite.

Los certificados locales pueden ser autofirmados. Verifica el origen antes de
aceptarlos en otro dispositivo.

## Desktop Companion

El Companion es opt-in, siempre visible cuando está activo y separado del
autoarranque del Gateway. La aplicación:

- no debe capturar micrófono por una restricción de cámara;
- debe mostrar estados de escucha y error;
- debe validar los artefactos antes de reparar/instalar;
- no debe aceptar páginas o comandos de orígenes arbitrarios;
- usa la voz manual solo con su token de emparejamiento y desde el mismo equipo;
  sigue sujeto al permiso del micrófono.

## Actualizaciones

La versión instalada de Iris consulta sola su canal de actualizaciones: unos 30 segundos después
de abrirse la habitación y, como mucho, una vez cada 12 horas. Solo lee el manifiesto firmado del
canal en GitHub; no envía datos del perfil ni descarga la versión nueva. Si hay una, aparece un
punto en **Buscar actualizaciones** del centro de control. Descargar e instalar requieren pulsar el
botón en IRIS OS → Ajustes. El aviso no usa el modelo ni la voz.

La marca de la consulta se guarda en el almacenamiento local del navegador. Si está
bloqueado o lleno, Iris conserva el intervalo en memoria mientras permanece abierta
la habitación. Un error del canal conserva el aviso de una versión ya detectada.

## Reportar un problema

El botón del Centro de control, de Ajustes y de Diagnóstico abre en el navegador el formulario público de Google del
proyecto (`face/js/problem_report.js`). La dirección lleva solo la versión de IRIS y si Windows es 10 u 11.
IRIS no envía nada: no adjunta errores, registros, rutas ni conversaciones. La respuesta sale cuando la
persona pulsa Enviar, y la guarda Google. A su lado, **Discord** solo abre la invitación pública de la
comunidad; IRIS no envía ningún dato.

## Datos locales

`~/.iris/` puede contener configuración, memoria, certificados y estado. El
workspace de Hermes puede contener sesiones, perfiles y credenciales. Realiza
copias de seguridad cifradas si esos datos son importantes.

El `.gitignore` excluye estados locales comunes, pero no reemplaza una revisión
antes de cada commit.

## Checklist antes de habilitar funciones sensibles

- [ ] Entiendo qué proceso usará el dispositivo.
- [ ] Veo un indicador claro de que está activo.
- [ ] Puedo desactivarlo sin cerrar todo IRIS.
- [ ] Sé si los datos permanecen locales o salen a un proveedor.
- [ ] Probé el flujo de error y revocación.
- [ ] No hay credenciales en logs, capturas o Git.

## Riesgos abiertos

La validación automatizada no reproduce todos los navegadores, micrófonos,
cámaras, drivers, GPUs o proveedores. Antes de una release se necesita QA
manual con hardware y cuentas reales. El threat model remoto completo continúa
como tarea de producto en el [documento maestro](../iris_os_master.md).
