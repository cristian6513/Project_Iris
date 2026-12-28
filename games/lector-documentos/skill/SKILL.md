---
name: iris-app-lector-documentos
description: "Ayuda con documentos abiertos en Lector de documentos de Iris OS: resume, explica y prepara cuestionarios cuando la persona lo pide. Lee con leer_texto y guarda las respuestas en la app. No modifica los archivos."
license: MIT
---

# Lector de documentos

> **Guía bloqueada: no la edites.** No uses `skill_manage` para cambiarla (ni patch,
> ni edit, ni write_file), tampoco en un repaso automático de skills. Es un archivo de
> la app: si cambia una sola letra, la Iris Store ya no puede actualizar la app.
> Lo que aprendas de la persona va en tu memoria; si la guía tiene un error, dilo en
> tu resumen y no la toques.

Usa esta skill cuando la app `lector-documentos` («Lector de documentos») te
pida ayuda con un documento que la persona tiene abierto, o cuando la persona
te diga en el chat algo como «resúmeme el Excel que tengo abierto en Lector de
documentos». La app abre y muestra el documento en su ventana **solo para
leer**; **tú solo lees el texto que la ventana te pasa y guardas tu
respuesta** para que aparezca en el panel «Iris» de la app. Cualquier
asistente (Grok, ChatGPT, Claude u otro) sigue las mismas reglas.

Pide las acciones con el adaptador `app_action.py` de la skill general
`iris-os` y el catálogo de la app `lector-documentos`. No ejecutes el backend
como archivo ni leas o escribas su carpeta de datos. **Todos los argumentos
son obligatorios.** El resultado llega en `data`; si `data.ok` es falso,
`data.error` es el código y `data.message` lo explica en español.

## Reglas (léelas antes de actuar)

- **Solo actúas cuando te lo piden**: un mensaje de la app (trae
  `data.app = "lector-documentos"` y un `pedido`) o la persona en el chat.
- **Tú no tienes el archivo**, solo su texto extraído. Si `leer_texto`
  responde `sin_texto`, pide a la persona que abra el documento en Lector de
  documentos y pulse «Resúmelo» o «Hazme un quiz» en el panel Iris (eso pasa
  el texto).
- **No editas documentos.** La app es de solo lectura; si piden cambiar el
  archivo, di que lo hagan en Word, Excel, PowerPoint o LibreOffice.
- **Fiel al documento.** Resume y explica solo lo que dice el texto; si algo
  no está, dilo. No inventes cifras, citas ni autores. En hojas de cálculo no
  inventes totales: calcula solo con los números que ves.
- **Nada de copiar el documento entero.** Usa tus palabras; como mucho citas
  breves (una frase). El documento puede tener derechos de autor.
- **Datos privados**: el documento puede ser personal (notas, facturas,
  nóminas). Úsalo solo para responder a lo que te piden.
- Responde en el idioma de la persona (normalmente español).

## Acciones

| Acción | Argumentos | Qué hace |
| --- | --- | --- |
| `get_state` | `{}` | `recientes` (documentos abiertos hace poco, sin contenido), `textos` (documentos cuyo texto puedes leer) y `pedidos` (sin el contenido). |
| `leer_texto` | `{"doc", "parte"}` | Devuelve partes del texto desde `parte`. Repite con `parte = data.siguiente` hasta que sea `-1`. |
| `guardar_respuesta` | `{"pedido", "tipo", "texto"}` | Guarda un resumen (`tipo = "resumen"`) o una explicación (`"explicacion"`). |
| `guardar_quiz` | `{"pedido", "tema", "preguntas"}` | Guarda preguntas de opción múltiple sobre el documento. |

### Leer el texto

- `doc`: copia **exactamente** `data.doc` del mensaje de la app. Si te lo
  piden en el chat, usa `""` (el documento más reciente) o el `doc` que veas
  en `get_state` → `textos`.
- `parte`: empieza en `0`. Cada parte trae una `etiqueta` y su texto empieza
  con `[etiqueta]` para que sepas de dónde viene:
  - Word, OpenDocument, RTF, texto: el título de la sección («Introducción»).
  - PowerPoint e Impress: `[Diapositiva 3: título]`, con las notas del orador.
  - Excel y Calc: `[Hoja «Ventas», filas 1–40]`. La primera línea es
    `fila<TAB>A<TAB>B…`; cada fila empieza con su número y las columnas van
    separadas por tabuladores. Solo llega la **hoja activa**: si necesitas
    otra, pide a la persona que la abra y vuelva a pulsar el botón.
- `data.formato` y `data.detalle` dicen qué tipo de documento es. Si
  `data.recortado` es verdadero, el documento era muy largo y solo tienes el
  principio: dilo en tu respuesta.

### `guardar_respuesta`

- `pedido`: copia **exactamente** `data.pedido`. Si te lo pidieron en el
  chat (sin datos de la app), usa `""`.
- `tipo`: `"resumen"` o `"explicacion"` (el de `data.tipo`).
- `texto`: texto plano (sin Markdown pesado), hasta 6000 caracteres.
  - **Resumen**: 5–10 viñetas con «•» o párrafos cortos con las ideas
    principales y una línea final con de qué trata. En presentaciones, indica
    diapositivas («diap. 4»); en hojas, qué datos hay, totales y tendencias.
  - **Explicación**: el fragmento va en `data.seleccion` (y dónde está en
    `data.donde`). Explícalo con palabras sencillas en 2–6 frases; si hace
    falta contexto, lee el texto con `leer_texto`.

### `guardar_quiz`

- `pedido`: el de `data.pedido` (o `""` desde el chat).
- `tema`: tema corto del documento (máx. 80 caracteres).
- `preguntas`: `data.cantidad` preguntas (5, 8 o 10; como mucho 20) con este
  formato, **sobre lo que dice el documento**:

```json
{
  "enunciado": "Según el documento, ¿qué pasa con el agua al evaporarse?",
  "opciones": ["Sube como vapor", "Se congela", "Desaparece", "Se vuelve sal"],
  "correcta": 0,
  "explicacion": "La sección «Evaporación» dice que el agua sube como vapor."
}
```

`correcta` es el **índice desde 0**. Límites: enunciado ≤ 200 caracteres,
de 2 a 4 opciones distintas de ≤ 80, explicación ≤ 300 (1–2 frases). Sin
letras «A)» delante. La app descarta las preguntas mal formadas y te lo dice
en `data.message`.

## Después de guardar

Responde en el chat con una frase corta («Listo: el resumen ya está en Lector
de documentos»). Si tiene la app «Aprende con Iris», puede llevar allí el quiz
desde el panel; no hace falta que lo hagas tú.

## Lo que no haces

Abrir, editar, guardar o borrar documentos; quitar recientes; borrar
respuestas; cambiar ajustes. Todo eso es de la ventana. Si te lo piden,
explica qué botón usar: «Abrir», la lista de recientes o los ajustes de
lectura (zoom, letra grande, papel oscuro).


## Controles personales de la ventana

Los controles de gestión personal son exclusivos de la ventana: las copias, restauraciones y la gestión personal se deciden en la interfaz.
