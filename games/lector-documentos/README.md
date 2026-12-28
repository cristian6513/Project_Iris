# Lector de documentos

## Actualización 0.3.0

- Índice de títulos para texto, de hojas para tablas y de diapositivas para presentaciones.
- Copias de recientes, posición de lectura, ajustes y texto que decidiste compartir con Iris.
- Los documentos originales no entran en la copia y deben abrirse de nuevo.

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

- Manifiesto y descripción de la skill ajustados a los límites oficiales de IRIS.
- Botón «Lectura sin distracciones», atajo F y Escape para volver a los controles.
- Mejor adaptación a ventanas pequeñas y limpieza del modo de lectura al cambiar de archivo.
- Se conservan los lectores de formatos, búsqueda, resúmenes y cuestionarios.

**Instalación:** en Iris Store, pulsa «Elegir archivo .zip» y selecciona el paquete de esta
app. Revisa la ficha y pulsa «Instalar» o «Actualizar». Cierra y vuelve a abrir su ventana
después de actualizar. Se conserva el identificador de la app y su formato de datos;
no hace falta desinstalarla ni borrar sus datos.

Necesita IRIS OS con la ampliación del SDK 2 incluida desde QA18. Esta entrega fue
validada con el comprobador oficial y el worker real en un perfil de pruebas aislado.
Los cambios de cada versión están en `CHANGELOG.md`.


App de Iris OS (SDK 2) para **leer** documentos de ofimática sin salir de
IRIS y pedirle a Iris que los resuma, explique un fragmento o haga un quiz.
Es **solo de lectura**: no edita ni guarda documentos. La lectura se hace en este
equipo, sin descargar bibliotecas ni ejecutar macros. Al pedir ayuda a Iris, se comparte el texto indicado con su proveedor de IA.

## Formatos

| Abre | Notas |
| --- | --- |
| Word `.docx` (`.docm`, `.dotx`) | títulos, listas, tablas, imágenes del archivo, notas al pie como texto |
| Excel `.xlsx` (`.xlsm`, `.xltx`) | varias hojas en pestañas, números con formato, celdas combinadas |
| PowerPoint `.pptx` (`.ppsx`, `.potx`) | diapositivas con posición, imágenes y notas del orador |
| OpenDocument `.odt`, `.ods`, `.odp` | lo mismo para LibreOffice |
| `.rtf`, `.txt`, `.csv` / `.tsv`, `.md` | RTF sin imágenes; Markdown sin HTML (se muestra como texto) |

**No abre** (con un mensaje claro de qué hacer): Word/Excel/PowerPoint
97-2003 (`.doc`, `.xls`, `.ppt`) y `.xlsb` → «guárdalo como .docx/.xlsx/.pptx»;
documentos protegidos con contraseña → «quita la contraseña»; archivos
dañados; PDF → «usa Lector PDF».

## Qué hace

- **Leer**: abrir (botón «Abrir»), documento de ejemplo propio, búsqueda
  (Ctrl+F, sin tildes ni mayúsculas), zoom, letra grande, papel oscuro,
  pestañas de hojas, navegación por diapositivas.
- **Recientes**: guarda solo nombre, formato y por dónde ibas (nunca el
  contenido). Si el sistema da un identificador de archivo, se puede reabrir
  desde la lista y vuelve al mismo sitio.
- **Iris**: «Resúmelo», «Explícame esto» (texto seleccionado) y «Hazme un
  quiz» (5, 8 o 10 preguntas) que se juega en la app y se puede pasar a
  «Aprende con Iris». Iris lee el texto por partes con `leer_texto` (en hojas
  de cálculo, la hoja activa en bloques compactos de filas), no el archivo.
- **Widget «Seguir leyendo»**: último documento, por dónde vas y respuestas
  de Iris listas.
- **Seguridad**: el modelo se dibuja con `createElement`/`textContent`
  (nunca `innerHTML`), sin scripts, macros, enlaces que se abran ni imágenes
  externas; las imágenes del propio archivo usan URL `blob:`. El XML no
  expande entidades; el ZIP tiene límites de entradas y tamaños.

## Estructura

```
app.json              manifiesto (12 acciones con audiencia)
backend/main.py       recientes, texto por partes para Iris, pedidos, ajustes
ui/main.js            ventana; model.js (lógica pura), render.js (dibujo seguro),
                      files.js (selector y recientes), icons.js (SVG propios),
                      sample.js (documento de ejemplo), sdk.js, widget.js
ui/formats/           lectores propios: zip.js, xml.js, ooxml.js, odf.js, plain.js
skill/SKILL.md        instrucciones para Iris
tests/                pruebas Python, Node y smoke en navegador
```

## Pruebas

Ver `TESTING.md`. Licencia MIT (`LICENSE`, `NOTICE`).
