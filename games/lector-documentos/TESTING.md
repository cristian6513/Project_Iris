## Verificación 0.3.1 — 2026-12-26

- Python: 67 pruebas, 0 fallos. JavaScript: 39 pruebas, 0 fallos. Recorrido en navegador: sin fallos.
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

# Pruebas

En Windows `python3` puede ser el alias de Microsoft Store: usa la variable
`PYTHON` (p. ej. `set PYTHON=py` o la ruta a python.exe) para el smoke.

```
python3 -B -m unittest discover -s tests -p 'test_*.py'
node --test tests/js
python3 -B tests/check_package.py .
PYTHON=python3 SHOTS_DIR=../shots-lector-documentos node tests/smoke/smoke.mjs
```

- **Python** (`tests/test_*.py`): backend con el emulador de Core (límites
  de 32 KiB, audiencias, estado dañado, partes, pedidos, quiz, ajustes) y el
  comprobador del paquete.
- **Node** (`tests/js`): lectores de cada formato con `tests/fixtures`,
  archivos hostiles (XXE, enlaces e imágenes externas, ZIP con tamaños
  falsos), partes para Iris, mensajes de `askIris`, búsqueda, dibujo seguro y
  widget.
- **Smoke** (`tests/smoke/smoke.mjs`): necesita `playwright-core` (o
  `PLAYWRIGHT_CORE=/ruta`) y Chrome o Chromium (`CHROME_PATH`). Arranca el
  backend real con `tests/bridge.py`, sirve la UI con CSP estricta
  (`img-src blob:`), abre todos los formatos, prueba Iris (enviado,
  rechazado, sin conexión, sin gesto), recientes, widget, contraste en 4
  perfiles de tema y fugas al cerrar. Falla si hay peticiones externas o
  errores de página.

Archivos de prueba: `python tests/make_fixtures.py` (python-docx, openpyxl,
python-pptx y LibreOffice; solo para regenerarlos, la app no los usa).

## Falta confirmar en IRIS real (Windows / WebView2)

1. **Instalar** el zip sin avisos del validador.
2. **CSP**: las imágenes `blob:` del documento se ven (Word, PowerPoint).
3. **DecompressionStream('deflate-raw')** existe en WebView2 (abre .docx).
4. **Abrir**: selector nativo (`showOpenFilePicker`) o `<input>`, y
   reabrir desde recientes (¿WebView2 guarda el identificador en IndexedDB
   y vuelve a dar permiso?).
5. **Diapositivas**: el texto escala con la ventana (container queries `cqw`).
6. **Búsqueda**: el resaltado (CSS Custom Highlight API).
7. **Iris**: «Resúmelo», «Explícame esto» y «Hazme un quiz» llegan al chat
   con la skill, y la respuesta aparece en el panel; el paso a «Aprende con
   Iris» (`openApp`).
8. **Widget** «Seguir leyendo» abre el documento.
