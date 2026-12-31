# Changelog

## 0.4.2 — 2026-12-30

### Añadido
- **Me rindo.** Termina la partida y gana el rival. Pide confirmación antes, y si juegas
  contra Iris se lo cuenta. Entre dos personas se rinde quien tiene el turno. «Deshacer»
  la recupera.

### Corregido
- Al deshacer un final y volver a terminar, la tarjeta del resultado sale otra vez.
- La guía pide a Iris un archivo nuevo para cada jugada. Al repetir el de la jugada
  anterior, el motor de IA lo rechazaba: la pieza se movía, pero el chat decía «Hubo un
  problema al guardar un archivo».
- «Avisar a Iris» y el widget escriben la última jugada con las mismas letras que la
  lista de jugadas (Dh5, no Qh5). La guía pide lo mismo a Iris en sus comentarios.

## 0.4.1 — 2026-12-26

### Corregido
- **Iris no recibía sus jugadas legales** (`legal_uci` le llegaba siempre vacío) y tenía
  que adivinar. Ahora las recibe, y una `nota` le dice cuándo la partida no es contra ella.
- Si la IA llama a una operación con un dato mal puesto, ahora recibe el motivo en
  palabras y se corrige. Antes solo le llegaba «ValueError».
- Si Iris empieza una partida desde el chat, la ventana abierta se entera sola.
- Los caballos se distinguen mejor: más luz y tamaño parecido al de las otras piezas.
- La ventana estrecha se puede recorrer y no corta los menús.
- El widget dice «Turno de las blancas» o «Turno de las negras» y su botón se lee.

### Añadido
- Jugar solo con el teclado y estado de la partida para lectores de pantalla.
- La pista explica la jugada en palabras.

### Guía para la IA
- La guía de la app avisa a la IA de que no la edite. En un repaso automático el
  motor de IA la cambiaba, y después la Iris Store ya no dejaba actualizar la app.

## 0.4.0 — 2026-11-26

### Cambiado
- **Tablero de frente y más grande.** La cámara arrancaba girada 45°, así que
  el tablero se veía como un rombo pequeño. Ahora mira desde el lado de quien
  juega (o desde el de las negras), más alta y con menos margen.
- **Barra en una sola fila.** «Nueva partida» (rival, color, nivel y
  «Empezar») y «Vista» (piezas, tablero, «Vista desde arriba», «Centrar
  vista», «Copiar partida») se abren como menús. A mano quedan las acciones de
  la partida: tomar o ceder el control (solo contra Iris), «Reiniciar
  partida», «Deshacer» y «Pista». Escape o tocar el tablero cierran el menú.
- **Jugadas en dos columnas** con notación española (R, D, T, A, C) y la
  última jugada resaltada. El comentario de cada jugada va debajo, con quién
  lo hizo (Tú, Iris o Rival).
- La skill pide a Iris contestar en una o dos frases con personalidad, porque
  su respuesta se dice en voz alta, y recomienda «Permitir siempre esta
  operación» en el aviso en lugar de abrir todas las acciones de apps.

### Añadido
- **Coordenadas** a–h y 1–8 en el borde del tablero, del lado de quien mira.
- **Piezas que se deslizan** al mover; el caballo salta. Solo con la ventana
  visible: oculta no pide cuadros.
- **El rey en rojo** cuando está en jaque.
- **Vista desde arriba**, casi cenital.
- **Panel de Iris** contra Iris: lo último que dijo con su jugada, o «Está
  pensando su jugada…» desde que se la avisa hasta que mueve.
- **Capturas** de cada bando con la ventaja de material (+N).
- **Tarjeta final** sobre el tablero: «Jaque mate», «Ahogado» o «Tablas», con
  «¡Ganaste!», «Ganó Iris», «Ganó el rival» o «Ganan las blancas/negras», y
  los botones «Revancha», «Copiar partida» y «Ver el tablero».
- Pruebas Node del panel (`tests/js/panel.test.mjs`).

## 0.3.2 — 2026-10-29

### Corregido
- **Desplegables en blanco en IRIS (Windows):** el tema se detectaba mal.
  `readTheme` miraba solo el RGB de `--os-panel` e ignoraba el alfa, y el
  panel de vidrio de IRIS es blanco casi transparente, así que la ventana se
  creía en tema claro. En tema claro el `select` usaba un fondo rosa muy
  claro con el texto claro del host: blanco sobre rosa (contraste ≈ 1).
  Ahora el tema sale primero del color del texto, luego del panel solo si es
  opaco, y si no hay datos es oscuro. El lector de colores entiende `#rgba`,
  `#rrggbbaa`, `rgb()` con espacios y `/`, `hsl()` y `color(srgb …)`, y ya no
  falla con valores como `initial`.
- Los desplegables usan colores fijos que no dependen del host (oscuro
  `#f4eefa` sobre `#1e1626`; claro `#1d1626` sobre blanco), con
  `appearance: none`, flecha propia, `-webkit-text-fill-color` y
  `opacity: 1`.
- El tablero 3D también recibe el tema correcto con el panel de vidrio.

### Añadido
- **«Reiniciar partida»** en el grupo PARTIDA: mismo rival, color, nivel y
  estilos. Con una partida empezada pide confirmación en línea («Sí,
  reiniciar» / «No», o Escape). Contra Iris, ese clic le manda un
  `askIris` corto («Reinicié la partida de ajedrez; empezamos de nuevo…»)
  con `event: "restart"`, `game_id`, `restarts`, `fen` y el color de Iris;
  sin conexión o con rechazo lo dice en el aviso.
- Operación `restart` (`audience: "ui"`, sin argumentos) y campos
  `game_id`, `restarts`, `restarted_ms`, `restarted_by` en el estado.
  `new_game` sube `game_id` y pone `restarts` a cero.
- Pruebas: Python (reinicio, audiencia), Node (aviso de reinicio, colores,
  tema) y smoke (perfiles de vidrio y sin variables, reinicio).

## 0.3.1 — 2026-10-29

### Corregido
- **Desplegables ilegibles en IRIS (Windows/Chromium):** `select` heredaba el
  texto claro y tenía fondo transparente, así que la lista abierta salía
  blanco sobre blanco y solo se leía la opción resaltada. Ahora `select` y
  `option` tienen fondo opaco y color de texto explícitos (acento del tema
  sobre un color sólido) y `color-scheme: dark` o `light` según el tema que
  detecta la ventana.
- «Avisar a Iris» ya no muestra «(refused)»: enseña el motivo que da IRIS
  («Iris no lo aceptó: …»), sin conexión dice «Iris no está conectada ahora;
  revisa el chat.» y una excepción sale como «No se pudo enviar: …».

### Añadido
- `check_package.py` comprueba la descripción (≤ 80 caracteres), el acento
  (`cyan`, `magenta` o `amber`) y que la skill no tenga saltos CRLF.
- Pruebas: textos de «Avisar a Iris» en Node; en el smoke, modos `offline` y
  `refused` y estilos calculados de los desplegables en los dos temas.
- Pruebas robustas en Windows (CRLF en la salida de Python y al editar la
  skill).

## 0.3.0 — 2026-10-28

Adaptación a la ampliación del 28 de octubre del SDK 2 (fuente posterior a
QA17; `sdkVersion` sigue en 2). Requiere un Iris que la incluya: los
instaladores QA15–QA17 no la traen y su validador rechaza los campos que no
conoce, así que lo más probable es que no acepten `audience` en `app.json`
(no comprobado en Windows).

### Añadido
- **`audience` en cada operación de `app.json`.** `get_state`, `move`,
  `new_game`, `export_pgn` y `hint` quedan en `all` (las usan la ventana e
  Iris). `undo`, `set_control` y `set_style` quedan en `ui`: son botones de la
  ventana y ya no entran en el catálogo de Iris; Core rechaza que Iris las
  pida antes de ejecutar el backend.
- **Botón «Avisar a Iris»** en el aviso de turno de Iris, que sustituye al
  texto «Escríbele a Iris en el chat: «te toca»». Llama a
  `context.askIris({ text, data })` desde el `click` del botón (ratón, Enter o
  Espacio cuentan como un solo envío), con el texto y los datos preparados al
  pintar el turno: texto de 1–300 caracteres que no empieza por «/» y datos
  `{ app, ply, fen, iris_color, side_to_play, control, last_move_uci,
  last_move_san, check, legal_count }` de menos de 4096 bytes medidos como
  Core. Muestra «Enviando…», «Mensaje enviado a Iris.», «Envío cancelado.» o
  el error, y el estado se limpia en cada jugada nueva. No se llama nunca
  desde timers, sondeos ni respuestas del backend.
- **Compatibilidad hacia atrás en la ventana:** si `context.askIris` no
  existe (QA15–QA17), vuelve el texto «Escríbele a Iris en el chat: «te
  toca»» y el estado dice «escríbele en el chat».
- **`navigate(payload)`** en el controlador de la ventana. Acepta solo
  `{ view: 'game' }` (refresca la partida) o `{ action: 'new_game', opponent? }`
  (preselecciona el rival y lleva el foco a «Nueva partida» sin empezarla,
  porque borraría la actual). Cualquier otra forma devuelve `false` y deja
  un aviso. Si llega antes de `mount()` (ventana aún cargando), se aplica al
  montar.
- **Widget:** «Abrir» llama a `openApp('iris-chess', { view: 'game' })`, y en el
  turno de Iris dice «Le toca a Iris».
- `ui/sdk.js`: medición de bytes idéntica a
  `json.dumps(valor, ensure_ascii=True)` de Python y reglas de `askIris`.

### Cambiado
- **El backend usa `context.caller`.** Con origen conocido, `move` exige que
  `by` coincida con quien llama: Iris solo juega con `by: "ia"` y la ventana
  solo con `by: "humano"`. Si no coincide devuelve
  `error: "origen_no_coincide"` y no juega. Sin `caller` (Iris anterior a la
  ampliación) se mantiene el comportamiento de 0.2.x. El argumento `by` se
  conserva porque todos los argumentos declarados son obligatorios.
- **Skill:** ya no menciona `undo`, `set_control` ni `set_style`. Explica el
  mensaje de «Avisar a Iris» y el nuevo error, y aclara que ceder o tomar el
  control es cosa de la persona.
- `get_state` recorta su respuesta con la misma medida que Core (separadores
  por defecto) en lugar de la compacta.

### Pruebas
- `tests/core_emulator.py` asigna `context.caller` y aplica `audience` como
  Core. `bridge.py` acepta `caller` en cada petición.
- Nuevo `tests/test_caller.py` (8 pruebas: audiencias de la ficha, Iris no
  puede llamar operaciones `ui`, Iris no puede jugar como persona ni la
  ventana como Iris, modo sin origen).
- Nuevo `tests/js/sdk.test.mjs` (Node): bytes iguales a Python, también con
  acentos, emoji, controles y decimales; límites de `askIris`; `navigate`;
  datos de «Avisar a Iris».
- `check_package.py` valida `audience` (solo `all`, `ui` o `iris`, como
  texto), rechaza claves de operación no documentadas y avisa si la skill
  menciona una operación `ui`. Con 5 pruebas nuevas en `test_package.py`.
- Smoke: `audience`/`caller` con el backend real, «Avisar a Iris» por clic,
  Enter y Espacio (un envío por gesto), estados enviado, cancelado y error,
  ningún envío desde el sondeo, texto antiguo sin `askIris`, `navigate()`
  (incluso antes de `mount()`) y `openApp` del widget con datos. Capturas
  18–23.

## 0.2.2 — 2026-10-28

### Corregido
- **Instalación rechazada por el validador de IRIS** («`ui/main.js`: falta el
  módulo o no exporta `createApp()`» y lo mismo con `createWidget()` en
  `ui/widget.js`). Las versiones 0.1.0–0.2.1 usaban `export default function
  mount(root, context)`, que el host de IRIS no carga.
- **`ui/main.js`** exporta ahora `createApp(context)` con nombre y devuelve el
  controlador `{ mount(root), refresh(), setVisibility({ visible }), dispose() }`.
  La vista se construye en `mount` dentro de un contenedor propio
  (`.ic-root`); ya no se cambia la clase del `root` que da el host.
- **`ui/widget.js`** exporta `createWidget(context)`, toma el contenedor de
  `context.root` y devuelve `{ setVisibility, configure, dispose }`. Hace una
  lectura al crearse y solo sondea (cada 8 s) mientras está visible.
- **Ciclo de vida:** con la ventana oculta no queda ningún intervalo ni frame
  pedido. `dispose()` (idempotente, también al abortar `context.signal`)
  para los intervalos de tema y de sondeo, desconecta el `MutationObserver`
  y el `ResizeObserver`, quita las escuchas del canvas, borra buffers,
  shaders y programa WebGL, libera el contexto con `WEBGL_lose_context` y
  vacía la raíz. El proyecto no usa texturas ni framebuffers. Las respuestas
  que llegan después de `dispose` o de ocultar la ventana se descartan.
- **Tablero 3D:** se dibuja solo cuando algo cambia (un único
  `requestAnimationFrame` pendiente como mucho), en lugar de un bucle de
  frames continuo que comprobaba si hacía falta redibujar. Los cambios de
  tamaño los detecta un `ResizeObserver`. Al cambiar de estilo de piezas se
  borran los buffers de las mallas anteriores (antes se perdían).

### Pruebas
- `tests/smoke/harness.html` carga como IRIS: `import { createApp }` →
  `mount(root)` → `dispose()`, e `import { createWidget }` →
  `setVisibility(false/true)` → `dispose()`. Cuenta los intervalos, timeouts,
  frames, observadores, escuchas globales y contextos WebGL creados por
  `ui/*.js`.
- Paso nuevo de humo: con la ventana visible hay 2 intervalos y 1 timeout;
  con todo oculto, 0; tras `dispose` doble, 0 recursos vivos y el contexto
  WebGL perdido; un segundo montaje funciona y también queda en 0. Una
  prueba de mutación (quitar `ro.disconnect()`) hace fallar este paso.
- `tests/check_package.py` comprueba que la entrada de la ventana exporta
  `createApp` y la de cada widget `createWidget` con nombre (un
  `export default` solo no vale). Con el ZIP 0.2.1 da los mismos dos errores
  que el validador oficial. Pruebas propias en `tests/test_package.py`.
- Capturas nuevas: `15-host-app-y-widget`, `16-widget`, `17-remontada`.

### Documentación
- README y TESTING describen el contrato `createApp` / `createWidget`. El
  README tenía la versión desactualizada (0.2.0) y una orden de
  empaquetado que metía una carpeta superior; se corrigen.

## 0.2.1 — 2026-10-27

### Corregido
- **Estado / etiqueta:** «Turno de Iris» / «Juega Iris» solo cuando
  `side_to_play=ia` **y** `control=ia` (Iris conserva el control en el turno
  humano; eso ya no se lee como su turno).
- **Búsqueda sin SAN:** `make_uci` / `unmake` aplica jugadas en el árbol sin
  generar SAN ni listas legales con notación. Contador de prueba: 0 llamadas
  SAN dentro de la búsqueda. Niveles 4 y 5 alcanzan más profundidad que el 3
  y gastan menos tiempo por nodo.
- **Azar del rival:** el sorteo entre jugadas «casi iguales» solo en niveles
  1–2 (en 3+ las cotas αβ no son puntuaciones exactas y podían colar un
  blunder). Prueba: peón come dama colgando en L3+.
- **Inicio vs Iris:** `new_game` con `opponent=iris` pone `control=ia` al
  instante (se corrige la línea no-op). El tablero no ofrece legales ni deja
  mover las piezas de Iris hasta «Tomar el control».
- **PGN:** `export_pgn` calcula el resultado final (`1-0` / `0-1` / `1/2-1/2`)
  en lugar de dejar `*`.
- **32 KiB:** si la respuesta se pasa (p. ej. comentarios con muchos emojis),
  se recortan comentarios y la cola `history_tail`.
- **Deshacer tras mate humano:** la UI pide 1 ply si el último movimiento fue
  de la persona (antes quitaba de más vs rival).
- **Prueba de mate vs builtin:** usa rival `builtin` de verdad.
- **Skill:** se quita la referencia a `guia-sdk2.md`; se indica ajustar
  «Acciones de apps de IRIS OS» → Permitir en el Centro de capacidades.

### Documentación
- CHANGELOG 0.2.0: se aclara que «sin SAN en el árbol» no era cierto aún
  (quedó para 0.2.1).


## 0.2.0 — 2026-10-27

### Corregido
- **Límite de 128 elementos:** `legal` e `history` ya no se devuelven como
  listas largas. Las jugadas legales van en `legal_uci` (cadena) + `legal_count`;
  el historial completo en `moves_san` (cadena) y una cola `history_tail` ≤ 40.
  Partidas de 150+ plies y posiciones con 218 legales pasan el emulador.
- **Control vs Iris:** una jugada humana en *su* turno ya no quita `control=ia`.
- **Rival integrado:** se guarda la jugada humana *antes* de buscar; búsqueda
  con presupuesto duro (~0.35–7.5 s según nivel), MVV-LVA, alfa-beta, tabla de
  trasposiciones, profundización iterativa y un poco de azar entre jugadas
  casi iguales. (La generación SAN en el árbol se eliminó en 0.2.1.)
- **Deshacer vs builtin:** vuelve al turno humano también jugando negras o
  tras un jaque mate; si el tablero queda vacío con negras, el rival reabre.
- **Consumo:** el canvas solo se redibuja al cambiar cámara/estado/tamaño;
  `get_state` usa FEN + `pos_keys` (sin rejugada); el widget sondea cada 8 s
  y solo si la pestaña está visible.

### Cambiado
- Banner cuando toca Iris: «Escríbele a Iris en el chat: «te toca»» (las apps
  no pueden escribir al chat).
- Barra superior agrupada («Nueva partida» con Empezar, «Partida», «Vista»);
  las preferencias de rival/color/nivel no se reinician al refrescar.
- Diálogo real de promoción (dama/torre/alfil/caballo); sin atajos inventados.
- Textos de pie y panel en español amigable (sin jerga de desarrollo).
- Skill: ciclo «sigue jugando mientras te toque» + `get_state` tras cada
  jugada; campos `legal_uci` / `moves_san` / `history_tail`.

## 0.1.0

Primera entrega: reglas completas, rival minimax, piezas procedurales,
temas IRIS, skill y empaquetado SDK 2.
