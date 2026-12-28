## Verificación 0.3.1 — 2026-12-26

- Python: 76 pruebas, 0 fallos. JavaScript: 19 pruebas, 0 fallos. Recorrido en navegador: sin fallos.
- Instalada y actualizada desde Iris Store en el escritorio real de IRIS 0.9.15 (perfil de prueba),
  conservando los datos de la versión anterior.
- La parte de Iris se usó con un modelo de IA real.

## Verificación 0.2.0 — 2026-11-21

- Validador oficial `scripts/app_package_tool.py`: carpeta y ZIP aceptados.
- Backend y modelos: suites Python y Node sin errores.
- Edge sin servicios remotos: recorrido de la app, widget, errores, teclado,
  temas claros/oscuros, tamaño compacto, contraste y liberación de recursos.
- Worker real de IRIS: instalación y llamadas con datos de prueba; lectores
  con separación de operaciones para la ventana y para Iris.
- Huerto: actualización real del paquete 0.1.2 a 0.2.0 en un perfil de pruebas,
  conservando cultivos/monedas, y reapertura de los workers sin perder estado.

En Windows, apunta `PYTHON` al ejecutable de Python y `CHROME_PATH` a Edge/Chrome.
`NODE_PATH` o `PLAYWRIGHT_CORE` deben localizar la instalación de playwright-core.
No hay claves de proveedores en estas pruebas y no se genera una respuesta IA real.
Falta comprobar el paquete dentro de tu instalación de IRIS OS.

# Pruebas de Huerto de Iris 0.1.2

Todas corren en local y sin internet.

```bash
cd huerto-de-iris
python3 -B -m unittest discover -s tests -p 'test_*.py'   # backend, origen, paquete
node --check ui/main.js ui/model.js ui/plants.js ui/sdk.js ui/widget.js
node --test tests/js                                        # medida de Core, modelo, widget
python3 tests/check_package.py .
NODE_PATH=<ruta a playwright-core>/node_modules SHOTS_DIR=../shots-huerto \
  node tests/smoke/smoke.mjs
```

Usa siempre `python3 -B`: si queda una carpeta `__pycache__`, la prueba del
paquete falla a propósito.

## Qué cubren

- `test_backend.py` (36, vía `tests/core_emulator.py` con los límites de
  Core, incluida la cuota de 30 avisos nuevos por hora): sembrar, regar,
  cosechar, crecimiento por reloj, tienda, cesta, mejoras y su orden,
  cuidado diario con tope, notas, avisos por parcela (solo cultivos de 30
  min o más; programar, mover, cancelar al volver a sembrar con algo
  rápido, estado antiguo sin `notice_plots`, máximo pendiente),
  **presupuesto de avisos** (una sesión realista de 13 min con Chispas no
  pide ninguno y la Nubecilla del minuto 13 sí se programa; 3 h de
  Nubecillas en 6 parcelas con riego automático no tocan la cuota), argumentos obligatorios,
  estado dañado, marcas de tiempo reales que sobreviven a recargar, y el
  peor caso de tamaño (≤ 32 KiB, listas ≤ 128, ≤ 64 claves).
- `test_caller.py` (9): audiencias de la ficha; Iris no puede comprar,
  vender, mejorar ni empezar de nuevo; la ventana no puede usar las
  operaciones de Iris; el backend vuelve a comprobar `solo_iris`; `by` debe
  coincidir con el origen (`origen_no_coincide`); sin origen se usa `by` y no
  hay avisos.
- `test_package.py` (16): lector de exportaciones y comprobaciones de
  `audience`, de la skill, de la descripción (≤ 80 caracteres) y del
  acento (`cyan`, `magenta` o `amber`) en `check_package.py`, y de
  archivos con CRLF.
- `tests/js` (17, Node): textos de «Cuidar con Iris» (motivo de IRIS,
  sin conexión), detección de avisos rechazados,: `sdkJsonBytes` igual que
  `json.dumps(ensure_ascii=True)`; reglas de `askIris`; `parseNavigate`;
  formato de tiempos; los cultivos de la interfaz coinciden con el backend;
  `buildAsk` dentro de límites; el widget no vuelve a pintar si nada cambió,
  abre `openApp('huerto-de-iris', { plot })` y se limpia con `dispose`.
- `smoke.mjs` (20 pasos, Chrome headless, CSP estricta, backend Python real
  vía `tests/bridge.py`): carga como el host de IRIS (`createApp` →
  `mount` → `dispose`; `createWidget` con `context.root`). Siembra Chispa desde la
  ventana sin pedir aviso; Nubecilla sí lo pide; regar adelanta el aviso; Iris siembra y el origen equivocado se
  rechaza; madura con la ventana oculta (avisos vencidos, sin
  temporizadores); cosechar y vender; tienda sin perder el foco; flechas del
  teclado; «Cuidar con Iris» (enviado, cancelado, sin conexión, motivo
  de IRIS, excepción, rechazado desde un temporizador); aviso rechazado
  por cuota (nota en la ventana y «sin aviso»); widget; empezar de nuevo (cancelar y confirmar); tema
  claro; `navigate` antes de que cargue; modo antiguo sin `askIris`;
  ventana estrecha sin desbordes; contraste ≥ 4,5 (también
  estados de color) con los perfiles de IRIS cristal, cristal claro y sin
  variables (fondo oscuro y blanco); `dispose` no deja recursos vivos.
  Capturas en `shots-huerto/`.
- `check_package.py`: ficha SDK 2, descripción ≤ 80 caracteres, acento
  `cyan`/`magenta`/`amber`, `audience`, tamaños, skill con LF, imports stdlib,
  cabecera de la skill y exportaciones con nombre. **No es** el validador
  oficial.

**No se ha ejecutado** el validador oficial (`scripts/app_package_tool.py
check`) ni el worker real de Iris: no están en esta caja. El emulador imita
lo documentado, pero no los sustituye.

**Windows y CRLF:** las pruebas escriben sus copias con LF y leen la salida
de Python con `\r?\n`, así que pasan aunque Git convierta los saltos de
línea. Pero el paquete debe llevar `skill/SKILL.md` con LF: si Git lo
convierte a CRLF, `check_package.py` lo señala a propósito (IRIS lee los
bytes tal cual). Usa `git config core.autocrlf false` o un
`.gitattributes` con `* text eol=lf`.

## Lista Windows (IRIS OS real)

Usa un Iris con la ampliación del 28 de octubre (posterior a QA17).

- [ ] `python scripts/app_package_tool.py check huerto-de-iris` (carpeta) sin errores.
- [ ] `python scripts/app_package_tool.py check huerto-de-iris.zip` sin errores.
- [ ] Instalar el `.zip`; aparece «Huerto de Iris» en el lanzador y el
      widget en Inicio.
- [ ] **Worker real:** las 10 operaciones responden en mucho menos de 15 s y
      ≤ 32 KiB. `huerto.json` aparece en la carpeta de datos de la app.
- [ ] **Audience:** Iris no ve `buy_seeds`, `sell`, `buy_upgrade` ni
      `reset`; si las pide por nombre, Core las rechaza y el huerto no
      cambia. La ventana no puede llamar `iris_cuidar` ni `dejar_nota`.
- [ ] `context.caller` llega al backend: si Iris siembra con
      `by: "persona"`, recibe `origen_no_coincide`.
- [ ] **QA15–QA17:** anota si el instalador rechaza el campo desconocido
      `audience` (se espera que sí). Si alguno lo acepta, comprueba que
      «Cuidar con Iris» no aparece y que el pie dice que esa versión no
      programa avisos.
- [ ] **Avisos con la ventana cerrada:** siembra Nubecilla (40 min),
      cierra la ventana y espera. Llega «ya maduró» de la parcela. Regar
      adelanta el aviso; cosechar lo cancela; volver a sembrar la parcela
      con Chispa lo cancela (no llega el aviso viejo); al comprar Cesta paciente se cancelan los pendientes
      (ya se recoge solo) y no llega ningún aviso viejo.
- [ ] Iris siembra Nubecilla desde el chat: también se programa su aviso.
- [ ] **Cuota de avisos:** juega 15 min seguidos con Chispas (más de 30
      siembras) y luego siembra una Nubecilla: su aviso se programa y no
      aparece la nota «IRIS no aceptó el aviso». Si desactivas los avisos
      de la app, sembrar algo largo muestra esa nota y «sin aviso».
- [ ] **«Cuidar con Iris» sin éxito:** con Iris desconectada dice «Iris no
      está conectada ahora; revisa el chat.»; si IRIS lo rechaza se ve su
      motivo, nunca «(refused)». Anota qué campo trae el motivo.
- [ ] **«Cuidar con Iris» (gesto):** el clic, Enter y Espacio envían una
      vez cada uno; un doble clic rápido no manda dos. Iris recibe texto y
      datos. Cancelar muestra «Envío cancelado.».
- [ ] askIris fuera de un gesto es rechazado. La app no lo hace nunca;
      compruébalo en consola con
      `setTimeout(() => context.askIris({ text: 'x' }), 0)`.
- [ ] **openApp a una ventana que aún carga:** con la ventana cerrada,
      `openApp('huerto-de-iris', { plot: 4 })` la abre con la parcela 4
      elegida, y `{ section: 'mejoras' }` abre esa pestaña. «Ir a cosechar»
      del widget abre la primera parcela lista.
- [ ] Minimizar y volver: las cuentas atrás siguen bien (sin saltos ni
      plantas «listas» de golpe tras reiniciar Iris).
- [ ] Tema claro/oscuro con acento ámbar: textos legibles en los dos.
- [ ] Ventana estrecha: sin barra horizontal; el panel pasa debajo.
- [ ] Teclado: Tab llega a todo; flechas entre parcelas.
- [ ] El cuidado diario de Iris solo funciona una vez por día.
