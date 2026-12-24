# Desarrollo y publicación

[← Índice de documentación](../README.md)

Esta guía cubre el entorno reproducible, las pruebas y la higiene mínima antes
de publicar IRIS OS.

Revisión: 2026-11-06. Antes de elegir una entrega, lee el
[estado actual](../estado-actual.md) y el plan coordinador. Los comandos de build
o publicación son procedimientos, no tareas ejecutadas por leer esta guía.

## Preparar el entorno

```bash
uv sync --extra dev
```

Extras opcionales de desarrollo (motores dentro del venv del checkout):

```bash
uv sync --extra kokoro
uv sync --extra coqui
uv sync --extra neutts
uv sync --extra hardware
```

No instales `all` salvo que realmente vayas a probar todas las integraciones:
varias dependen de hardware, Python o librerías nativas concretas.

Los botones de extras del Wizard no usan estos grupos: instalan los locks
aprobados de `core/extras_data/` en entornos aislados del perfil
(`<IRIS_HOME>/extras/`) y la voz se ejecuta en un proceso aparte. Para
regenerar un lock aprobado, en Windows x64 con CPython 3.11:

```bash
uv run --no-sync python scripts/lock_extras.py --extra kokoro
```

## Ejecutar el proyecto

```bash
uv run python -m wizard.app
uv run python -m core.agent
```

Después de una instalación editable también están disponibles `iris` y el alias
legacy `alice`.

## Pruebas

### Preparar los recursos antes de la suite Python

Las pruebas de distribución necesitan una exportación web verificada. La raíz
indicada por `IRIS_WEB_ASSETS_ROOT` debe contener `face/` y `wizard/ui/`. No es
la carpeta `face/` del checkout ni una exportación de otra revisión. El fixture
`tests/test_distribution_builds.py` usa esa raíz para construir fuera del repo.

Cuando cambian manifiestos o módulos de las apps, primero comprueba su catálogo:

```bash
node scripts/build_app_catalog.mjs --check
```

Para generar una exportación nueva, sigue [Recursos web locales](local-web-build.md).
`--verify-contract` debe coincidir con el inventario aprobado. Si el código
cambió después del último contrato, detente a identificar la diferencia: no
regeneres el contrato a ciegas ni cuentes esos errores como pruebas aprobadas.
La integración F09.6 debe reunir fuente, catálogo, contrato y exportación.

Con una exportación ya verificada, en PowerShell:

```powershell
$env:IRIS_WEB_ASSETS_ROOT = (Resolve-Path artifacts/mi-exportacion-verificada).Path
uv run --no-sync pytest -q
Remove-Item Env:IRIS_WEB_ASSETS_ROOT
```

Suite Python en un entorno donde esa variable ya está configurada:

```bash
uv run --no-sync pytest -q
```

Suite JavaScript:

```bash
node --test tests/js/*.test.mjs apps/*/tests/*.test.mjs
```

Companion:

```bash
npm --prefix companion ci
npm --prefix companion run build
cargo test --manifest-path companion/src-tauri/Cargo.toml
```

### Referencia de candidato

Cada candidato se comprueba con su
exportación y las pruebas de distribución incluidas, sin excluirlas por un
inventario atrasado. Una modificación posterior de `help.html` también exige
regenerar la exportación y comprobar el contrato para esa fuente nueva. No
sustituyas el paquete ni las evidencias del candidato ya congelado. La ejecución completa de
`COMPILAR.cmd` sigue sin comprobarse.

### Integración continua

`.github/workflows/ci.yml` define compuertas en cada cambio a
`main`, pull request y lanzamiento manual:

- Python 3.11 sobre Windows, que es la plataforma principal actual;
- Python 3.13 sobre Linux, para comprobar el extremo más reciente declarado;
- las reglas `F` de Ruff (nombres sin usar o sin definir) en `core/` y `wizard/`;
- pruebas JavaScript, pruebas de cada app (`apps/*/tests`), catálogo de apps al
  día y build web del Companion con Node 22;
- pruebas nativas del Companion con la versión Rust fijada en
  `rust-toolchain.toml`, y pruebas nativas de Desktop;
- inspección del contenido distribuible para impedir que bytecode, `.env`,
  workspaces 3D o paquetes de animación locales entren por accidente;
- construcción de `sdist` y wheel en Linux.

El workflow usa permisos de solo lectura, lockfiles y acciones fijadas por
commit. No recibe credenciales, no conecta un proveedor y no activa cámara,
micrófono, GPU ni servicios externos. Por tanto, pasar CI es una compuerta de
código reproducible, no reemplaza el smoke test físico de una release.
No atribuyas a CI resultados de suites que su workflow aún no invoca.

`.github/workflows/windows-nightly.yml` corre cada noche, o a mano, lo que CI se
salta por falta de herramientas: las pruebas de navegador (Playwright con Edge),
las del 7-Zip real y las que necesitan el motor de IA fijado. Descarga cada
pieza comprobando su hash, y falla si alguna prueba se sigue saltando. En un PC
esas pruebas usan `IRIS_SITE_PLAYWRIGHT` e `IRIS_SITE_BROWSER_CHANNEL`,
`IRIS_7ZIP`, `IRIS_RUNTIME_CACHE`, `IRIS_ENGINE_ROOT` e `IRIS_ENGINE_PYTHON`;
`tests/test_engine_contract.py` también encuentra solo el motor de un IRIS
instalado, si es el mismo que fija `scripts/runtime_sources.json`.
El instalador Companion solo puede aparecer dentro del canal de release
dedicado y debe coincidir con el SHA-256 de su manifiesto.

Una release necesita además pruebas manuales de OAuth, proveedor real,
micrófono, cámara, wake word, GPU, acceso LAN e instalador del Companion.

## Organización del código

```text
core/          Runtime y servicios
wizard/        Instalación y configuración
face/          Interfaz y avatar
companion/     Aplicación Tauri
personality/   Plantillas
scripts/       Utilidades y validaciones
tests/         Pruebas automatizadas
docs/          Guías y registros técnicos
apps/          Manifiestos, módulos y plantillas de apps propias
desktop/       Ventana Windows, runtime launcher e instalador versionado
tools/skills/  Fuentes de skills compartidos para colaboradores
```

Evita ampliar archivos centrales ya grandes si una responsabilidad puede vivir
en un módulo probado y reutilizable.

## Política del repositorio

Se versionan:

- código y documentación;
- lockfiles;
- manifiestos;
- licencias y avisos de terceros;
- recursos que la UI carga en ejecución;
- el modelo de MediaPipe requerido por el Companion.

No se versionan:

- `.env` o credenciales;
- configuración local de agentes;
- entornos y cachés;
- `node_modules`, `target`, `dist` o instaladores;
- workspace `assets/`, Blender y renders de QA;
- avatares de usuario;
- paquetes VRMA de terceros;
- modelos descargados.

Si un recurso artístico debe formar parte del producto, muévelo conscientemente
a `face/public/assets/`, optimízalo, documenta su origen/licencia y comprueba
que una referencia de runtime lo utiliza.

## Antes de publicar cambios

Antes de cada push verifica el árbol, la rama, el remoto y el upstream; no
deduzcas un estado limpio o una publicación a partir de una guía anterior:

```bash
git rev-parse --show-toplevel
git status
git remote -v
git branch -vv
```

No uses `push --force` por rutina ni publiques archivos ignorados solo para que
una demo funcione. Si cambia la visibilidad del remoto, confirma antes la
licencia, los assets redistribuibles y que el historial no contenga secretos.

## Checklist de pull request

- [ ] Cambio enfocado y comprensible.
- [ ] Pruebas nuevas o actualizadas.
- [ ] Suites relevantes aprobadas.
- [ ] Sin secretos, rutas personales o binarios generados.
- [ ] Documentación pública actualizada.
- [ ] Documento maestro actualizado si cambió arquitectura o producto.
- [ ] Riesgos manuales anotados.

## Checklist de release

- [ ] Versión única y coherente.
- [ ] Matriz de Hermes revisada.
- [ ] Instalación limpia y reparación verificadas.
- [ ] Catálogo de proveedores actualizado.
- [ ] OAuth/API key probados sin exponer credenciales.
- [ ] Voz, cámara y LAN probados con consentimiento.
- [ ] Companion firmado o marcado claramente como no firmado.
- [ ] Artefactos y hashes generados desde un árbol limpio.
- [ ] Los pasos de [Próxima versión](#próxima-versión).
- [ ] Licencias de dependencias y [recursos artísticos](art-credits.md) revisadas.

## Próxima versión

Pasos que **solo** hacen falta para la beta siguiente a la publicada. Al terminarla, borra de
aquí lo que ya esté hecho. Qué versión está publicada: [Estado actual](../estado-actual.md).

**Antes de compilar**

- [ ] Regenerar la exportación web y `scripts/release_web_assets.json`.
- [ ] Compilar también Desktop Companion: lleva su propia copia del avatar.
- [ ] Si se añadió un modelo, una imagen o una animación de terceros, apuntarlo en
      [Recursos artísticos](art-credits.md).

**En la máquina virtual, con el instalador exacto**

- [ ] Instalar en un Windows limpio y actualizar desde la beta publicada.
- [ ] Desinstalar **sin marcar** la casilla. Antes, `verificar-instalacion.ps1 -Fase preparar-datos`;
      después, `-Fase desinstalado`. El perfil y los datos de las ventanas deben seguir ahí.
- [ ] Repetirlo con la casilla **marcada** y `-Fase desinstalado -BorreMisDatos`. Deben
      desaparecer el perfil y las carpetas `os.iris.desktop` y `os.iris.desktop-companion`, y
      quedarse los datos del motor de IA.
- [ ] Cerrar el motor de IA a la fuerza y ver que Iris lo abre sola y lo dice.

**Al publicar**

- [ ] Actualizar la beta en el [README](../../README.md) y en [Estado actual](../estado-actual.md).
      `tests/js/docs_current.test.mjs` falla si no dicen la misma.
- [ ] Mover en Estado actual lo de «Solo en el código» a «Publicado».
- [ ] En [Instalación](getting-started.md#desinstalar), quitar las dos notas que distinguen la
      versión publicada de la próxima.
- [ ] Desde el árbol del que salió la versión:
      `node scripts/module_versions.mjs --write <versión>`.

**En la web, el mismo día**

- [ ] Regenerar el avatar de la demo con `python pagina-iris/demo/tools/build_web_avatar.py`.
      Hasta entonces falla a propósito la prueba que compara la demo con `iris.vrm`.
- [ ] En `pagina-iris/privacidad/index.html`, apartado «Cómo borrarlo todo», cambiar dos frases
      que describen el desinstalador anterior:
  1. La casilla pasa de «Borrar también mi perfil de Iris» a «Borrar también mi perfil de Iris y
     los datos de sus ventanas».
  2. «Borra a mano lo que el desinstalador conserva» ya no debe pedir que se borren
     `%LOCALAPPDATA%\os.iris.desktop` ni `%LOCALAPPDATA%\os.iris.desktop-companion` si se marcó la
     casilla. Quedan `%LOCALAPPDATA%\hermes` y, si acaso, el modelo de voz a texto.
- [ ] Desplegar la web y la demo juntas.

**Después de subir el código**

- [ ] Mirar la primera ejecución nocturna de `.github/workflows/windows-nightly.yml` (4:23 UTC).
      Empieza sola cuando el archivo está en la rama principal.

## Orden de integración de un candidato

1. Cerrar los cambios previstos y las revisiones de esa fuente. Las pruebas de
   mutación deben usar copias aisladas y no solaparse con una exportación/build
   de los archivos que modifican.
2. Generar/revisar el catálogo de apps y una exportación web nueva. Contrastar
   el inventario y dejar identificado el contrato usado.
3. Ejecutar las suites afectadas y las generales requeridas, con su entorno de
   distribución correcto. Conservar fallos y omisiones en el informe.
4. Preparar runtimes, staging, instaladores y sus verificaciones según
   [Desktop](../../desktop/README.md). El motor empaquetado se toma de
   `scripts/runtime_sources.json`; no se actualiza con un `pip install` suelto.
5. Verificar payload, hashes, procedencia y firma declarada; después hacer la
   QA del EXE exacto. Un build válido no demuestra que haya pasado Windows limpio.

No se considera un candidato estable si su exportación mezcla revisiones. Los
intentos anteriores se conservan identificados y no se borran como parte de una
actualización documental. Los commits y la publicación se rigen por la
autorización de la tarea; esta lista no los ejecuta ni los autoriza por sí misma.

### Sustitución revisada de Edge-TTS en Hermes

**Hoy no se usa:** desde Hermes 1.0.0, `dependency_overrides` está vacío en
`scripts/runtime_sources.json`. El mecanismo se conserva por si hace falta otra vez. Con
Hermes 0.21.6 sustituía Edge-TTS 7.2.7 por 7.3.1 sin tocar el código, el pyproject ni el
uv.lock de Hermes: solo cambiaba ese bloque del lock Windows de distribución.

`scripts/runtime_dependency_overrides.py` valida la declaración exacta de
`scripts/runtime_sources.json`: runtime, revisión, Python, versiones y hashes.
También reconstruye la huella del lock anterior para comprobar que no cambió
otra dependencia. Constructor, inventario y verificador privado aplican la
misma política. La excepción queda registrada en el pin y en la salida JSON
del grafo; no desactiva la validación de requisitos transitivos. Una revisión
de Hermes, Python u otra versión de Edge requiere revisar esta excepción.

La prueba debe usar la herramienta TTS de Hermes y su Python privado, generar
un archivo MP3 y Ogg/Opus decodificables y no depender de enviar mensajes a
una cuenta real. Así se comprobó la única vez que hizo falta, en octubre de 2026 con Hermes
0.21.6: informe de entonces (informe interno no distribuido).

## Registros de diseño

El [documento maestro](../iris_os_master.md) conserva decisiones, backlog,
riesgos y evidencia. Los planes especializados sirven como historial técnico,
no como promesa automática de que todo esté disponible.
