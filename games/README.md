# Las apps que vienen con IRIS

Tres juegos y dos lectores de Iris Store que IRIS trae dentro e instala sola en cada perfil. La
carpeta se llama `games/` porque empezó con los juegos:

| Carpeta | App | Versión |
| --- | --- | --- |
| [`iris-chess/`](iris-chess/README.md) | Iris Chess: ajedrez contra Iris | 0.4.2 |
| [`huerto-de-iris/`](huerto-de-iris/README.md) | Huerto de Iris: siembra y cosecha con ella | 0.3.1 |
| [`iris-corre/`](iris-corre/README.md) | Iris corre: carrera sin fin | 0.4.4 |
| [`lector-documentos/`](lector-documentos/README.md) | Lector de documentos: Word, Excel, PowerPoint, OpenDocument y texto | 0.3.2 |
| [`lector-pdf/`](lector-pdf/README.md) | Lector PDF: leer, anotar y organizar | 0.3.3 |

Son apps normales del [SDK 2](../docs/guides/community-apps-python.md): el mismo ID, la misma
carpeta de datos y la misma forma de quitarlas que si alguien las instala desde un .zip. No van en
[`apps/`](../apps/README.md), que es para las apps fijas del escritorio.

## Cómo llegan a cada perfil

[`core/included_games.py`](../core/included_games.py) los instala o los actualiza al abrir IRIS,
cuando Iris ya está en pantalla. Usa solo esta carpeta (en un IRIS instalado,
`share/iris-os/games/`) y solo si los archivos son exactamente los que el código espera: la huella
de cada una está escrita en `GAMES`. Las de `READERS` salen con las aplicaciones de siempre y no
en **Juegos**.

- Si el perfil ya tiene la misma versión o una más nueva, no la toca. Si es más vieja, la actualiza
  y conserva sus datos.
- Si alguien desinstala una, IRIS no la vuelve a poner. Se recupera en
  **Iris Store › Vienen con IRIS › Recuperar**.

## Cambiar una app

1. Cambia los archivos, sube la versión en su `app.json` y escribe en su `CHANGELOG.md`.
2. Comprueba el paquete: `.venv/Scripts/python.exe scripts/app_package_tool.py check games/<id>`.
3. Pasa sus pruebas: `.venv/Scripts/python.exe -m pytest tests/test_included_games.py`.
4. Escribe la huella nueva en `GAMES`. La da `.venv/Scripts/python.exe -m core.included_games`.
5. Si añades o quitas un archivo, ponlo también en `pyproject.toml`, `MANIFEST.in` y
   `scripts/runtime_layout.py`. La prueba del paso 3 dice cuál falta.

Se instalan `app.json`, `ui/`, `backend/` y `skill/`. Las pruebas y los demás documentos se quedan
en el repositorio.

## Licencias y créditos

El código tiene licencia MIT; cada carpeta lleva su `LICENSE` y su `NOTICE`. Los dibujos son arte
del dueño del proyecto. Tres efectos del jefe de Iris corre (`jefe-laser.png`, `jefe-nucleo.png` y
`jefe-pulso.png`) se crearon con ImageGen. «Salto de Neón», la música de Iris corre, está hecha con
código: no usa grabaciones ni muestras de otras personas.

Lector PDF incluye PDF.js (Mozilla, Apache 2.0) y pdf-lib (MIT). Sus licencias completas están en
[`lector-pdf/LICENCIAS-TERCEROS.md`](lector-pdf/LICENCIAS-TERCEROS.md) y viajan con la app.
