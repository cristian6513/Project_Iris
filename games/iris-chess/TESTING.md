# Pruebas de Iris Chess 0.4.2

## Verificación 0.4.1 — 2026-12-26

- Python: 62 pruebas, 0 fallos. JavaScript: 28 pruebas, 0 fallos. Recorrido en navegador: sin fallos.
- Instalada y actualizada desde Iris Store en el escritorio real de IRIS 0.9.15 (perfil de prueba),
  conservando los datos de la versión anterior.
- La parte de Iris se usó con un modelo de IA real.

Todas corren en local y sin internet.

```bash
cd iris-chess
python3 -B -m unittest discover -s tests -p 'test_*.py'   # reglas + backend
node --check ui/main.js ui/board3d.js ui/pieces.js ui/math.js ui/model.js ui/widget.js ui/sdk.js
node --test tests/js                                        # medida de Core, askIris, navigate, textos de «Avisar a Iris»
python3 tests/check_package.py .
NODE_PATH=<ruta a playwright-core>/node_modules SHOTS_DIR=../shots-iris-chess \
  node tests/smoke/smoke.mjs
```

## Qué cubren

- `test_chess.py`: perft (start 20/400/8902/197281, Kiwipete 48/2039/97862,
  pos3 14/191/2812/43238), enroque, al paso, promoción, mate del pastor,
  ahogado, deshacer + PGN, desambiguación SAN.
- `test_backend.py` (vía `tests/core_emulator.py`, mismos límites que Core):
  partida nueva, jugada + comentario + respuesta builtin, prioridad humana
  sobre IA, control Iris (mantener / interrumpir), deshacer (incl. negras y
  mate), estilos + PGN, pista, persistencia, args obligatorios, persona con
  negras (builtin abre), **partida 150+ plies** (listas ≤128, wire ≤32 KiB),
  posición con **218 legales** vía `legal_uci`, Iris arranca con control,
  PGN con resultado final, cola 32 KiB con emojis, mate vs builtin real.
- `test_caller.py` (emulador con `caller` y `audience`): audiencias de la
  ficha; Iris no puede llamar `set_style`, `set_control` ni `undo` (Core las
  rechaza sin tocar el estado); la ventana sí; Iris solo juega con `by: "ia"`
  y la ventana con `by: "humano"` (`origen_no_coincide`); sin origen se usa
  `by` como en 0.2.x; `check_audience`.
- `tests/js/sdk.test.mjs` (Node): `sdkJsonBytes` da los mismos bytes que
  `json.dumps(ensure_ascii=True)` de Python (acentos, emoji, controles, DEL,
  decimales y exponentes; ñ = 6 bytes y 😀 = 12); reglas de `askIris`;
  `parseNavigate`; `buildAsk` dentro de límites. Lee la salida de Python
  con `\r?\n` (en Windows `print` escribe CRLF).
- `tests/js/model.test.mjs` (Node): textos de «Avisar a Iris» —enviado,
  cancelado, «Iris no está conectada ahora; revisa el chat.», motivo de IRIS
  («Iris no lo aceptó: …», campos `message`/`detail`/`error`/`reason_text`),
  nunca «(refused)», y el prefijo «No se pudo enviar:» si askIris lanza.
- `test_ai.py`: búsqueda sin SAN, L4/L5 más profundos que L3, L3+ no
  blande dama colgando, make/unmake.
- `smoke.mjs` (Chrome headless, CSP estricta, backend Python real) con
  `harness.html`, que carga como el host de IRIS:
  `import { createApp }` → `controller.mount(root)` → `dispose()` e
  `import { createWidget }` (con `context.root`) → `setVisibility(false/true)`
  → `dispose()`. Cubre nueva partida, jugada humana, estilos/temas y capturas
  (barra agrupada, banner «te toca», diálogo de promoción, close-ups, ventana
  + widget). El paso de ciclo de vida cuenta lo que crea `ui/*.js`: con todo
  oculto no quedan intervalos, timeouts ni frames; tras `dispose` (dos veces)
  no queda ningún recurso vivo (intervalos, timeouts, rAF, observadores,
  escuchas globales) y el contexto WebGL está perdido; se monta otra vez y se
  vuelve a comprobar.
  Novedades de 0.3.0: la ventana llama con origen `ui` y las pruebas de Iris
  con `iris`. Hay un `askIris` simulado: el gesto lo abre una pulsación o una
  tecla Enter/Espacio real, caduca a los 3 s y se consume una vez. El smoke
  comprueba que el clic, Enter y Espacio envían una sola vez cada uno, los
  estados enviado, cancelado y error, que el sondeo no envía nada en 3 s y
  que una llamada desde un timer se rechaza. También comprueba el texto
  antiguo con `mountApp({ askIris: false })`, `navigate()` válido e inválido
  (también antes de `mount()`) y que el widget hace
  `openApp('iris-chess', { view: 'game' })`. Capturas 18–23 en
  `shots-iris-chess/`.
  Novedades de 0.3.1: estados «sin conexión» y «rechazado con el motivo de
  IRIS» (capturas 26–27), y **desplegables legibles**: en los dos temas cada
  `select` y cada `option` tiene fondo opaco, contraste ≥ 4,5 y
  `color-scheme` del tema. La lista nativa abierta no sale en una captura
  headless (es una ventana aparte), así que se captura la misma lista como
  listbox (24–25). Las capturas 28–30 son la lista nativa real en Chrome con
  ventana (Xvfb): antes (0.3.0, texto claro sobre blanco) y después.
  Novedades de 0.3.2: el banco tiene perfiles como el IRIS real
  (`body.glass`/`glass-light`: `--os-panel` translúcido; `novars`/
  `novars-light`: sin variables del host). En cada uno el smoke comprueba el
  tema detectado (el vidrio oscuro debe dar `dark`) y que cada `select`
  **cerrado** tenga `appearance: none`, fondo opaco, opacidad 1,
  `-webkit-text-fill-color` igual al color y contraste ≥ 4,5 (capturas
  33–36; 31–32 son el fallo reproducido de 0.3.0 y 0.3.1 en vidrio). Y
  «Reiniciar partida»: confirmación en línea (No, Escape, Sí; sin diálogos
  nativos), contra Iris un solo `askIris` con activación y los datos
  `event: "restart"`, estados sin conexión y rechazado, contra el rival
  integrado sin aviso, y `game_id`/`restarts` en `get_state` (capturas 37–39).
- `check_package.py`: ficha SDK 2, `audience` (solo `all`/`ui`/`iris`, como
  texto), claves de operación documentadas (`action`, `label`, `effect`,
  `arguments`, `audience`), skill sin operaciones `ui`, tamaños, imports
  stdlib, skill header (con LF: una skill CRLF de un checkout de Windows se
  señala) y
  exportaciones con nombre `createApp` (ventana) / `createWidget` (widgets);
  un `export default` solo se rechaza. No es el validador oficial
  (`scripts/app_package_tool.py check`), que no está en esta caja.
- `test_package.py`: pruebas del lector de exportaciones, de las
  comprobaciones de `audience` y de la skill con CRLF de `check_package.py`
  (la descripción ≤ 80 caracteres y el acento `cyan`/`magenta`/`amber` se
  comprueban en `check_package.py`, sin prueba unitaria propia).

**Windows y CRLF:** si Git convierte `skill/SKILL.md` a CRLF, el paquete se
marca a propósito (IRIS lee los bytes tal cual). Usa `git config
core.autocrlf false` o un `.gitattributes` con `* text eol=lf`.

**No se ha ejecutado** el validador oficial (`scripts/app_package_tool.py
check`) ni el worker real de Iris: no están en esta caja. El emulador imita
lo documentado, pero no los sustituye.

## Lista Windows (IRIS OS real)

Usa un Iris con la ampliación del 28 de octubre (posterior a QA17).

- [ ] `python scripts/app_package_tool.py check iris-chess` (carpeta) sin errores.
- [ ] `python scripts/app_package_tool.py check iris-chess.zip` sin errores.
- [ ] Worker real: `get_state`, `move`, `new_game`, `hint` y `export_pgn`
      responden dentro de 15 s y ≤ 32 KiB.
- [ ] **Audience:** Iris no ve `undo`, `set_control` ni `set_style` en su
      catálogo. Si las pide por nombre, Core las rechaza y el tablero no
      cambia. La ventana sí puede usarlas.
- [ ] `context.caller` llega al backend: si Iris juega con `by: "humano"`,
      recibe `origen_no_coincide`.
- [ ] **Avisar a Iris:** el clic, Enter y Espacio envían una vez cada uno.
      Un doble clic rápido no manda dos mensajes. Iris recibe el texto y los
      datos. Cancelar en Iris muestra «Envío cancelado.».
- [ ] askIris fuera de un gesto (desde un timer) es rechazado por Iris.
      La app no lo hace nunca; compruébalo en consola con
      `setTimeout(() => context.askIris({text: 'x'}), 0)`.
- [ ] **openApp a una ventana que aún carga:**
      `openApp('iris-chess', { action: 'new_game', opponent: 'iris' })` con la
      ventana cerrada abre la ventana con «Iris (chat)» preseleccionado y el
      foco en «Nueva partida». El «Abrir» del widget abre la partida.
- [ ] En QA15–QA17: anota si el instalador rechaza `audience` (se espera
      que sí); en ese caso usa 0.2.2.
- [ ] Instalar el `.zip`; aparece «Iris Chess» en el lanzador.
- [ ] Minimizar/cerrar la ventana y volver: el estado se conserva y el
      tablero se redibuja.
- [ ] WebGL: el tablero 3D se ve; si no, aviso claro.
- [ ] Módulos ES en `ui/` cargan sin subcarpetas raras.
- [ ] Tema claro/oscuro + acento cambian casillas y materiales.
- [ ] Estilos de piezas/tablero se aplican al vuelo.
- [ ] Rival integrado responde en < 15 s (niveles 4–5 ~6–8 s).
- [ ] «Dejar jugar a Iris» + skill; aviso «Le toca a Iris» con botón.
- [ ] Deshacer, pista, copiar partida, jaque mate y tablas.
- [ ] Promoción: diálogo dama/torre/alfil/caballo.
- [ ] Widget compacto muestra turno y última jugada.
- [ ] Partida larga (>64 movimientos) no rompe get_state.
