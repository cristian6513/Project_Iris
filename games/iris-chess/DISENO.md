# Diseño — Iris Chess 0.2.0

## Arquitectura

A diferencia de Freedoom IA (el juego vive en la ventana WASM y el backend
solo sincroniza), **aquí el backend es la fuente de verdad**: posee el
tablero, valida jugadas, persiste `estado.json` y calcula el rival
integrado. La UI es un visor 3D + controles que llama `move` / `get_state`
directamente. El motor de IA usa la misma API vía skill.

```
┌─────────────┐   call()    ┌──────────────────┐
│  UI WebGL   │ ──────────► │ backend/main.py  │
│  (main.js)  │ ◄────────── │  chess.py + ai   │
└─────────────┘   JSON ≤32K └────────┬─────────┘
                                     │
┌─────────────┐   app_action         │ estado.json
│  Motor de IA│ ─────────────────────┘
│  (skill)    │
└─────────────┘
```

## Piezas originales

`ui/pieces.js` define perfiles 2D (radio × altura) por tipo y los gira
(lathe) a mallas indexadas. El caballo usa una silueta 2D extruida y
torneada ligeramente. Estilos:

| id | aspecto |
|---|---|
| `iris` | opaco satinado, blancas = acento claro, negras = acento oscuro |
| `cristal` | translúcido, más gloss, emissive suave del acento |
| `neon` | base oscura + emissive fuerte del acento / accent-2 |
| `facetas` | menos segmentos, aristas marcadas, matte |

## Tablero

| id | aspecto |
|---|---|
| `tema` | casillas mezcladas con `--iris-os-accent`; marco del panel |
| `madera` | beige / caoba (adapta luminancia al claro/oscuro) |
| `noche` | azules muy oscuros, marco casi negro |

## Control humano / IA

- `opponent=builtin`: el minimax responde solo; `control` no aplica.
- `opponent=iris`: `new_game` pone `control=ia` al instante. La IA mueve
  con `by=ia` solo si `control=ia`. En el turno de Iris el tablero no ofrece
  legales; hace falta «Tomar el control» para mover sus piezas. Una jugada
  humana en *su* turno mantiene `control=ia`.
- `opponent=humano`: ambos lados los mueve la persona.

## Límites SDK 2 respetados

≤ 16 ops/args, args todos required, sin null, JSON ≤ 32 KiB, backend
stdlib con `-I -S -B`, 15 s/call, UI ≤ 2 MiB, paquete ≤ 6 MiB / 400
archivos, skill `iris-app-iris-chess`, CSP-safe (sin eval, sin CDNs).
