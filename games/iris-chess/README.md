# Iris Chess

Ajedrez 3D dentro de IRIS OS que puedes jugar **tú o tu IA**. Motor de
reglas propio (stdlib), rival minimax integrado y piezas originales
generadas por código que siguen el tema de IRIS. Versión **0.4.1**.

> **Versión de Iris:** 0.3.x y 0.4.x usan la ampliación del 28 de octubre del SDK 2
> (`audience`, «Avisar a Iris», datos en `openApp`), que está en fuente
> posterior a QA17. Los instaladores QA15–QA17 no la traen y rechazan campos
> desconocidos de `app.json`, así que probablemente no acepten esta versión.
> Para ellos sigue sirviendo 0.2.2. La ventana sí detecta si falta `askIris`
> y vuelve al texto «te toca».

## Qué incluye

- Tablero WebGL propio (sin Three.js) con órbita, picking y 4 estilos de
  piezas (`iris`, `cristal`, `neon`, `facetas`) + 3 de tablero
  (`tema`, `madera`, `noche`). De frente a quien juega, con coordenadas,
  piezas que se deslizan al mover, el rey en rojo cuando está en jaque y
  «Vista desde arriba».
- Panel lateral con el estado, lo último que dijo Iris (o «está pensando»),
  las piezas capturadas con la ventaja de material y las jugadas en dos
  columnas con notación española (R, D, T, A, C). Al terminar, una tarjeta
  con el resultado y «Revancha».
- Contra Iris, su respuesta se dice en voz alta. Con Desktop Companion
  abierto, su avatar la dice también allí, junto a la ventana: globo, cara y
  boca sincronizados con la voz.
- Reglas completas: legales, jaque/mate/ahogado, enroque, al paso,
  promoción (diálogo dama/torre/alfil/caballo), tablas, deshacer, PGN.
- Modos: persona vs rival integrado, persona vs Iris (vía skill),
  o dos personas. La persona puede tomar el control en cualquier momento.
- Comentarios cortos por jugada (≤ 280).

## Contrato con IRIS OS (interfaz)

- `ui/main.js` exporta `createApp(context)` (con nombre, sin `default`) y
  devuelve `{ mount(root), refresh(), setVisibility({ visible }), navigate(payload), dispose() }`.
- `navigate` acepta `{ view: 'game' }` o `{ action: 'new_game', opponent? }`
  (`builtin` | `iris` | `humano`). Lo demás devuelve `false`. Ejemplo desde otra
  app: `openApp('iris-chess', { action: 'new_game', opponent: 'iris' })`.
- `ui/widget.js` exporta `createWidget(context)`; el contenedor llega en
  `context.root` y devuelve `{ setVisibility(visible), configure(), dispose() }`.
- Oculta: sin intervalos ni frames. `dispose()` libera timers, observadores,
  escuchas, el dibujo y el contexto WebGL.

## Límites de respuesta (SDK 2)

Iris rechaza listas de más de **128** elementos y JSON de más de **32 KiB**.
Por eso `get_state` / `move` devuelven:

- `legal_uci` (cadena) + `legal_count` — no una lista de hasta 218 dicts
- `moves_san` (cadena) + `history_tail` (≤ 40) — no 200 entradas de historial
- `legal` / `history` quedan vacíos o como cola corta por compatibilidad

## Jugar contra Iris

1. Elige rival «Iris (chat)» y pulsa **Empezar**.
2. Si elegiste a Iris como rival, ya tiene el control. Si no, pulsa **Dejar jugar a Iris** (o pídeselo en el chat).
3. Cuando sea su turno, la ventana muestra **«Le toca a Iris.»** y el botón
   **Avisar a Iris**. Al pulsarlo (o con Enter o Espacio) Iris recibe en el
   chat un mensaje con la posición. La app nunca lo envía sola. Si la versión
   de Iris no tiene `askIris`, verás el texto de antes:
   **Escríbele a Iris en el chat: «te toca»**.
4. Iris debe llamar `get_state` tras cada jugada y seguir mientras
   `side_to_play` sea `ia`.

### Confirmaciones / permisos

Según la guía SDK 2 (`guia-sdk2.md`): las órdenes de la IA pasan por el
Capability Center y sus confirmaciones; **la skill describe flujos, no
concede permisos**. La guía no documenta un valor por defecto llamado
«preguntar» ni un ajuste dentro de la app para «permitir siempre» la
operación `move`. Si Iris pide confirmación en cada jugada, hay que
cambiarlo en el Capability Center / permisos de operaciones de apps de
Iris OS (fuera de este paquete).

## Rival integrado

Niveles 1–5 con presupuesto de tiempo duro (aprox. 0.35–7.5 s en esta
caja Linux). Se guarda tu jugada **antes** de que busque, para no
perderla si el worker corta a los 15 s. En Windows el margen es menor:
los niveles 4–5 deben quedar bajo ~8 s; el presupuesto ya deja holgura
respecto a 15 s.

## Operaciones (SDK 2)

| Acción | Efecto | `audience` | Argumentos |
|---|---|---|---|
| `get_state` | read | `all` | `include_legal` (bool) |
| `move` | local | `all` | `uci`, `comment`, `by` (`humano`\|`ia`\|`builtin`) |
| `new_game` | local | `all` | `opponent`, `side`, `difficulty` (1–5) |
| `undo` | local | `ui` | `plies` (1–4) |
| `set_control` | local | `ui` | `mode` (`humano`\|`ia`) |
| `set_style` | local | `ui` | `pieces`, `board` |
| `restart` | local | `ui` | _(ninguno; pasa `{}`)_ |
| `export_pgn` | read | `all` | _(ninguno; pasa `{}`)_ |
| `hint` | read | `all` | _(ninguno; pasa `{}`)_ |

Por qué: la partida (leer, jugar, empezar, exportar, pista) la usan la
ventana e Iris. Deshacer, reiniciar, ceder o tomar el control y el estilo son botones
de la persona en la ventana. Así Iris no puede quitarle el control, borrar
jugadas ni cambiar el aspecto. «Reiniciar partida» (grupo PARTIDA) vuelve a
empezar con el mismo rival, color y nivel; con una partida empezada pide
confirmación en la propia barra. Contra Iris, ese mismo clic le envía un
`askIris` corto con el estado nuevo, y `get_state` expone `game_id` y
`restarts` para que Iris lo vea aunque el aviso no llegue. Ninguna operación es solo de Iris.

`move` comprueba `context.caller`: Iris debe mandar `by: "ia"` y la ventana
`by: "humano"`. Si no coincide, devuelve `origen_no_coincide`. Sin `caller`
(Iris antiguo), se usa `by` como antes.

Todos los argumentos son obligatorios. Sin red en runtime. Respuestas
≤ 32 KiB, medidas como Core: `len(json.dumps(v, ensure_ascii=True).encode())`.

## Empaquetado

El ZIP lleva `app.json` en la raíz (sin carpeta superior) y sin cachés:

```bash
cd /workspace/iris/apps/iris-chess
rm -rf backend/__pycache__ tests/__pycache__
python3 - <<'PY'
import pathlib, zipfile
root = pathlib.Path('.')
with zipfile.ZipFile('../iris-chess.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for p in sorted(root.rglob('*')):
        if p.is_file() and not any(x in p.parts for x in ('__pycache__', '.git')) and p.suffix not in ('.pyc', '.zip'):
            z.write(p, p.as_posix())
PY
python3 tests/check_package.py ../iris-chess.zip
```

Ver también `CHANGELOG.md`, `TESTING.md`, `NOTICE.md` y `LICENSE` (MIT).
