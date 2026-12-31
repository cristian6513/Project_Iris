# Avisos de licencia y créditos — Iris Chess 0.4.2

Iris Chess es una app de IRIS OS con motor de reglas propio, rival minimax
integrado y tablero 3D con piezas generadas por torno/procedural. **No usa
modelos, tipografías ni marcas de terceros.** No contiene material de
Staunton, Chess.com, Lichess, Stockfish ni de ningún motor o set comercial.
«Chess» aquí es el nombre genérico del juego; no hay marcas registradas en
el identificador (`iris-chess`) ni en el título visible.

## Licencia del conjunto

Todo el código propio (backend, interfaz WebGL, skill, pruebas y docs) se
distribuye bajo la **MIT License** (`LICENSE`).

## Componentes

| Componente | Autor | Licencia | Dónde |
|---|---|---|---|
| Motor de reglas + PGN/FEN/perft | Cristian Betancourt | MIT | `backend/chess.py` |
| Rival minimax (α-β, PST) | Cristian Betancourt | MIT | `backend/ai.py` |
| Backend SDK 2 | Cristian Betancourt | MIT | `backend/main.py` |
| Renderer WebGL propio (sin three.js) | Cristian Betancourt | MIT | `ui/board3d.js`, `ui/math.js`, `ui/pieces.js` |
| Interfaz y widget | Cristian Betancourt | MIT | `ui/main.js`, `ui/model.js`, `ui/style.css`, `ui/widget.*` |
| Guía para la IA (skill) | Cristian Betancourt | MIT | `skill/SKILL.md` |

No se empaquetan dependencias externas. El renderer no usa Three.js ni
glTF de terceros: las mallas se generan en runtime (perfiles de torno +
extrusión 2D del caballo).

El icono del lanzador es el icono genérico `sparkle` de IRIS OS. El logo
de la ventana es un SVG original dibujado para esta app.
