# Documentación de IRIS OS

Aquí están las guías de uso y de desarrollo, y después los registros técnicos.

**¿Qué versión hay y qué trae?** Solo lo dice el [estado actual](estado-actual.md): lo
publicado, lo que está solo en el código y lo pendiente. Las demás guías describen el código
de este repositorio, que puede ir por delante de la versión que tienes instalada.

## Para usar IRIS

| Necesito… | Guía |
| --- | --- |
| Leer la ayuda que viene con Iris | [Manual integrado](../wizard/ui/help.html) |
| Instalar, comprobar requisitos o desinstalar | [Instalación y primeros pasos](guides/getting-started.md) |
| Saber qué puede hacer Iris | [Funcionalidades](guides/features.md) |
| Elegir proveedor, voz, personalidad o avatar | [Configuración](guides/configuration.md) |
| Iniciar sesión en un proveedor de IA | [Acceso a proveedores](guides/provider-login.md) |
| Cambiar el modelo del chat o de visión | [Modelos](guides/models.md) |
| Hablar con el micrófono o activar a Iris por voz | [Micrófono y activación por voz](guides/manual-voice.md) |
| Decidir qué puede usar Iris | [Permisos](guides/capability-permission-center.md) |
| Entender qué sale de tu PC y qué no | [Privacidad y seguridad](guides/privacy-security.md) |
| Abrir la cámara o pedirle que mire algo | [Cámara y asistencia visual](guides/camera.md) |
| Conectar Google u otras cuentas | [Conexiones](guides/google-connections.md) |
| Ver eventos y recordatorios | [Calendario](guides/calendar.md) |
| Leer el correo | [Correo](guides/mail.md) |
| Crear reglas que se ejecutan solas | [Automatizaciones y Bandeja](guides/automations.md) |
| Dejar a Iris un encargo largo | [Tareas en segundo plano](guides/async-agents.md) |
| Hablar con Iris por WhatsApp, Telegram u otro canal | [Mensajería](guides/messaging.md) |
| Instalar apps o plugins | [Iris Store](guides/iris-store.md) |
| Ordenar el inicio y encontrar una app | [Inicio y aplicaciones](guides/desktop-home.md) |
| Añadir widgets | [Widgets](guides/widgets.md) |
| Cambiar temas y transiciones | [Temas](guides/theme-studio.md) y [transiciones](guides/theme-transitions.md) |
| Escuchar música | [IRIS Player](guides/iris-player.md) |
| Recorrer la habitación, Mimos y Vida propia | [Habitación 3D](guides/room.md) |
| Tener a Iris en una ventana flotante | [Desktop Companion](guides/desktop-companion.md) |
| Administrar perfiles y conversaciones | [Perfiles y sesiones](guides/continuity-center.md) |

## Para crear y colaborar

| Necesito… | Guía |
| --- | --- |
| Preparar el entorno, pasar pruebas o publicar | [Desarrollo y publicación](guides/development.md) |
| Entender los componentes y flujos | [Arquitectura](guides/architecture.md) |
| Construir tu propio instalador Windows | [Compilar desde fuente](guides/build-from-source.md) |
| Crear una app externa con Python, acciones o widgets | [SDK comunitario y Contador](guides/community-apps-python.md) |
| Aportar una app o un servicio al proyecto | [Contribuir aplicaciones](guides/contributing-apps.md) |
| Ver un ejemplo de app, widget y skill | [Player](../apps/player/README.md) |
| Añadir gestos y expresiones | [Animaciones](guides/iris-animations.md) |
| Entender la aplicación principal de Windows | [Iris Desktop](../desktop/README.md) |
| Saber cómo se actualiza el motor de IA | [Actualizaciones de Hermes](guides/hermes-updates.md) |
| Preparar los recursos web de una compilación | [Exportación web](guides/local-web-build.md) |
| Mantener las copias limpias para GitHub | [Repositorios de publicación](guides/publication-repositories.md) |
| Revisar cómo se compilan la consola y el lector de RAR | [Consola privada](guides/private-shell-build.md) y [lector de archivos](guides/archive-tool-build.md) |

## Origen y licencias

| Necesito… | Guía |
| --- | --- |
| Consultar las licencias de los componentes incluidos | [Licencias de terceros](guides/licenses.md) |
| Saber qué recursos artísticos vienen de terceros | [Recursos artísticos](guides/art-credits.md) |
| Conocer el origen de Alice e IRIS | [Historia e inspiración](guides/project-history.md) |

## Registros técnicos

Estos documentos conservan decisiones, investigación y riesgos. Los informes
fechados describen la revisión que probaron; sus conteos y «siguientes pasos»
no son un estado vivo. El plan coordinador registra el alcance y la aceptación;
el [estado actual](estado-actual.md) facilita la lectura de las últimas entregas.

- Historial del estado de IRIS OS hasta el 22 de diciembre de 2026 (informe interno no distribuido)
- Compilación de QA36, 0.9.15 (informe interno no distribuido)
- Compilación de QA34, 0.9.13 (informe interno no distribuido)
- [Plan para subir la puntuación de la auditoría del 17 de noviembre](iris_plan_auditoria_2026-11-17.md)
- QA24 y mejoras posteriores (informe interno no distribuido)
- QA22: construcción, comprobaciones y límites (informe interno no distribuido)
- Cambio de voz en vivo: revisión y cierre (informe interno no distribuido)
- Rutinas de sala, Companion y teletransporte (informe interno no distribuido)
- Avatar V12 y alcance de su revisión (informe interno no distribuido)
- Actualización documental y NeuroMapa del 2026-11-06 (informe interno no distribuido)
- [Documento maestro de producto y arquitectura](iris_os_master.md)
- Medición del avatar Ligera v10: rendimiento, memoria y alcance (informe interno no distribuido)
- [Ideas diferidas: cuenta Iris, créditos y Android](iris_future_services_notes_2026-10-26.md)
- Actualización documental del 2026-10-16 (informe interno no distribuido)
- Actualización de manual, guías y NeuroMapa del 2026-10-26 (informe interno no distribuido)
- Nous en la VM de QA16: causa TLS confirmada y corrección en fuente (informe interno no distribuido)
- Canales: campos opcionales, requisitos y ayuda de Telegram (informe interno no distribuido)
- QA 4: donaciones, voz, cámara, correo y diagnóstico de Calendario (informe interno no distribuido)
- Capturas de pantalla a petición y límite de FPS (informe interno no distribuido)
- Iris decide mirar: foto o captura pedida por el modelo, una por turno local (informe interno no distribuido)
- Tareas en segundo plano: Iris delega encargos largos y sigue conversando (informe interno no distribuido)
- A08: plan coordinador por entregas — distribución Windows y ampliaciones posteriores (informe interno no distribuido)
- F09: kit de apps propias y contribuciones — diseño por etapas (informe interno no distribuido)
- [Modo juego en el Companion: plan y fases 1–3](iris_plan_modo_juego_2026-11-21.md)
- Modo juego: implementación de fase 1 y validación de Codex (informe interno no distribuido)
- Modo juego: comentarista automático, fase 2 y evidencia (informe interno no distribuido)
- Modo juego: atajos, memoria y globo, fase 3 (informe interno no distribuido)
- [Guía general de pruebas: HTML sin conexión](qa/iris_pruebas_funcionales_2026-11-22.html) · [Markdown](qa/iris_pruebas_funcionales_2026-11-22.md)
- [Ampliación de Iris Store: alcance de Python, acciones y skills](iris_store_python_skills_plan_2026-10-23.md)
- Iris Store SDK 2: implementación en fuente, pruebas y límites (informe interno no distribuido)
- F10: conexiones Google — correcciones de la revisión de Codex (informe interno no distribuido)
- F10: QA aislada con dos cuentas reales de Google (informe interno no distribuido)
- F10: configuración con tu propio cliente OAuth (informe interno no distribuido)
- F11: Calendario, estado compartido y recordatorios (informe interno no distribuido)
- F12: escritorio personalizable y widget Calendario (informe interno no distribuido)
- F13: bandeja y lectura local de Gmail (informe interno no distribuido)
- F13: lectura del cuerpo completo en texto (informe interno no distribuido)
- F14: clasificación opcional de correo; pruebas y límites (informe interno no distribuido)
- F15: preparación manual de reuniones, fuentes y consentimiento (informe interno no distribuido)
- F16: transcripción provisional de voz manual y Wake (informe interno no distribuido)
- [Cajón de apps e inicio personalizable: diseño solicitado](iris_desktop_personalization_plan_2026-10-17.md)
- Escritorio personalizable: implementación y validación (informe interno no distribuido)
- Inicio: Calendario compacto, arrastre, navegación y fuentes WOFF2 (informe interno no distribuido)
- Cabecera compacta, idioma y dock del escritorio: implementación y validación (informe interno no distribuido)
- Asistente: historial de la reestructuración; apariencia inicial y cinco pasos en QA16 (informe interno no distribuido)
- KittenTTS: evaluación y mediciones, sin integración (informe interno no distribuido)
- [Kit de conexiones compartidas entre apps: diseño para futuros servicios como Notion](iris_connections_sdk_plan_2026-10-17.md)
- [Plan técnico del Desktop Companion](iris_desktop_companion_plan.md)
- [Vision V2: contratos, notificaciones, regreso y ajustes locales — pasos 1 a 6](vision_v2_contracts.md)
- [Investigación de voz y presencia digital](iris_voice_research_update_2026-07-30.md)
- [Plan del bridge WebRTC](webrtc_bridge_plan.md)
- Interacción de Inicio: menús, pulsación prolongada y galería (informe interno no distribuido)
- [Theme Studio: diagnóstico y diseño de la ampliación](iris_theme_studio_extension_plan_2026-10-18.md)
- [Auditoría de limpieza y compatibilidad legacy](iris_cleanup_audit.md)
- Auditoría de código sin usar y mejoras (2026-10-02) (informe interno no distribuido)
- [Guía interna legacy de mantenimiento](iris_hermes_os_guide.md) — registro
  histórico; puede mencionar rutas anteriores.

## Convenciones

- **Implementado en fuente** significa que existe código; no demuestra que el
  instalador usado lo contenga.
- **Incluido en un candidato** identifica un artefacto concreto y su versión.
- **Validado** indica el alcance de pruebas descrito en su informe; no equivale
  a una release pública aprobada.
- **Opcional** significa que requiere consentimiento, hardware, cuenta o
  dependencia adicional.
- **Experimental** significa que puede cambiar y no debe presentarse como una
  promesa estable.
- Hermes es el motor de agente. IRIS es la experiencia, identidad y conjunto de
  superficies que se conectan con él.

[← Volver al README principal](../README.md)
