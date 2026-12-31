# 0.3.3 — 2026-12-30

- **Ningún PDF se abría en IRIS instalado.** Salía «No se pudo cargar el lector de PDF:
  Cannot assign to read only property 'toString'». La ventana de IRIS protege una parte
  básica de JavaScript y la biblioteca que guarda los PDF necesitaba escribir en ella. En
  un navegador normal no pasa, y ahí se había probado. Las pruebas ya imitan esa protección.

# 0.3.2 — 2026-12-26

- Viene con IRIS desde la versión 0.9.16.
- Si «Aprende con Iris» no está instalada, el botón para llevarle el cuestionario lo dice
  y deja tus apuntes copiados. Antes parecía un fallo.

# 0.3.1 — 2026-12-26

- El panel «Copias y datos» tiene fondo opaco. Con los temas de vidrio de IRIS el
  texto se mezclaba con lo de detrás. También usa los colores reales del tema.
- El diseño se adapta al ancho de la ventana de la app, no al de toda la pantalla:
  en una ventana estrecha ya no se corta nada.
- Textos sin palabras técnicas cuando la versión de IRIS es muy antigua.
- El mensaje que se envía a Iris se lee normal. Antes traía nombres internos
  («leer_texto», «guardar_respuesta»); ahora van aparte.
- El botón flotante «Lectura sin distracciones» se lee sobre páginas blancas y ya no
  tapa el final de las respuestas del panel de Iris.
- «1 página» en vez de «1 páginas».
- La guía de la app avisa a la IA de que no la edite. En un repaso automático el
  motor de IA la cambiaba, y después la Iris Store ya no dejaba actualizar la app.

# 0.2.0 — Mejoras para IRIS OS (2026-11-21)

- Paquete compatible con el límite de 512 KiB por archivo de IRIS.
- Motor PDF comprimido localmente, con sus bytes originales y licencias conservados.
- Botón «Lectura sin distracciones», atajo F y Escape para volver a los controles.
- Se conservan anotaciones, firmas, formularios, organización y guardado de copias.

# Cambios

## 0.1.0

- Primera versión: lector con miniaturas, búsqueda, zoom, modo oscuro con
  páginas invertidas y recientes; anotaciones (resaltar, subrayar, notas,
  dibujo, texto, firma dibujada o escrita), formularios AcroForm; organizar
  (girar, mover, eliminar, unir, dividir, extraer); «Guardar una copia» y
  «Guardar en el original» con confirmación; Iris: resumen, «Explícame
  esto» y quiz con paso a «Aprende con Iris»; widget «Seguir leyendo».
- PDF.js 5.4.624 con un cambio de una línea en `getPage` (ver `NOTICE`):
  su `PagesMapper` global hacía fallar páginas altas al unir dos PDF.
