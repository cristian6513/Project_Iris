# Lector PDF

## Actualización 0.3.0

- Índice interno del PDF (hasta 250 entradas) y marcadores personales anclados a su página original.
- Copias de recientes, ajustes, firma, marcadores, texto compartido y borradores de anotaciones/formularios.
- Los PDF originales y los permisos de acceso a archivos no entran en la copia. Abre de nuevo el mismo PDF para recuperar sus anotaciones.

En «Copias y datos», guarda o restaura un JSON local (hasta 8 MiB). Restaurar pide
confirmación y reemplaza los datos de esa app; valida el archivo antes de escribir.
Se conserva una copia local anterior y hay recuperación de escrituras interrumpidas.
Las copias pueden contener texto privado y, en PDF, tu firma: guárdalas con cuidado.
Estos controles no usan IA ni voz. Las consultas opcionales a Iris siguen usando tu proveedor.

Actualiza desde el ZIP de Iris Store sin desinstalar ni borrar los datos. Cierra y vuelve
a abrir la ventana de la app después de actualizar. Se mantienen los identificadores.
Comprobado en Edge y con el validador/worker oficial de IRIS en un perfil aislado.
Comprobado el 26 de diciembre de 2026 en el escritorio real de IRIS 0.9.15 (perfil de
prueba, en Edge) y con un modelo de IA real.


## Actualización 0.2.0

- Paquete compatible con el límite de 512 KiB por archivo de IRIS.
- Motor PDF comprimido localmente, con sus bytes originales y licencias conservados.
- Botón «Lectura sin distracciones», atajo F y Escape para volver a los controles.
- Se conservan anotaciones, firmas, formularios, organización y guardado de copias.

**Instalación:** en Iris Store, pulsa «Elegir archivo .zip» y selecciona el paquete de esta
app. Revisa la ficha y pulsa «Instalar» o «Actualizar». Cierra y vuelve a abrir su ventana
después de actualizar. Se conserva el identificador de la app y su formato de datos;
no hace falta desinstalarla ni borrar sus datos.

Necesita IRIS OS con la ampliación del SDK 2 incluida desde QA18. Esta entrega fue
validada con el comprobador oficial y el worker real en un perfil de pruebas aislado.
Los cambios de cada versión están en `CHANGELOG.md`.


App de PDF para Iris OS (SDK 2): leer, anotar, firmar, rellenar formularios y
organizar páginas sin salir de IRIS, con Iris para resumir, explicar y
preguntar. La lectura y edición se hacen en este equipo. Al pedir ayuda a Iris, se comparte el texto indicado con el proveedor de IA que tengas configurado.

- **Leer**: abrir (botón, arrastrar o recientes), miniaturas, buscar (Ctrl+F)
  con resultados marcados, zoom y ajuste (ancho / página), páginas que se
  dibujan solo cuando se ven, modo oscuro que invierte las páginas y
  recordatorio de la última página de cada PDF.
- **Editar**: resaltar, subrayar, notas, dibujo a mano, texto y firma
  (dibujada o escrita; se guarda solo en este equipo). Deshacer / rehacer.
  Rellenar formularios AcroForm (texto, casillas, opciones y listas).
- **Organizar**: girar, mover, arrastrar, eliminar, unir otro PDF, dividir y
  guardar una selección de páginas.
- **Guardar**: siempre se guarda **una copia** («Guardar una copia»: selector
  de guardado del sistema o descarga). «Guardar en el original» solo aparece
  si el sistema da un archivo con escritura y permiso, y pide confirmación.
- **Iris**: «Resúmelo», «Explícame esto» (texto seleccionado) y «Hazme un
  quiz»; el quiz se juega en la app y se puede pasar a «Aprende con Iris».
  Iris lee el texto del PDF por partes (`leer_texto`), no el archivo.
- **Widget «Seguir leyendo»**: último PDF, página y estado de Iris.
- **PDF protegidos o dañados**: se pide la contraseña o se avisa sin romper
  nada. Los PDF protegidos se pueden leer pero no se guardan copias editadas.

## Estructura

```
app.json              manifiesto (13 acciones con audiencia)
backend/main.py       recientes, texto por partes para Iris, pedidos, firma, ajustes
ui/main.js            ventana; model.js (lógica pura), save.js (exportar con pdf-lib),
                      files.js (selectores y descargas), icons.js (SVG propios),
                      sample.js (PDF de ejemplo), sdk.js, widget.js
ui/pdf*.min.js        PDF.js 5.4.624 (Apache-2.0), worker gzip y pdf-lib 1.17.1 (MIT)
skill/SKILL.md        instrucciones para Iris
tests/                pruebas Python, Node y smoke en navegador
```

## Pruebas

Ver `TESTING.md`. Licencia MIT; terceros en `NOTICE` y
`LICENCIAS-TERCEROS.md`.
