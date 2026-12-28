# Iris corre 0.4.4

Minijuego sin conexión para IRIS OS: Iris corre por la ciudad, los tejados, el metro y un servidor,
salta y se agacha ante los virus, recoge chips y poderes y derrota al jefe.

- **Saltar:** Espacio, ↑, W, clic o toque. Mantén pulsado para saltar más alto; suelta pronto para un salto corto.
- **Agacharse:** ↓ o S mientras se mantiene (en el aire, cae más rápido). En táctil: toca la franja de abajo
  (30 % inferior del juego), desliza hacia abajo o mantén pulsado «Agacharse». También hay un botón «Saltar».
- **Pausa:** P, Esc o el botón «Pausa». Se pausa sola si ocultas la ventana o pierde el foco.
- **Chips (microchip animado):** recógelos corriendo (bajos) o saltando (altos). Cada 5 chips, un escudo (icono animado sobre Iris y en el marcador) que aguanta un choque. Mientras lo tienes, puedes guardar hasta 4 chips para cargar antes el siguiente. No suman puntos.
- **Enemigos:** virus (saltar), saltarín desde el nivel 2 (bota; saltar), volador desde el nivel 3 (agacharse o
  saltar a tiempo) y dron desde el nivel 4 (se lanza en picada; el rayo rojo marca dónde termina).
- **Poderes:** imán de chips (8 s), cámara lenta (6 s) y doble salto con alas (10 s). Se ven arriba a la izquierda con su tiempo.
- **Zonas:** cambian cada 1500 puntos (Ciudad → Tejados → Metro → Servidor y vuelta a empezar).
- **Jefe:** a los 2200 puntos y luego cada 2000 después de derrotarlo. Salta el pulso naranja y agáchate bajo el láser rosa. El núcleo turquesa tiene forma de diamante, un halo y una etiqueta propia. Sigue la indicación para recogerlo al pasar y devolverlo al jefe. Tres impactos dan la victoria y +300 puntos. Si pierdes un núcleo puedes volver a intentarlo en la misma pelea.
- **Reto:** uno al azar por partida (+150).
- **Niveles:** la velocidad sube a los 150, 400, 750, 1200 y 1800 puntos y ahí se queda (valores provisionales).
- **Sonido:** botón o tecla M (apagado por defecto). Reproduce «Salto de Neón» en bucle durante la partida. Al pausar o minimizar se detiene; al continuar retoma desde el mismo punto. El botón también silencia los efectos.
- **Iniciar y reintentar:** usa el botón de la tarjeta, Espacio o toque. Iris empieza en el suelo. Después de un choque hay un breve bloqueo para evitar reinicios accidentales.

El récord, las partidas jugadas y el ajuste de sonido se guardan en `corre.json`, dentro de la
carpeta de datos de la app. No usa Iris (IA), red, cuentas ni rastreo.

## Archivos
- `ui/game.js`: lógica pura (física con paso fijo, separación justa, enemigos, poderes, jefe, reto, colisiones).
- `ui/main.js`: ventana, dibujo en canvas y controles. `ui/sprites.js` + `ui/sprites/`: tiras PNG y fondos.
- `ui/sound.js`: música y efectos. La pista Opus estéreo de 51,2 s se distribuye en un recurso JSON que el SDK 2 admite y se carga al empezar con el sonido activo.
- `backend/main.py`: récord y sonido (acciones `get_state`, `guardar_partida`, `ajustes`, solo de ventana). El formato de los datos se conserva al actualizar.

## Sprites
El arte original es de Cristian. Los tres sprites nuevos del jefe se generaron con ImageGen y se prepararon como GIF y tiras PNG de ocho cuadros. Los GIF animados se pasaron a tiras PNG (los cuadros se dibujan en el
canvas, no se depende de que un `<img>` GIF se anime). Detalle en `tests/assets/sprites-origen.json`.
- Iris: reposo (6 cuadros), correr (9), salto (4 cuadros recogidos) y choque (6), celdas de 128 × 140 con los pies en la misma línea.
  Agachada: cuadro recogido del salto, aplastado (no hay dibujo propio de agacharse).
- Virus (6 cuadros, girado para mirar a la izquierda), volador (6), saltarín (6), dron (6) y jefe (6, 192 px).
- Iconos de poder (imán, reloj de arena, alas): PNG fijos de 64 px, animados en código.
- Fondos: ciudad (0.1.1) y tejados, metro y servidor (0.3.0), cada uno en capa alta y capa de suelo que se repiten en horizontal.
  Las uniones al repetir están mezcladas, pero en los fondos nuevos puede notarse algún corte suave en edificios o paneles.
