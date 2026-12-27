# 0.3.1 — 2026-12-26

- El panel «Copias y datos» tiene fondo opaco. Con los temas de vidrio de IRIS el
  texto se mezclaba con lo de detrás. También usa los colores reales del tema.
- El diseño se adapta al ancho de la ventana de la app, no al de toda la pantalla:
  en una ventana estrecha ya no se corta nada.
- Textos sin palabras técnicas cuando la versión de IRIS es muy antigua.
- Las cinco pestañas quedan en una fila cuando caben, o en tres y dos. Ya no queda una suelta.
- Si la IA llama a una operación con un dato mal puesto, ahora recibe el motivo en
  palabras y se corrige. Antes solo le llegaba «ValueError».
- La guía de la app avisa a la IA de que no la edite. En un repaso automático el
  motor de IA la cambiaba, y después la Iris Store ya no dejaba actualizar la app.

# 0.2.0 — Mejoras para IRIS OS (2026-11-21)

- Resumen de parcelas listas, creciendo y libres, con próxima cosecha.
- Botones «Regar todo» y «Cosechar todo», con el estado real del huerto.
- Ventana más clara, mejor adaptación al ancho disponible y conservación de la partida.

# Changelog

## 0.1.2 — 2026-10-29

Contraste con los temas reales de IRIS (lección de Iris Chess 0.3.2). Solo
CSS y pruebas; el backend y los datos guardados no cambian.

### Corregido
- **Sin variables del host (fondo blanco) el texto era casi invisible:**
  el texto usaba un claro fijo (`#e8eef7`) como respaldo de `--os-text`.
  Contraste mínimo 1,1 (46–52 textos por debajo de 4,5). Ahora hereda el
  color del host y el panel se deriva de ese color: mínimo 4,78.
- **Cristal claro** (IRIS no pone `.light` en ese tema): el error de «Cuidar
  con Iris» (1,87), «listo»/«tuyo» en verde claro (1,34) y la insignia de
  Iris (4,09) no se leían. Los colores de estado se mezclan ahora con el
  color del texto del host: mínimo 5,28.
- **Cristal oscuro:** la insignia de Iris con `--iris-os-accent-2` daba 3,75;
  ahora mínimo 7,44.
- Widget: estado, monedas y datos heredan el color del host (antes 1,39 y
  2,42 sobre blanco sin variables).

### Pruebas
- `smoke.mjs` (20 pasos): nuevo paso que mide el contraste de todos los
  textos visibles (con muestras de error, enviado, «tuyo», insignia y
  enlace) con cristal, cristal claro y sin variables (fondo oscuro y
  blanco), y falla por debajo de 4,5. `tests/smoke/contrast.mjs` es el
  medidor.

## 0.1.1 — 2026-10-29

Correcciones tras probar 0.1.0 en IRIS OS real.

### Corregido
- La instalación se rechazaba: la descripción tenía 81 caracteres (máximo
  80) y el acento `lime` no existe. Ahora: «Un huerto que crece aunque
  cierres la ventana; Iris te ayuda a cuidarlo» y acento `amber`, revisado
  en tema claro y oscuro (capturas nuevas).
- `tests/check_package.py` comprueba ahora la descripción (≤ 80
  caracteres) y el acento (`cyan`, `magenta` o `amber`).
- Avisos: IRIS solo acepta 30 avisos nuevos por hora por app; con Chispas
  se agotaban en 8 minutos y luego no se programaba ni el de una Nubecilla.
  Ahora solo llevan aviso los cultivos de 30 min o más, y volver a sembrar
  una parcela con algo rápido cancela su aviso anterior.
- Si IRIS rechaza un aviso, la ventana lo dice con una nota tranquila y
  «sin aviso» junto a la parcela (lo detecta con `scheduledNotices()`).
- «Cuidar con Iris» muestra el motivo que da IRIS en vez de «(refused)», y
  sin conexión dice «Iris no está conectada ahora; revisa el chat.».
- Windows: las pruebas fallaban por CRLF (Python 49/50, Node 14/15). Ahora
  escriben con LF y leen con `\r?\n`; una skill con CRLF en el paquete
  se señala con un mensaje claro.

### Añadido
- Emulador de Core con la cuota de 30 avisos nuevos por hora y pruebas de
  presupuesto en una sesión realista.

## 0.1.0 — 2026-10-29

Primera versión. Usa la ampliación del 28 de octubre del SDK 2 (`sdkVersion`
2): `audience`, `askIris`, avisos programados por el backend y datos en
`openApp`. Los instaladores QA15–QA17 probablemente rechacen `audience`
(no comprobado en Windows).

### Añadido
- Huerto de 6 parcelas con 5 cultivos originales (Chispa de rocío,
  Lunabaya, Nubecilla, Campanilla estelar, Cristalina) de 2 min a 6 h.
  El crecimiento se calcula con marcas de tiempo en un backend Python sin
  dependencias, así que sigue aunque la ventana esté cerrada.
- Sembrar, regar (una vez por siembra), cosechar, tienda de semillas con
  monedas, cesta para vender y 3 mejoras de automatización: Lluvia de
  bolsillo, Cesta paciente y Semillero que recuerda.
- Botón «Cuidar con Iris» que llama a `context.askIris` solo desde un clic
  o tecla de la persona, con texto ≤ 300 caracteres y datos < 4096 bytes.
- Operaciones solo de Iris: `iris_cuidar` (una vez al día) y `dejar_nota`.
  Comprar, vender, mejoras y empezar de nuevo son solo de la ventana: Iris
  no gasta nada.
- `plant`, `water` y `harvest` comprueban `context.caller` frente a `by`
  (`origen_no_coincide`).
- Avisos «ya maduró» por parcela (`parcela_1`…`parcela_6`) programados por
  el backend; se mueven o cancelan al regar, cosechar, volver a sembrar,
  recibir cuidado, comprar Cesta paciente o empezar de nuevo.
- Widget compacto para Inicio: sondeo cada 30 s solo visible, sin repintar
  si nada cambió, y «Ir a cosechar» abre la parcela lista.
- `navigate({ plot })` / `navigate({ section })`, también antes de que cargue
  el estado.
- Compatibilidad: sin `askIris` o sin avisos (QA15–QA17) se oculta el botón
  y se avisa de que hay que volver a mirar.
- Arte original en SVG/CSS generado por código, tema claro y oscuro con el
  acento de IRIS, teclado completo y diseño estrecho.
- Pruebas: 50 de Python, 15 de Node y un smoke de 17 pasos en Chrome.
