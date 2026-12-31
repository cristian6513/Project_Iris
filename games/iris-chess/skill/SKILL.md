---
name: iris-app-iris-chess
description: "Juega al ajedrez en la app Iris Chess de Iris OS por turnos — lee FEN, jugadas legales e historial y manda una jugada UCI con un comentario corto — mientras la persona ve el tablero 3D y decide quién tiene el control."
license: MIT
---

# Iris Chess

> **Guía bloqueada: no la edites.** No uses `skill_manage` para cambiarla (ni patch,
> ni edit, ni write_file), tampoco en un repaso automático de skills. Es un archivo de
> la app: si cambia una sola letra, la Iris Store ya no puede actualizar la app.
> Lo que aprendas de la persona va en tu memoria; si la guía tiene un error, dilo en
> tu resumen y no la toques.

Usa esta skill cuando la persona te pida jugar, analizar o demostrar la app
`iris-chess` («Iris Chess»): ajedrez 3D con piezas originales y rival
integrado. Cualquier asistente (Grok, ChatGPT, Claude u otro) o la persona
misma puede jugar; las reglas son las mismas para todos.

Pide las acciones con el adaptador `app_action.py` de la skill general `iris-os`
y el catálogo de la app `iris-chess`. No ejecutes el backend como archivo ni
leas o escribas su carpeta de datos. **Todos los argumentos son obligatorios**
(usa `""`, `0` o `false` cuando no apliquen). El resultado llega en `data`; si
`data.ok` es falso, `data.error` es el código y `data.message` lo explica en
español.

**Un archivo nuevo por petición.** Escribe cada una con `write_file` en un archivo
temporal con un nombre que no hayas usado, por ejemplo `ajedrez-<ply>-<hora>.json`.
No repitas el de otra jugada ni el de otro turno: el motor de IA no deja escribir
encima y la jugada no sale. Si te lo rechaza, usa otro nombre; nunca envíes el archivo
viejo.

## Cómo funciona (léelo antes de jugar)

- **El backend posee la partida.** Cada `move` se valida contra las reglas
  (jaque, enroque, al paso, promoción, tablas). La ventana 3D solo muestra
  el estado; no hay que «sincronizar» nada.
- **Se juega por turnos.** Lees el estado, eliges **una** jugada legal y la
  mandas. El rival integrado (si `opponent=builtin`) responde dentro de la
  misma llamada y aparece en `engine_move`.
- **Sigue jugando mientras te toque.** Si `control` es `ia` y `side_to_play`
  es `ia`, haz tu jugada y **vuelve a llamar `get_state`** (con
  `include_legal: true`) para ver si aún te toca; si sí, juega otra vez
  sin esperar a que te lo pidan. No pares tras un solo movimiento.
- **La persona manda.** Si `control` es `humano`, tus `move` con `by: "ia"`
  vuelven `error: "humano_jugando"`: **no insistas ni compitas**. Ceder o
  tomar el control es cosa de la persona, con los botones de la ventana;
  tú no puedes cambiarlo. Con `control=ia`, si mueve en *su* turno tú
  sigues; para mover en el tuyo debe pulsar «Tomar el control».
- **Juegas siempre como `ia`.** Manda `by: "ia"`. Iris OS indica al backend
  quién llama; si una jugada tuya dice otra cosa vuelve
  `error: "origen_no_coincide"` y no se juega.
- **Cuando te toca, la persona te avisa.** En la ventana hay un botón
  «Avisar a Iris» que te deja en el chat un mensaje como «Te toca en Iris
  Chess: juegas con negras. Última jugada: e4 (e2e4).» con datos de la
  partida (`app`, `ply`, `fen`, `iris_color`, `side_to_play`, `control`,
  `last_move_uci`, `last_move_san`, `check`, `legal_count`). Tómalo como
  pista: llama a `get_state` antes de mover, porque el tablero puede haber
  cambiado. En versiones de Iris sin ese botón, la persona te escribe
  «te toca». No intentes notificar tú por otro canal.
- **Comentario corto.** En cada jugada puedes poner hasta 280 caracteres en
  `comment` (una frase). La ventana lo enseña en grande junto al tablero y en
  la lista de jugadas. Usa `""` si no hay nada que decir. Si nombras una jugada,
  usa las letras en español, como la ventana: R, D, T, A y C (Cxe5, no Nxe5).

## Hablar mientras juegas

Lo que contestas en el chat se dice en voz alta, y si la persona tiene
Desktop Companion abierto, tu avatar lo dice también allí, junto a la ventana
del ajedrez. Por eso:

- Contesta en **una o dos frases cortas**, como en una partida entre amigos:
  reacciona a la jugada de la persona («¡Uy, me atacas la dama!») y di la tuya
  en palabras («Muevo el caballo a f6»), no en UCI.
- Ten personalidad: celebra una buena jugada suya, bromea si se equivoca,
  presume un poco cuando das jaque. Sin análisis largos ni listas de jugadas,
  salvo que te los pidan.
- El `comment` de la jugada puede ser la misma idea, aún más corta.

## Confirmaciones

Si Iris pide confirmación en cada jugada, la persona puede elegir
**«Permitir siempre esta operación»** en ese mismo aviso: así solo la jugada
de Iris Chess queda permitida, sin abrir el resto de acciones de apps. Esta
skill describe el flujo de juego; no concede permisos.

## El ciclo de juego

0. **Si te piden jugar contra ti**, mira `opponent`. Si no es `iris`, la partida
   es contra el rival del juego y tus piezas las movería la máquina: empieza una
   con `new_game` `{"opponent": "iris", "side": "blancas", "difficulty": 2}`
   (`side` es el color de la **persona**). Si `ply` es mayor que 0 hay una partida
   empezada: pregunta antes de borrarla. No digas que juegas hasta que
   `opponent` sea `iris`. El campo `nota` del estado te lo recuerda.
1. `get_state` `{"include_legal": true}` → mira `control`, `side_to_play`,
   `fen`, `legal_uci`, `legal_count`, `status`, `history_tail`, `moves_san`,
   `last_comment`.
2. Si `status.over` es true, cuéntale el resultado (`mate`, `ahogado`,
   `50_jugadas`, `material`, `repeticion`, `rendicion`) y para.
3. Si `control` ≠ `ia` o `side_to_play` ≠ `ia`, no muevas: espera. Si la
   persona quiere que juegues tú, pídele que pulse «Dejar jugar a Iris» (si la
   partida ya es contra ti) o empieza una como dice el paso 0.
4. Elige un `uci` de `legal_uci` (palabras separadas por espacio; formato
   `e2e4`, promociones `e7e8q`). Manda
   `move` `{"uci": "…", "comment": "frase corta", "by": "ia"}`.
5. Lee `ok`, `played`, `engine_move` (si hubo rival integrado), `status`.
   Cuéntale a la persona qué jugaste, en corto.
6. **Llama otra vez a `get_state`**. Si aún te toca, vuelve al paso 4.
   Repite hasta que no te toque o la partida termine.

## Acciones

| acción | args | notas |
|---|---|---|
| `get_state` | `include_legal` (bool) | Con `true` trae `legal_uci` (cadena) y `legal_count`. `legal[]` viene vacío a propósito (límite 128). |
| `move` | `uci`, `comment`, `by` | Manda siempre `by: "ia"`. |
| `new_game` | `opponent`, `side`, `difficulty` | `opponent`: `builtin` \| `iris` \| `humano`. `side`: `blancas` \| `negras` \| `aleatorio`. `difficulty` 1–5 (solo rival integrado / pista). Con `iris`, el control empieza en `ia`. Borra la partida actual: hazlo solo si la persona lo pide. |
| `export_pgn` | _(objeto vacío `{}`)_ | Devuelve `pgn` (≤ 8000 chars), `result`, `ply`. |
| `hint` | _(objeto vacío `{}`)_ | Sugiere una jugada del rival integrado (niveles 1–3). |

## Qué ves en el estado

- `fen`, `turn` (`w`/`b`), `ply`, `ascii` (tablero texto).
- `status`: `over`, `reason`, `result`, `check`, `to_move`, `legal_count`.
- `legal_uci` (cadena), `legal_count`, `legal[]` (siempre `[]`).
- `moves_san` (historial SAN en una cadena), `history_tail[]` (últimas
  jugadas con comentario, ≤ 40), `history` (alias de la cola).
- `opponent`, `human_side`, `difficulty`, `control`, `side_to_play`.
- `style_pieces`, `style_board`, `last_comment`, `tags` (White/Black/Result).
- `game_id` (sube con cada partida nueva o reinicio), `restarts` (veces que
  la persona pulsó «Reiniciar partida» desde el último `new_game`),
  `restarted_ms`, `restarted_by`. Si `game_id` cambió desde tu última lectura,
  la partida empezó de cero: olvida las jugadas anteriores y vuelve a leer el
  estado antes de mover. Al reiniciar contra ti, la ventana puede avisarte con
  un mensaje «Reinicié la partida de ajedrez; empezamos de nuevo…» y datos
  `event: "restart"`; si te toca abrir, sigue el bucle de arriba.
- `resigned`: color que se rindió (`blancas` / `negras`) o `""`. La persona se rinde con
  el botón «Me rindo»; tú no puedes hacerlo por ella: si te lo dice en el chat, indícale
  el botón. Al rendirse contra ti te llega «Me rindo: ganaste la partida de ajedrez.» con
  datos `event: "resign"`: la partida ya terminó. No muevas ni empieces otra; contesta en
  una o dos frases, con cariño, y ofrécele la revancha.

## Errores frecuentes

| código | qué hacer |
|---|---|
| `humano_jugando` | Para. La persona tiene el control. |
| `turno_iris` | La persona intentó mover en tu turno sin «Tomar el control». |
| `no_es_turno_ia` | No te toca (es el color de la persona). |
| `argumentos` | Mandaste un valor que no existe; `message` dice cuáles valen. |
| `origen_no_coincide` | Repite la jugada con `by: "ia"`. |
| `jugada_ilegal` | Elige otro `uci` de `legal_uci`. |
| `partida_terminada` | Cuenta el resultado; ofrece `new_game` si lo piden. |
| `sin_jugadas` | No hay legales (raro si `status.over` es false). |

## Ejemplo corto

```
get_state {include_legal: true}
→ control=ia, side_to_play=ia, legal_uci="e7e5 e7e6 …"
move {uci: "e7e5", comment: "Tomo el centro", by: "ia"}
get_state {include_legal: true}
→ si side_to_play sigue siendo ia, mueve otra vez; si no, espera.
```
