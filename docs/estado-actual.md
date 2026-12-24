# Estado actual de IRIS OS

Revisión: **2026-12-24**.

Este es el documento que dice qué versión hay y qué trae. El
[README](../README.md) nombra solo la beta publicada; las demás guías enlazan
aquí en lugar de repetir números.

| | Qué es | Dónde está |
| --- | --- | --- |
| **Publicado** | IRIS OS **0.9.15 beta** (QA36), del 24 de diciembre de 2026 | [Página de descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.15-beta.qa36) y «Buscar actualizaciones» dentro de Iris |
| **Solo en el código** | Los cambios hechos después de esa versión | Todavía en ningún instalador |
| **Pendiente** | Lo que falta probar, decidir o hacer | [Más abajo](#pendiente) |

## Publicado: 0.9.15 beta

Es una versión preliminar para Windows 10 y 11 de 64 bits. El instalador no lleva
firma digital, así que Windows puede mostrar un aviso de SmartScreen.

**Qué contiene:**

| Componente | Versión |
| --- | --- |
| Iris | 0.9.15 beta, ID `fdcedd6c` |
| Desktop Companion | 0.1.21 |
| Motor de IA | Hermes Agent 1.0.0 (`2e0157dd`), con cuatro parches revisados y el plugin oficial `google` (Gemini, solo con clave de API) |
| Control del equipo | cua-driver 0.52.0 |
| Lector de RAR y 7z | 7-Zip 26.06 |
| Avatar | IRIS, revisión 17 |
| Animaciones | 95 |

**Comprobado antes de publicar:** 7445 pruebas de Python y 2135 de JavaScript, sin
fallos, y la verificación del contenido del instalador.

**Sin comprobar todavía en esta versión:** un PC modesto, el Narrador de Windows, el control
del equipo con un modelo real, Gmail y Google Calendar con una cuenta real de Nous, y el uso
por personas que no conocen el proyecto.

### Qué añadió

**Primer uso**
- Botón **Configura tu IA** cuando falta elegir proveedor, y textos más claros.
- Un perfil nuevo empieza con Chat, Calendario, Correo, IRIS Player, Theme Studio e
  Iris Store. Las apps técnicas quedan juntas en **Aplicaciones › Avanzado**.
- «IRIS Marketplace» pasa a llamarse **Habilidades de IA**.
- **Usar la voz de Windows** si la voz por internet falla.
- El asistente avisa si sales del paso de la IA sin guardarla.

**Chat**
- Las respuestas largas empiezan a verse y a oírse en unos dos segundos con la voz de Microsoft:
  Iris prepara el resto mientras habla.
- Mientras Iris responde se ve **Pensando…**, qué está usando y cuánto lleva, con un botón
  **Detener** que para solo esa respuesta.
- Después de **Detener**, tu siguiente mensaje le dice a la IA qué paraste, para que no lo repita.
- Tus preguntas se ven en todas las ventanas de IRIS y siguen ahí si recargas a media respuesta.
- Una rutina que se repetiría sin parar («cada 0 minutos») se rechaza con una explicación.
- Los archivos que adjuntas se ven como una ficha con su nombre y tamaño, no con todo su contenido.
- El chat ya no se queda vacío al girar la rueda del ratón, y tiene más sitio en la ventana de fábrica.
- La voz gratuita de Fish Audio usa **S3 Pro Free**, el modelo que reemplazó al anterior. Tu voz y tu
  clave siguen igual; también puedes elegir S3 Pro, de pago.

**Centro de control**
- Diseño nuevo: ocho iconos con su estado, el apartado abierto debajo y una sola barra de desplazamiento.
- Sigue los colores, las letras y la transparencia que elijas en Theme Studio.

**Fiabilidad**
- Si el motor de IA se cae, IRIS lo reinicia solo. Tras cinco intentos muestra un aviso con
  **Reiniciar motor**.
- Si una conexión se corta justo al entrar, IRIS sigue respondiendo. Antes podía quedarse encendida
  sin contestar hasta reiniciarla.
- Los errores dicen qué pasó y qué hacer.
- Una configuración, un historial del chat o una lista de animaciones que se dañen se guardan
  aparte y se avisa en la Bandeja. Antes, algunos de esos daños impedían abrir IRIS.
- Si el servicio de IA falla o no hay internet, Iris lo explica en cerca de un minuto, no en cinco.
- Cuando el motor de IA pide permiso para una orden delicada del chat, sale una ventana con
  **Permitir una vez** o **No**.
- Si el servicio de IA falla, el chat avisa enseguida de que se está intentando otra vez.
- Un corte de luz ya no se cuenta como una caída del motor de IA.
- Si se pierde la imagen 3D, IRIS la recupera o ofrece **Volver a cargar**.

**Rendimiento**
- Primer arranque más corto, con porcentaje de carga. En el PC del desarrollador bajó de
  10,1 a 5,6 segundos; falta medirlo en un equipo modesto.
- Iris aparece mientras su IA todavía se prepara, y lo dice. Lo que escribas mientras tanto espera y
  se responde solo.
- Sugerencia única de la calidad **Ahorro** si la habitación va lenta.

**Accesibilidad**
- **Tamaño del texto:** Normal, Grande y Muy grande.
- Avisos para lectores de pantalla, más contraste y más uso con el teclado.

**Seguridad y privacidad**
- IRIS ya no busca, ofrece ni instala habilidades de skills.sh ni de ClawHub, y rechaza las que
  investigadores de seguridad señalaron por robar contraseñas. Si ya tienes alguna, lo avisa.
- En Habilidades de IA, el botón copia un mensaje para que la IA revise la habilidad antes de
  instalarla y espere tu respuesta.
- El motor de IA ya no tiene en cuenta la carpeta `C:\etc\hermes`, que otra cuenta del mismo PC podía
  crear para cambiar tu IA, tus aprobaciones o el navegador.
- Si se dañan tus permisos, IRIS abre igual y conserva lo que habías bloqueado.
- Las claves de voz guardadas quedan protegidas por Windows.
- El motor de IA solo escucha dentro del PC, también con el acceso desde la red local activo.
- Otras páginas no pueden mostrar IRIS dentro de ellas.
- Borrar una app junto con sus datos se confirma en una ventana de Windows.
- El desinstalador puede borrar también los datos de las ventanas de Iris.

**Cuentas**
- Todas las apps que enlaces en Nous se ven en **Conexiones**, con **Dejar de usar en IRIS**.
- El chat puede leer Gmail y Google Calendar a través de Nous.

**Avatar**
- En los avatares que traes tú, las manos se juntan en los gestos que lo piden (corazón, aplausos,
  perdón) y los dedos no se deforman. Algún gesto puede verse menos fino que en IRIS.
- Revisión 17: retoques en la textura, la boca y las cejas, y manos que se cierran sin que la
  piel de los nudillos se abra.
- El gesto de corazón, rehecho.
- El flequillo ya no se mete en la frente con la brisa.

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
| 0.9.13 (QA34) | 2026-12-16 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.13-beta.qa34) |
| 0.9.12 (QA33) | 2026-12-03 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.12-beta.qa33) |
| 0.9.11 (QA32) | 2026-12-01 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.11-beta.qa32) |
| 0.9.10 (QA31) | 2026-11-28 | [Novedades y descarga](https://github.com/cristian6513/Project_Iris/releases/tag/v0.9.10-beta.qa31) |
| Anteriores | noviembre de 2026 y antes | [Todas las versiones](https://github.com/cristian6513/Project_Iris/releases) |

## Cómo leer este documento

- **Publicado:** cualquiera puede descargarlo.
- **Solo en el código:** existe y pasa sus pruebas, pero ningún instalador lo trae.
- **Pendiente:** no está hecho o no se ha comprobado.

Una prueba automática no demuestra que algo funcione con cuentas, micrófonos o equipos
reales. Los informes fechados describen su propio momento.

[← Índice de documentación](README.md)
