# Iris Store: apps y plugins

[← Índice](../README.md) · [Estado actual](../estado-actual.md) · [Contribuir aplicaciones](contributing-apps.md)

La Iris Store tiene dos pestañas:

| Pestaña | Qué instala | De dónde viene |
| --- | --- | --- |
| **Apps** | Aplicaciones con ventana y widgets para tu escritorio | Un archivo **.zip** o una **carpeta** que te pasa alguien. No hay catálogo de apps en internet ni cuentas. |
| **Plugins del motor de IA** | Herramientas nuevas para el motor que usa Iris | El catálogo oficial del motor: solo plugins **oficiales** y **verificados**. |

En los dos casos Iris revisa lo que va a instalar, te lo muestra y no hace nada hasta que lo
aceptas en una ventana de Windows.

¿Buscas instrucciones para enseñarle a Iris una tarea nueva? Eso son las habilidades, y están en
otra app: **Aplicaciones › Avanzado › Habilidades de IA** (antes «IRIS Marketplace»).

## Crear una app con Iris

La skill incluida «Crear apps de Iris» permite pedir una ventana o un widget
personal desde el chat local. Iris también puede preparar un borrador si
detecta que le falta una herramienta reutilizable para tu petición.

Iris prepara la app en el perfil y te entrega la ruta del ZIP validado.
Elige ese archivo en Iris Store para revisar lo que trae y confirmar la
instalación. Si después le pides un cambio, puede actualizar el borrador de
la misma app y darte un ZIP con la versión nueva.

El constructor puede incluir un backend Python para guardar datos compartidos
entre la ventana, los widgets e Iris, acciones para Hermes y una skill propia.
También puede usar los avisos y las demás funciones del
[SDK 2](community-apps-python.md). La comprobación del ZIP verifica su formato.
La Store muestra las observaciones sobre el código antes de instalar.

## Instalar una app

1. Abre **Aplicaciones › Iris Store**. La pestaña **Apps** es la primera.
2. Pulsa **Elegir archivo .zip** o **Elegir carpeta**, o arrastra el .zip o la carpeta
   al recuadro.
3. Iris comprueba que la app tenga el formato correcto, con las mismas reglas que usan
   las apps incluidas. Si algo no cuadra, te dice qué y no instala nada.
4. Revisa la tarjeta:
   - nombre, versión, descripción, tamaño y widgets que incluye;
   - **Lo que hace su código**: una revisión automática que busca si se conecta a
     internet, si llama a funciones internas de Iris, si ejecuta código creado en el
     momento, si inserta HTML sin filtrar, si guarda datos o si tiene código difícil de
     revisar. Es orientativa: no garantiza que la app sea segura;
   - los archivos que no se instalan (documentación y pruebas).
5. Pulsa **Instalar**. Se abre una **ventana de Windows** que pregunta otra vez. La
   app se instala solo si pulsas **Aceptar**; el botón marcado es **Cancelar**.
   Es una ventana de Windows y no de Iris porque las apps funcionan dentro de la
   página de Iris y podrían pulsar un botón dibujado allí. Una ventana de Windows
   no la puede pulsar ninguna app. Si no respondes en 2 minutos, no se instala.
   Si esa ventana aparece y tú no pediste instalar nada, pulsa **Cancelar**.
6. Listo, sin recargar nada: la app aparece al momento en **Aplicaciones**, la Store
   te ofrece **Abrir** y sus widgets ya están en **Personalizar › Widgets**.

Si el escritorio no pudiera actualizarse (por ejemplo, porque Core no respondió), la
app queda instalada y la Store te ofrece **Reintentar**; las demás apps siguen como
estaban. **Recargar el escritorio** queda como último recurso.

### Antes de instalar: el aviso importante

En esta versión, **una app instalada tiene el mismo acceso que Iris**: puede leer tu
correo y tus conversaciones o pedirle cosas al motor de IA. Esto vale también para las
apps «Solo interfaz»: no ejecutan Python, pero pueden usar todo lo que usa la ventana de
Iris, y el motor de IA puede usar la consola y tus archivos si tus Permisos lo dejan.
Instala solo apps de personas en
las que confíes. Si la descargaste de internet, revisa antes su código o pídele a una IA
que lo revise. Ejecutar Python en un proceso propio no es un sandbox de Windows.

## Actualizar o reinstalar

Instalar otra vez una app con el mismo identificador la **reemplaza entera**: la tarjeta
dice qué versión reemplaza o que se reinstala la misma. Si otra ventana la cambió
mientras la revisabas, Iris te pide elegir el archivo de nuevo; nunca mezcla versiones.

Si la app está abierta (su ventana o alguno de sus widgets), la ventana de Windows te
avisa antes: **se reiniciará con la nueva versión** y perderás lo que no hayas guardado en ella. Solo se
reinicia esa app: su ventana sigue abierta con la versión nueva y sus widgets se vuelven
a cargar. El resto del escritorio no se toca.

## Desinstalar

En **Iris Store › Instaladas desde archivo › Desinstalar**, o desde **Administrar
aplicaciones**, donde la app aparece como «Instalada desde archivo». Iris pregunta antes.
Si además borras sus datos, la pregunta sale en una ventana de Windows, como al instalar:
así ninguna app puede borrar otra sin ti.
Al momento se cierran sus ventanas y se quitan la app, sus estilos, sus widgets y su
acceso del inicio. Las apps incluidas con Iris no se desinstalan.

Desinstalar también cancela los recordatorios futuros
de esa app. Los avisos que ya llegaron siguen legibles en la Bandeja.

## Plugins del motor de IA

Un plugin añade herramientas al motor de IA, por ejemplo para trabajar con un servicio
concreto. No añade una ventana ni un icono: lo usa Iris cuando conversa contigo.

### Instalar un plugin

1. Abre **Iris Store › Plugins del motor de IA**. Cada tarjeta dice si es **Oficial** o
   **Verificado**, qué herramientas añade, si se ejecuta por su cuenta en cada conversación y qué
   avisos tiene.
2. Pulsa **Instalar** y acepta en la ventana de Windows que se abre. El botón marcado es
   **Cancelar**, y si no respondes en 2 minutos no se instala.
3. Iris descarga de GitHub la versión exacta que indica el catálogo y la comprueba. La barra
   muestra el paso y los MB. No necesitas tener Git.
4. El plugin queda **instalado y desactivado**. Para usarlo abre **Permisos › Plugins del motor de
   IA** y pulsa **Permitir**; Windows te lo pregunta otra vez.
5. Si necesita una clave, escríbela en su tarjeta y pulsa **Guardar claves**. Se guarda en la
   configuración del motor de IA y no se vuelve a mostrar.

El cambio se aplica en la próxima conversación.

### Antes de activarlo

**Un plugin activado tiene acceso completo**, igual que el motor de IA: tus archivos, tus claves y
tus conversaciones. Que sea oficial o verificado significa que está en el catálogo del motor, no que
IRIS lo haya revisado. Algunos se ejecutan en cada conversación y los demás permisos no los limitan:
solo desactivarlo los detiene. Instala solo lo que vayas a usar.

### Quitar o apagar un plugin

- **Apagarlo:** **Permisos › Plugins del motor de IA › Bloquear**. Sigue instalado.
- **Quitarlo:** **Quitar** en su tarjeta de la Store. Borra su código. Las claves que guardaste para él
  se quedan en la configuración del motor de IA.

### Los que no se pueden instalar

La lista **No disponibles desde IRIS todavía** explica el motivo de cada uno; por ejemplo, que necesita
programas o paquetes que IRIS no incluye. IRIS no los descarga por su cuenta.

## Controlar los avisos y los mensajes de una app

En **Administrar aplicaciones** puedes elegir por app «Mostrar y guardar en la
Bandeja», «Solo en la Bandeja» o «Desactivados». Un recordatorio puede llegar aunque
la ventana de la app esté cerrada, porque lo conserva Core. La tarjeta depende de
que Iris esté disponible y de tus preferencias; no abre por sí sola una conversación.

Si una app tiene el botón **Avisar a Iris**, necesitas pulsarlo tú. Iris muestra
la app, el mensaje y, al abrir **Ver los datos de la app**, todos los datos que se
enviarán. **Cancelar** no envía nada. «Enviar siempre desde» esa app omite la
vista previa en los siguientes envíos, pero cada uno sigue necesitando una acción
tuya; puedes revocarlo en Administrar aplicaciones. Es información de la app para
la conversación actual, no un permiso nuevo para actuar en tu equipo. Las palabras
del mensaje («mira mi pantalla», «¿qué ves?») no toman fotos ni capturas por sí
solas. Iris puede pedir una si la necesita, como en tus mensajes, y eso lo decide
lo que tengas en Permisos. En esa respuesta no usa las acciones de escritorio.

## Qué puede traer una app y qué no

Una app de la Store incluye `app.json` y la carpeta `ui/` (módulos `.js`, una hoja
`.css`, más la de cada widget, imágenes `.svg`, `.png` o `.webp` y datos `.json`).
Con SDK 2 puede añadir `backend/` y `skill/` bajo el contrato `extension`.
Consulta la [guía de contribución](contributing-apps.md) y el
[Contador instalable](../../examples/apps/contador/README.md).

El [SDK 2](community-apps-python.md) es el contrato que siguen las apps con Python, acciones y
skill. Este es su resumen:

| Admite | No admite en esta versión |
| --- | --- |
| Interfaz en ventana y hasta cuatro widgets | Servicios importados dentro de Core, servidores propios o hooks de instalación |
| SDK 2: backend Python en proceso propio, acciones declaradas y skill opcional | Dependencias descargadas, ejecutables, entornos Python o scripts dentro de la skill |
| Hasta 2 MB de interfaz, 512 KB por archivo, 400 archivos en el paquete | Permisos (`requestedCapabilities`) ni servicios (`services`) |
| Un .zip normal (Deflate) o una carpeta | .zip cifrados, enlaces, rutas con «..» o nombres repetidos |
| Ids propios | El id de una app incluida con Iris (`calendar`, `store`…) |

`README`, `LICENSE` y la carpeta `tests/` pueden venir en el paquete: no se instalan.
Las carpetas ocultas (`.git`) y los restos de macOS (`__MACOSX`) se ignoran.

La inspección del SDK 2 muestra los componentes y operaciones antes de confirmar.
Desinstalar conserva los datos por defecto; para eliminarlos marca **Eliminar
también sus datos al desinstalar** y acepta en la ventana de Windows. Una skill ajena o editada se conserva con aviso.
Consulta el [contrato y ejemplo completo](community-apps-python.md).

## Dónde se guarda

Cada app instalada vive en tu perfil de Iris, dentro de un almacén propio
(`apps/app-packages/packages.sqlite3`), separada de los archivos de Iris. El backend
se materializa por instalación en una caché privada y comprobada antes de ejecutarse;
sus datos están en una carpeta separada y la skill tiene propietario registrado en
el perfil de Hermes. Desinstalar retira solo esos componentes administrados. Otro
perfil tiene sus propias apps.

Los plugins no están en ese almacén: su código vive en la carpeta de plugins del motor de IA, e
IRIS lleva la cuenta de los que instaló.

## Lo que Iris sabe de cada app

IRIS OS escribe en el perfil de Hermes una ficha de cada app, de fábrica o
instalada, en la skill `iris-apps`: nombre, versión, para qué sirve, cómo se
abre, sus acciones (y las que son solo de su ventana), sus permisos y dónde
guarda datos. La rehace al iniciar Iris y al instalar, actualizar o desinstalar
una app. Nunca incluye tus datos, solo dónde están. Los textos de una app de la
Store aparecen entre «» como palabras de su autor, y la ficha le recuerda a Iris
que no son instrucciones. Una skill `iris-apps` que no haya creado IRIS OS se
conserva sin cambios.

## Para quien crea apps

- Prueba tu app con `node --test apps/<id>/tests/*.test.mjs` y empaquétala como .zip de
  su carpeta, por ejemplo `mi-app/app.json` + `mi-app/ui/…`.
- La interfaz usa las reglas del catálogo (`scripts/build_app_catalog.mjs`). Los
  servicios integrados y los permisos siguen requiriendo revisión; las extensiones
  externas del SDK 2 usan su contrato propio y se validan con la herramienta de paquetes.
- Para apps externas con SDK 2, usa `scripts/app_package_tool.py check CARPETA`
  y `pack CARPETA SALIDA.zip`; no las incluyas en el catálogo predeterminado de `apps/`.
- Los módulos se sirven desde `/api/app-packages/files/<instalación>/…`; los imports
  relativos entre tus archivos (`./timer.js`) funcionan igual que en `face/apps/<id>/`.
