# Avisos de licencia y créditos — Huerto de Iris 0.3.1

Huerto de Iris es una app de IRIS OS con arte y reglas propias. **No usa
imágenes, sprites, tipografías, sonidos ni marcas de terceros.** No contiene
material de Stardew Valley, Rusty's Retirement ni de ningún otro juego de
granjas: los cultivos, sus nombres, los tiempos, las mejoras y los dibujos
se inventaron para esta app.

## Licencia del conjunto

Todo el código propio (backend, interfaz, dibujos, skill, pruebas y docs) se
distribuye bajo la **MIT License** (`LICENSE`).

## Componentes

| Componente | Autor | Licencia | Dónde |
|---|---|---|---|
| Backend SDK 2 (crecimiento, tienda, mejoras, avisos) | Cristian Betancourt | MIT | `backend/main.py` |
| Dibujos de plantas y parcelas (SVG generado por código) | Cristian Betancourt | MIT | `ui/plants.js`, `ui/style.css` |
| Interfaz y widget | Cristian Betancourt | MIT | `ui/main.js`, `ui/model.js`, `ui/sdk.js`, `ui/widget.*` |
| Guía para la IA (skill) | Cristian Betancourt | MIT | `skill/SKILL.md` |
| Pruebas y emulador | Cristian Betancourt | MIT | `tests/` |

No se empaquetan dependencias externas ni archivos de imagen. El icono del
lanzador es el icono genérico `sparkle` de IRIS OS; el resto de dibujos son
formas SVG simples generadas en tiempo de ejecución.
