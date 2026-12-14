# Lector de RAR y 7z (7-Zip)

Los avatares MMD (PMX) suelen descargarse en RAR o 7z. El navegador solo lee ZIP,
así que Core convierte esos archivos al mismo tipo de ZIP con **7-Zip 26.06**
(`7z.exe` y `7z.dll`), incluido sin modificar en `tools/7zip/` de la instalación.
La versión de Windows 10 de `tar.exe` no trae LZMA (la mayoría de los 7z) y la
de varias compilaciones no lee RAR5/RAR7; 7-Zip lee ambos.

## Origen y hashes

`scripts/archive_tool_sources.json` fija el instalador oficial x64
(`7z2606-x64.exe`), el código fuente (`7z2606-src.7z`), los dos binarios y sus
avisos (`License.txt`, `readme.txt`), todo con SHA-256. Ambos archivos vienen del
release oficial `ip7z/7zip` 26.06 en GitHub, cuyos hashes coinciden con los que
GitHub publica para esos assets.

| Archivo | SHA-256 |
| --- | --- |
| `7z2606-x64.exe` | `9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec` |
| `7z2606-src.7z` | `e0364d39e8208557d939472c9a12d02ed1c12f45ca402e3b408bcaa63b36dd93` |
| `7z.exe` | `dc0493429fe28136fcb177a0e77c9875cbb3b0bff5f2f8eeba4df302e98cef76` |
| `7z.dll` | `500db9eb17f3c21b729ba41dd02ecfe1823da05028c7e4ba129084cc74cc364e` |

## Preparar el paquete

```powershell
.venv\Scripts\python.exe -B -m scripts.build_archive_tool --output <carpeta-nueva> --cache-root <cache> --sources-cache <cache> --offline --seven-zip "C:\Program Files\7-Zip\7z.exe"
```

El instalador nunca se ejecuta. Cada archivo se lee a un pipe con el 7-Zip de la
compilación (`--seven-zip`, el mismo que ya pide la compilación nativa) o, sin esa
opción, con el `tar.exe` de Windows 11 o Windows Server 2025, y debe coincidir con
su hash. El productor comprueba también que los binarios solo importen DLL del
sistema y crea dos ZIP deterministas:

- `iris-archive-tool.zip`: `tools/7zip/7z.exe`, `tools/7zip/7z.dll` y
  `licenses/7zip/` (avisos, `NOTICE.txt`, `components.json`, `sources.json`);
- `iris-archive-tool-sources.zip`: el código fuente oficial.

`build_personal_native.py` lo prepara solo y copia ambos al caché del runtime;
`prepare_private_runtime.py` exige los dos con sus hashes (`archive_tool` en
`scripts/runtime_sources.json`) y añade 7-Zip y sus avisos al inventario.
**Publicar `iris-archive-tool-sources.zip` junto a cada instalador que lo
incluya**, como las fuentes del Bash privado.

## Actualizar 7-Zip

7-Zip corrige con frecuencia fallos de sus descompresores. Para cambiar de
versión: descargar del release oficial el instalador x64 y el código fuente,
anotar en `archive_tool_sources.json` la versión, las URL y todos los hashes
(instalador, fuente, `7z.exe`, `7z.dll` y avisos), volver a preparar el paquete
y actualizar en `runtime_sources.json` los hashes de `archive_tool`
(`sha256`, `source_sha256` y `build_sources_sha256`).

## En ejecución

`core/avatar_archives.py` solo usa el 7-Zip de la instalación verificada; nunca
descarga nada ni usa otro 7-Zip del sistema. En una copia de desarrollo usa
`IRIS_7ZIP` (ruta a un `7z.exe`) o un 7-Zip instalado en Program Files. Cada
conversión lista el archivo, comprueba rutas, enlaces, cifrado, partes y
tamaños, extrae solo el modelo y las texturas que usa a una carpeta temporal
privada (sin consola, con tiempo límite y contraseña ficticia para que un archivo
cifrado falle en vez de pedirla), vuelve a comprobar lo extraído y crea un ZIP
deflate con nombres UTF-8 que pasa la misma validación que cualquier avatar PMX.
La carpeta temporal se borra siempre.

[← Licencias](licenses.md)
