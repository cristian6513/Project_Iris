## Verificación 0.3.1 — 2026-12-26

- Python: 68 pruebas, 0 fallos. JavaScript: 36 pruebas, 0 fallos. Recorrido en navegador: sin fallos.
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
python3 tests/check_package.py .
PYTHON=python3 SHOTS_DIR=../shots-lector-pdf node tests/smoke/smoke.mjs
```

El smoke necesita `playwright-core` (o `PLAYWRIGHT_CORE=/ruta`) y Chrome o
Chromium (`CHROME_PATH`). Arranca el backend real con el emulador de Core
(`tests/bridge.py`), sirve la UI con CSP estricta y falla si hay peticiones
de red externas, errores de página o temporizadores/escuchas vivos tras
cerrar.

Archivos de prueba (`tests/fixtures/`): `ejemplo.pdf`, `anexo.pdf` y
`roto.pdf` salen de `node tests/fixtures/make-sample.mjs` (contenido
original). `protegido.pdf` es `ejemplo.pdf` cifrado con pypdf (RC4,
contraseña de usuario `iris`):

```
python3 -c "from pypdf import PdfReader, PdfWriter; w=PdfWriter(clone_from=PdfReader('tests/fixtures/ejemplo.pdf')); w.encrypt('iris', algorithm='RC4-128'); w.write('tests/fixtures/protegido.pdf')"
```

## Falta confirmar en IRIS real (Windows / WebView2)

1. **Instalar** el zip; sin avisos del validador salvo el aviso de tamaño
   por archivo (pdf.worker.min.js, pdf-lib.min.js y pdf.min.js superan
   256 KiB).
2. **Abrir**: botón «Abrir» (¿sale el selector nativo o el `<input>`?),
   arrastrar un PDF a la ventana (¿lo intercepta Tauri?) y recientes.
3. **Worker y CSP**: el worker de PDF.js es un módulo cargado desde la app;
   comprobar que las páginas se dibujan y que no hay errores de CSP.
4. **Guardar una copia**: con selector de guardado (elegir carpeta,
   cancelar) y, si no existe, la descarga después de exportar (¿llega a
   Descargas o WebView2 la bloquea por no ser gesto inmediato?).
5. **Guardar en el original**: solo si el archivo vino del selector con
   escritura; pedir permiso, confirmar, y comprobar el archivo resultante.
   Probar también «Cancelar» en la confirmación.
6. **Anotaciones y formularios**: abrir la copia en Edge/Acrobat; resaltes,
   notas, firma y campos rellenados deben verse.
7. **Iris**: «Resúmelo», seleccionar texto y «Explícame esto», «Hazme un
   quiz». Anotar qué `reason` devuelve askIris al rechazar; sin Iris debe
   decir «revisa el chat». ¿Iris llama a `leer_texto` con el `doc` correcto?
8. **Quiz → Aprende con Iris**: el botón abre Aprende con el tema.
9. **Temas**: claro, oscuro y cristal; desplegables legibles (abiertos y
   cerrados), foco visible, modo oscuro de páginas.
10. **Widget** «Seguir leyendo»: muestra el último PDF y abre la app en su
    página.
11. **PDF difíciles**: protegido (contraseña), dañado, escaneado (sin
    texto), CJK, imágenes JPX y formularios XFA (no se rellenan).
