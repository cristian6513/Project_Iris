# Licencias de terceros

> Disponibilidad por versión/candidato: [Estado actual](../estado-actual.md).
> Los resultados fechados de esta guía corresponden a aquella comprobación,
> no a una validación nueva de todos los ejecutables.

El código propio de IRIS OS tiene licencia MIT. La versión para Windows incluye además
Hermes Agent (Nous Research, MIT), dos runtimes privados de Python con sus
paquetes, bibliotecas nativas de audio y aceleración, y las bibliotecas y fuentes
de la interfaz. Cada componente conserva su propia licencia.

Para abrir avatares en RAR y 7z, el runtime incluye `7z.exe` y `7z.dll` de
7-Zip 26.06 sin modificar (Igor Pavlov; GNU LGPL 2.1 o posterior, partes BSD de
3 y 2 cláusulas y la restricción unRAR del descompresor RAR). Sus avisos están
en `licenses/7zip/` y aparecen en el Manual como **Lector de RAR y 7z (7-Zip)**.
Su código fuente, `iris-archive-tool-sources.zip`, acompaña al instalador; véase
[Lector de RAR y 7z](archive-tool-build.md).

Para el permiso **Control del equipo**, el runtime incluye cua-driver 0.52.0
(Cua AI, Inc., MIT; [trycua/cua](https://github.com/trycua/cua)) en
`tools/cua-driver/`: el archivo publicado
`cua-driver-rs-0.52.0-windows-x86_64-binary.zip`, fijado por versión y SHA-256 en
`scripts/runtime_sources.json` (`cua_driver`). De ese archivo solo se incluyen
`cua-driver.exe` y los dos ayudantes que lanza (`cua-driver-uia.exe` y
`cua-cursor-theme.exe`), firmados por Cua AI, Inc.; el SDK para otros programas
(`cua_driver_sdk.dll`, `cua_driver_node_runtime.node` y `cua_driver_abi.h`) queda
fuera, y cualquier otro contenido detiene la compilación. Se descarga al preparar el
paquete, nunca en el PC del usuario, y el motor de IA no descarga otro: IRIS le
indica siempre el incluido y apaga sus estadísticas de uso y su búsqueda de
actualizaciones. Su aviso MIT está en
`licenses/cua-driver/` y aparece en el Manual como **Control del equipo
(cua-driver)**. La extensión de percepción OmniParser (AGPL) no se incluye.

Desde Hermes 1.0.0, Google (Gemini) ya no viene dentro de Hermes: es el plugin
oficial `google` de
[hermes-official-plugins](https://github.com/NousResearch/hermes-official-plugins)
(Nous Research, MIT). El runtime lo incluye en
`hermes/plugins/model-providers/google/`, fijado por hash en la revisión
`436d7be866a2fafa046a1c14e97ac1474bb7f767`; se descarga al preparar el paquete,
nunca en el PC del usuario. Su `LICENSE` añade un aviso para forks y
redistribuciones: deben usar su propio cliente OAuth de Google y no el de Nous
Research. Por eso IRIS solo incluye el acceso con clave de API de Gemini: el
acceso «Sign in with Google (AI Ultra)» y sus módulos (`account*.py`, `dpop.py`)
no se copian y el plugin no lo registra (parche `gemini-api-key-only`). La
licencia aparece en el Manual dentro de **Hermes Agent**.

Los inventarios y sus cantidades cambian con cada versión: consulta los de la que
tengas instalada.

## Dónde verlas

En el asistente, el botón **Licencias** de la cabecera abre el módulo
**Licencias** del Manual. En Iris Desktop se abre dentro de la misma
ventana. La lista se puede filtrar por paquete o licencia y cada aviso se abre
como texto. Los archivos de código fuente incluidos por cumplimiento (por
ejemplo FFmpeg, Opus o LAME) aparecen en la lista, pero no se abren como texto;
están en la carpeta `licenses/` de la instalación.

## De dónde sale la lista

La lista no está escrita a mano. Se lee de los inventarios que se generan al
preparar el paquete:

| Inventario | Contenido |
| --- | --- |
| `runtime-inventory.json`, junto al descriptor de runtime (A08.4) | Python y paquetes de los runtimes de Iris y Hermes, Hermes Agent, audio y bibliotecas nativas. |
| `face/web-assets.json`, dentro de Iris (A08.3) | Bibliotecas web y fuentes de la exportación verificada. |
| `desktop/licenses.json` | Dependencias enlazadas en la ventana nativa de Iris. |
| `companion/licenses.json` | Componentes del Companion incluido, cuando el manifiesto lo declara. |
| `installer/licenses.json` | Componentes del instalador Windows. |

`wizard/licenses.py` solo sirve un archivo que uno de esos inventarios cita
como licencia o aviso. Antes de mostrarlo comprueba que el tamaño y el SHA-256
coincidan con los registrados, que esté dentro de la instalación y que ningún
symlink o junction lo redirija. No es un lector genérico de archivos: una ruta
que no aparece en el inventario, una ruta absoluta o con `..`, y los archivos
binarios se rechazan. Si falta un inventario o está incompleto, el Manual lo
dice («falta parte del inventario: repara Iris») en lugar de completar la lista.

En desarrollo no existe el inventario del runtime privado: el Manual muestra la
licencia de IRIS OS e indica que la lista completa se genera al preparar el
paquete. Las de las dependencias de desarrollo se consultan en sus paquetes.

## Extras y recursos aportados

- Lector PDF, que viene con IRIS, incluye PDF.js 5.4.624 (Mozilla, Apache 2.0) y pdf-lib 1.17.1 (MIT).
  Sus licencias no salen en la lista del Manual: están completas en
  [`games/lector-pdf/LICENCIAS-TERCEROS.md`](../../games/lector-pdf/LICENCIAS-TERCEROS.md), y en una
  instalación, en `share/iris-os/games/lector-pdf/`.
- Los extras opcionales de voz (A08.5) se descargan después de instalar y viven
  en el perfil. Sus licencias están en los `dist-info` de su entorno aislado.
- El avatar de IRIS (`face/animations/iris.vrm`) **no** está bajo la licencia MIT:
  se incluye solo como avatar predeterminado de IRIS OS, sin permiso para
  redistribuirlo ni modificarlo
  ([LICENSE-IRIS-VRM.txt](../../face/animations/LICENSE-IRIS-VRM.txt) y sus
  metadatos VRM).
- La silla gamer, los gestos hechos con Tripo AI y los demás recursos artísticos de
  terceros están en [Recursos artísticos](art-credits.md).
- Avatares, voces, música y animaciones que añada el usuario no adquieren la
  licencia de Iris por importarlos. Revisar permisos antes de redistribuirlos.
- El pin actual excluye `fetch-use==0.4.0` por falta de texto verificable de
  licencia. Esto elimina las funciones de proxy cloud de Browser Use, no la
  navegación HTTP normal. La excepción está ligada a versiones revisadas;
  véanse [Actualizaciones de Hermes](hermes-updates.md) y el manifiesto del pin.

[← Índice de documentación](../README.md)
