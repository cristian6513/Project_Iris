# Estado actual de IRIS OS

Revisión: **2026-12-29**.

Este es el documento que dice qué versión hay y qué trae. El
[README](../README.md) nombra solo la beta publicada; las demás guías enlazan
aquí en lugar de repetir números.

| | Qué es | Dónde está |
| --- | --- | --- |
| **Publicado** | IRIS OS **0.9.17 beta** (QA38), del 29 de diciembre de 2026 | [Página de descarga](https://github.com/cristian6513/iris-os/releases/tag/v0.9.17-beta.qa38) y «Buscar actualizaciones» dentro de Iris |
| **Solo en el código** | Los cambios hechos después de esa versión | Todavía en ningún instalador |
| **Pendiente** | Lo que falta probar, decidir o hacer | [Más abajo](#pendiente) |

## Publicado: 0.9.17 beta

Es una versión preliminar para Windows 10 y 11 de 64 bits. El instalador no lleva
firma digital, así que Windows puede mostrar un aviso de SmartScreen.

**Qué contiene:**

| Componente | Versión |
| --- | --- |
| Iris | 0.9.17 beta, ID `5d8e72b5` |
| Desktop Companion | 0.1.23 |
| Motor de IA | Hermes Agent 1.0.0 (`2e0157dd`), con cuatro parches revisados y el plugin oficial `google` (Gemini, solo con clave de API) |
| Control del equipo | cua-driver 0.52.0 |
| Lector de RAR y 7z | 7-Zip 26.06 |
| Avatar | IRIS, revisión 17 |
| Animaciones | 95 |
| Juegos | Iris Chess 0.4.1, Huerto de Iris 0.3.1 e Iris corre 0.4.4 |
| Lectores | Lector de documentos 0.3.2 y Lector PDF 0.3.2 |

**Comprobado antes de publicar:** 7646 pruebas de Python y 2198 de JavaScript, sin
fallos, y la verificación del contenido del instalador.

**Sin comprobar todavía en esta versión:** un PC modesto, el Narrador de Windows, el control
del equipo con un modelo real, Gmail y Google Calendar con una cuenta real de Nous, y el uso
por personas que no conocen el proyecto.

### Qué añadió

- **Asistente, paso «Inteligencia artificial».** Nous Portal, OpenRouter, ChatGPT y Grok salen primero;
  los dos primeros dicen «Tiene modelos gratuitos». Una barra con cuatro pasos dice qué falta, y avisa
  si se intenta guardar sin elegir un modelo. Hay una casilla «Solo gratuitos». **Probar respuesta**
  funciona también con una cuenta de OpenRouter y con los modelos que piensan mucho antes de escribir.
- **Permiso antes de instalar habilidades de IA y servidores MCP.** Desde Habilidades de IA o desde el
  chat, Windows muestra el nombre, el origen y lo que encontró el revisor, con «Instalar» y «No». De un
  servidor MCP se ve la orden completa y los ajustes que recibe. Las 16 tarjetas MCP del catálogo se
  instalan desde ahí.
- **Diagnóstico** ya no da un error falso cuando el motor de IA tarda en responder.
- **Correo, Calendario y Bandeja** invitan a conectar una cuenta de Google en lugar de mostrar errores.
- **Mismas palabras en todo IRIS:** tarea, tarea programada, regla (Automatizaciones) y rutina (lo que
  Iris hace sola en su sala). También «EN LÍNEA» solo cuando la IA está lista, si no, «FALTA TU IA».
- **Estilos:** Memoria de IRIS renovada, textos y botones a la vista con texto muy grande, iconos
  distintos para Inicio y Panel, y casillas con el color del tema.
- **Accesos rápidos** del Centro de control tiene también **Reportar un problema** y **Discord**. La
  tarjeta de ayuda de Ajustes y de Diagnóstico enlaza el Discord.
- **Empezar con IRIS**: un interruptor por aplicación, apagado de fábrica, para que una app con servicio
  propio empiece a trabajar al abrir IRIS. Está en Administrar aplicaciones.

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
| 0.9.16 (QA37) | 2026-12-27 | [Novedades y descarga](https://github.com/cristian6513/iris-os/releases/tag/v0.9.16-beta.qa37) |
| 0.9.15 (QA36) | 2026-12-24 | [Novedades y descarga](https://github.com/cristian6513/iris-os/releases/tag/v0.9.15-beta.qa36) |
| 0.9.13 (QA34) | 2026-12-16 | [Novedades y descarga](https://github.com/cristian6513/iris-os/releases/tag/v0.9.13-beta.qa34) |
| 0.9.12 (QA33) | 2026-12-03 | [Novedades y descarga](https://github.com/cristian6513/iris-os/releases/tag/v0.9.12-beta.qa33) |
| Anteriores | noviembre de 2026 y antes | [Todas las versiones](https://github.com/cristian6513/iris-os/releases) |

## Cómo leer este documento

- **Publicado:** cualquiera puede descargarlo.
- **Solo en el código:** existe y pasa sus pruebas, pero ningún instalador lo trae.
- **Pendiente:** no está hecho o no se ha comprobado.

Una prueba automática no demuestra que algo funcione con cuentas, micrófonos o equipos
reales. Los informes fechados describen su propio momento.

[← Índice de documentación](README.md)
