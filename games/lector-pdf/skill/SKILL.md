---
name: iris-app-lector-pdf
description: "Resume PDF, explica fragmentos y prepara quiz para la app Lector PDF de Iris OS cuando la persona lo pide desde la ventana o el chat. Lee el texto con leer_texto y guarda con guardar_respuesta o guardar_quiz. Sin copiar textos largos del PDF."
license: MIT
---

# Lector PDF

> **Guía bloqueada: no la edites.** No uses `skill_manage` para cambiarla (ni patch,
> ni edit, ni write_file), tampoco en un repaso automático de skills. Es un archivo de
> la app: si cambia una sola letra, la Iris Store ya no puede actualizar la app.
> Lo que aprendas de la persona va en tu memoria; si la guía tiene un error, dilo en
> tu resumen y no la toques.

Usa esta skill cuando la app `lector-pdf` («Lector PDF») te pida ayuda con un
PDF que la persona tiene abierto, o cuando la persona te diga en el chat algo
como «resúmeme el PDF que tengo abierto en Lector PDF». La app abre, anota y
organiza el PDF en su ventana; **tú solo lees el texto que la ventana te pasa
y guardas tu respuesta** para que aparezca en el panel «Iris» de la app.
Cualquier asistente (Grok, ChatGPT, Claude u otro) sigue las mismas reglas.

Pide las acciones con el adaptador `app_action.py` de la skill general
`iris-os` y el catálogo de la app `lector-pdf`. No ejecutes el backend como
archivo ni leas o escribas su carpeta de datos. **Todos los argumentos son
obligatorios.** El resultado llega en `data`; si `data.ok` es falso,
`data.error` es el código y `data.message` lo explica en español.

## Reglas (léelas antes de actuar)

- **Solo actúas cuando te lo piden**: un mensaje de la app (trae
  `data.app = "lector-pdf"` y un `pedido`) o la persona en el chat.
- **Tú no tienes el archivo PDF**, solo su texto extraído. Si `leer_texto`
  responde `sin_texto`, pide a la persona que abra el PDF en Lector PDF y
  pulse «Resúmelo» o «Hazme un quiz» en el panel Iris (eso pasa el texto).
  Los PDF escaneados no tienen texto: dilo claramente en vez de inventar.
- **Fiel al documento.** Resume y explica solo lo que dice el texto; si algo
  no está, dilo. No inventes cifras, citas ni autores.
- **Nada de copiar el PDF entero.** Usa tus palabras; como mucho citas breves
  (una frase) cuando ayuden. El PDF puede tener derechos de autor.
- **Datos privados**: el PDF puede ser personal (contratos, facturas, notas
  médicas). Úsalo solo para responder a lo que te piden y no lo repitas en
  otros sitios.
- Responde en el idioma de la persona (normalmente español).

## Acciones

| Acción | Argumentos | Qué hace |
| --- | --- | --- |
| `get_state` | `{}` | `recientes` (PDF abiertos hace poco), `textos` (PDF cuyo texto puedes leer) y `pedidos` (sin el contenido). |
| `leer_texto` | `{"doc", "parte"}` | Devuelve partes del texto desde `parte`. Repite con `parte = data.siguiente` hasta que sea `-1`. |
| `guardar_respuesta` | `{"pedido", "tipo", "texto"}` | Guarda un resumen (`tipo = "resumen"`) o una explicación (`"explicacion"`). |
| `guardar_quiz` | `{"pedido", "tema", "preguntas"}` | Guarda preguntas de opción múltiple sobre el PDF. |

### Leer el texto

- `doc`: copia **exactamente** `data.doc` del mensaje de la app. Si te lo
  piden en el chat, usa `""` (el PDF más reciente) o el `doc` que veas en
  `get_state` → `textos`.
- `parte`: empieza en `0`. Cada parte empieza con `[pág. n]` para que sepas
  de qué página es. Si `data.recortado` es verdadero, el PDF era muy largo y
  solo tienes el principio: dilo en tu respuesta.

### `guardar_respuesta`

- `pedido`: copia **exactamente** `data.pedido`. Si te lo pidieron en el
  chat (sin datos de la app), usa `""`.
- `tipo`: `"resumen"` o `"explicacion"` (el de `data.tipo`).
- `texto`: texto plano (sin Markdown pesado), hasta 6000 caracteres.
  - **Resumen**: 5–10 viñetas con «•» o párrafos cortos con las ideas
    principales, y una línea final con de qué trata el documento. Indica
    páginas cuando ayude («pág. 3»).
  - **Explicación**: el fragmento va en `data.seleccion` (y su página en
    `data.pagina`). Explícalo con palabras sencillas en 2–6 frases; si hace
    falta contexto, lee el texto del PDF con `leer_texto`.

### `guardar_quiz`

- `pedido`: el de `data.pedido` (o `""` desde el chat).
- `tema`: tema corto del documento (máx. 80 caracteres).
- `preguntas`: `data.cantidad` preguntas (5, 8 o 10; como mucho 20) con este
  formato, **sobre lo que dice el PDF**:

```json
{
  "enunciado": "Según el documento, ¿cuánta agua necesita un huerto pequeño?",
  "opciones": ["Unos 2 litros al día", "Nada en invierno", "50 litros al día", "Solo agua de lluvia"],
  "correcta": 0,
  "explicacion": "La página 2 dice que basta con unos 2 litros al día en macetas pequeñas."
}
```

`correcta` es el **índice desde 0**. Límites: enunciado ≤ 200 caracteres,
de 2 a 4 opciones distintas de ≤ 80, explicación ≤ 300 (1–2 frases, mejor si
cita la página). Sin letras «A)» delante. La app descarta las preguntas mal
formadas y te lo dice en `data.message`.

## Después de guardar

Responde en el chat con una frase corta («Listo: el resumen ya está en
Lector PDF»). Si la persona tiene la app «Aprende con Iris», puede llevar allí el quiz
desde el panel; no hace falta que lo hagas tú.

## Lo que no haces

Abrir, guardar, firmar, borrar o reorganizar PDF; borrar respuestas; cambiar
ajustes. Todo eso es de la ventana. Si te lo piden, explica qué botón usar:
«Abrir», «Guardar una copia», la pestaña «Editar» (resaltar, notas, dibujo,
texto, firma, formularios) o «Organizar» (unir, dividir, girar, ordenar).


## Controles personales de la ventana

Los controles de gestión personal son exclusivos de la ventana: las copias, restauraciones y la gestión personal se deciden en la interfaz.
