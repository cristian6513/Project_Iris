# Estado actual de IRIS OS

Revisión: **2026-12-27**.

Este es el documento que dice qué versión hay y qué trae. El
[README](../README.md) nombra solo la beta publicada; las demás guías enlazan
aquí en lugar de repetir números.

| | Qué es | Dónde está |
| --- | --- | --- |
| **Publicado** | IRIS OS **0.9.16 beta** (QA37), del 27 de diciembre de 2026 | [Página de descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.16-beta.qa37) y «Buscar actualizaciones» dentro de Iris |
| **Solo en el código** | Los cambios hechos después de esa versión | Todavía en ningún instalador |
| **Pendiente** | Lo que falta probar, decidir o hacer | [Más abajo](#pendiente) |

## Publicado: 0.9.16 beta

Es una versión preliminar para Windows 10 y 11 de 64 bits. El instalador no lleva
firma digital, así que Windows puede mostrar un aviso de SmartScreen.

**Qué contiene:**

| Componente | Versión |
| --- | --- |
| Iris | 0.9.16 beta, ID `11e1e522` |
| Desktop Companion | 0.1.22 |
| Motor de IA | Hermes Agent 1.0.0 (`2e0157dd`), con cuatro parches revisados y el plugin oficial `google` (Gemini, solo con clave de API) |
| Control del equipo | cua-driver 0.52.0 |
| Lector de RAR y 7z | 7-Zip 26.06 |
| Avatar | IRIS, revisión 17 |
| Animaciones | 95 |
| Juegos | Iris Chess 0.4.1, Huerto de Iris 0.3.1 e Iris corre 0.4.4 |
| Lectores | Lector de documentos 0.3.2 y Lector PDF 0.3.2 |

**Comprobado antes de publicar:** 7559 pruebas de Python y 2166 de JavaScript, sin
fallos, y la verificación del contenido del instalador.

**Sin comprobar todavía en esta versión:** un PC modesto, el Narrador de Windows, el control
del equipo con un modelo real, Gmail y Google Calendar con una cuenta real de Nous, y el uso
por personas que no conocen el proyecto.

### Qué añadió

**Juegos**
- IRIS trae tres juegos que funcionan sin internet: **Iris Chess** (ajedrez contra Iris), **Huerto de
  Iris** e **Iris corre**. Están en **Aplicaciones › Juegos**, en un perfil nuevo y también al
  actualizar IRIS.
- Se instalan solos cuando Iris ya está en pantalla, para no alargar el arranque.
- Si ya tenías uno, conservas tu partida. IRIS solo lo cambia si trae una versión más nueva.
- Se pueden desinstalar y no vuelven solos. Para tenerlos otra vez: **Iris Store › Vienen con IRIS ›
  Recuperar**.

**Abrir documentos**
- IRIS trae dos lectores: **Lector de documentos** (Word, Excel, PowerPoint, OpenDocument, RTF, CSV,
  Markdown y texto) y **Lector PDF**, que también anota, rellena formularios y organiza páginas.
  Están en **Aplicaciones** y se instalan igual que los juegos.
- Leen los archivos en el PC. Si pides un resumen o un cuestionario, el texto va al proveedor de tu IA.

**Theme Studio, Ajustes y Diagnóstico**
- Los cajones encajan uno debajo de otro, sin espacios vacíos en medio.
- Las fotos pesadas, como los pantallazos de juegos, ya no se rechazan: IRIS las convierte a WebP
  antes de guardarlas. Los GIF se conservan tal cual.
- **Oscurecer fondo** ahora también funciona en Inicio, y el menú se lee sobre una foto clara.
- La letra elegida llega a toda la interfaz, incluido IRIS Player, y una letra propia ya no se ve borrosa.
- Puedes añadir una letra tuya en TTF, OTF o WOFF2, de hasta 10 MB.

**Reportar un problema**
- Un botón en Ajustes y en Diagnóstico abre un formulario de Google en el navegador. IRIS solo escribe su
  versión y la de Windows; la persona cuenta qué pasó y lo envía.
- **Acerca de IRIS OS**, en Ajustes, enseña siempre la versión.

**Ventana de IRIS**
- El botón «atrás» del ratón ya no devuelve la ventana a «Iniciando Iris…», donde se quedaba parada
  mientras Iris seguía contestando por los altavoces.

**Iris Store**
- Una app siempre se puede actualizar. Antes, si la IA cambiaba por su cuenta la guía de una app,
  la Store rechazaba la actualización y culpaba a la persona.
- La IA ya no cambia las guías que vienen con IRIS ni las de las apps instaladas: IRIS les pone el
  candado del propio motor de IA, también a las que ya estaban instaladas.
- Si una guía ya había cambiado, IRIS pone la nueva, guarda la anterior en la carpeta
  `guias-cambiadas` del perfil y lo dice en una frase.
- Un corte a mitad de una actualización se termina solo la próxima vez, y una app con problemas ya
  no oculta a las demás.
- Una app abierta justo después de actualizarse se abre a la primera. Antes podía salir
  «No se pudo abrir».
- Las apps con muchos archivos abren antes. Los 33 de Iris corre pasaron de 1,5 a 0,2 segundos en
  el equipo de desarrollo.

**Fiabilidad**
- Si un archivo de una app o la comprobación de herramientas del chat falla por un momento, IRIS lo
  intenta otra vez y deja la causa en el registro.

## Solo en el código

Nada por ahora: todo lo terminado está en la versión publicada.

## Pendiente

**Pruebas que necesitan a una persona, una cuenta o un equipo**
- Un PC modesto: los [requisitos](guides/getting-started.md#requisitos) son estimaciones.
- El Narrador de Windows u otro lector de pantalla.
- Una cuenta real de Nous con Gmail y Google Calendar.
- El control del equipo y los permisos con un modelo real.
- Personas no técnicas que instalen y usen IRIS sin ayuda.

**Decisiones y trabajo abierto**
- Firma digital del instalador y publicación en Microsoft Store.
- Una versión para Linux, macOS, Android o Windows ARM64. Hoy no existe ninguna.

## Límites conocidos

- La app instalada no entra al escritorio hasta que hay un proveedor de IA configurado.
- En Mensajería, **Reiniciar IRIS para aplicar** usa el reinicio propio del motor. Los
  reintentos automáticos no lo vigilan.
- Permisos no limita lo que un plugin hace con sus propios ganchos: solo desactivarlo lo detiene.
- Las apps de la Iris Store tienen acceso completo a IRIS. No hay aislamiento.

## Versiones y entorno

| Referencia | Valor |
| --- | --- |
| Versión que declara el código | `1.0.0` en `core/version.py`. Es el objetivo del desarrollo, no una versión publicada. |
| Python del paquete | 3.11.16 para Iris y 3.14.8 para el motor, separados |
| Motor fijado | `scripts/runtime_sources.json` |
| Canal beta | Firmado. Esa firma protege las actualizaciones; no es la firma digital del instalador. |

### Betas anteriores

| Versión | Publicada | Página |
| --- | --- | --- |
| 0.9.15 (QA36) | 2026-12-24 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.15-beta.qa36) |
| 0.9.13 (QA34) | 2026-12-16 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.13-beta.qa34) |
| 0.9.12 (QA33) | 2026-12-03 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.12-beta.qa33) |
| 0.9.11 (QA32) | 2026-12-01 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.11-beta.qa32) |
| Anteriores | noviembre de 2026 y antes | [Todas las versiones](https://github.com/cristian6513/Project_Iris/releases) |

## Cómo leer este documento

- **Publicado:** cualquiera puede descargarlo.
- **Solo en el código:** existe y pasa sus pruebas, pero ningún instalador lo trae.
- **Pendiente:** no está hecho o no se ha comprobado.

Una prueba automática no demuestra que algo funcione con cuentas, micrófonos o equipos
reales. Los informes fechados describen su propio momento.

[← Índice de documentación](README.md)
