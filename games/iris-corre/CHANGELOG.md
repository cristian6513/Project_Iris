# Cambios

## 0.4.4

- Abre antes: los dibujos se cargan por partes y mientras tanto se lee «Cargando dibujos…».
- La tarjeta de inicio cabe entera en ventanas pequeñas.
- Si un dibujo falla al cargar, se pide otra vez antes de usar figuras simples.

## 0.4.3
- Arte de píxeles nuevo para el núcleo, el pulso y el láser. Los tres se animan en tiras de ocho cuadros; con movimiento reducido conservan un cuadro fijo.
- La capa alta del Servidor se guarda como WebP sin pérdida para dejar espacio a los sprites.

## 0.4.2
- El núcleo turquesa tiene etiqueta, halo, trayectoria curva al salir y un sonido propio.
- El pulso naranja gira y deja chispas. El láser rosa tiene una estela recta. Al devolver el núcleo se ve el recorrido y el impacto sobre el jefe.

## 0.4.1
- El jefe virus avisa por dónde llegará su ataque y alterna pulsos bajos, láseres altos y ráfagas.
- La victoria requiere devolver tres núcleos con salto o agachada. Su barra de vida refleja los impactos y el premio sigue siendo de +300 puntos.

## 0.4.0
- Banda sonora «Salto de Neón» en bucle, sincronizada con pausa y reanudación. Sonido y récord conservan los datos de la instalación.
- Inicio, pausa y fin de partida con acciones visibles, mejor lectura de puntos y zona y controles táctiles dedicados.
- Se pueden guardar hasta cuatro chips para el siguiente escudo. El fondo acompaña la distancia real cuando se activa Cámara lenta.
- La partida comienza con los pies en el suelo. Los avisos esenciales del dron se ven también con movimiento reducido.

## 0.3.0
Más variedad para que el nivel máximo no se vuelva repetitivo. Arte nuevo de Cristian.
- **Agacharse:** ↓ o S (mientras se mantiene). En el aire, caída rápida. En táctil, tocar la franja
  inferior del juego (30 %) o deslizar hacia abajo. Saltar levanta a Iris al instante.
- **Enemigos nuevos**, por nivel: virus saltarín (nivel 2, bota en el sitio: saltarlo), virus volador
  (nivel 3, a la altura de la cabeza: agacharse o saltar a tiempo) y dron (nivel 4, llega alto y se lanza
  en picada; un rayo rojo marca dónde acaba: abajo = saltar; desde el nivel 5 algunos acaban a media
  altura = agacharse). Los rápidos llegan a Iris cuando llegaría un virus normal: la separación justa se mantiene.
- **El virus de siempre ahora mira a la izquierda**, hacia Iris, como los nuevos (tira girada en horizontal).
  Los cuatro enemigos nuevos y el jefe ya venían mirando a la izquierda.
- **Zonas** cada 1500 puntos con fundido de 1,2 s: Ciudad (la de antes) → Tejados → Metro → Servidor → Ciudad…
  Cada fondo tiene dos capas (fondo lento y suelo al paso de Iris) y los pies pisan el suelo de cada dibujo.
- **Poderes** (de vez en cuando en un hueco, desde ~220 puntos): imán de chips (8 s), cámara lenta (6 s, el
  mundo al 68 %) y doble salto con alas (10 s, un salto extra en el aire; las alas salen a la espalda de Iris).
  Los iconos fijos se animan en código: flotan, laten, brillan y tienen chispas que giran. Marcador arriba a
  la izquierda con anillo de tiempo (parpadea los últimos 2 s).
- **Jefe:** a los 2200 puntos (ya en el nivel máximo) y luego cada 2000. Entra por la derecha, brilla y
  destella en la boca antes de cada disparo (virus, voladores y saltarines) durante 14 s y se retira.
  Aguantarlo da +300 puntos. Barra «JEFE · ¡aguanta!» arriba.
- **Reto por partida** (uno al azar, se ve al empezar y en el marcador): juntar 15 chips, esquivar 4
  voladores, recoger 2 poderes o superar 5 saltarines. +150 puntos al cumplirlo.
- Los puntos son distancia + premios (jefe y reto). Avisos en pantalla al cambiar de zona, coger un
  poder, llegar el jefe, superarlo o cumplir el reto. Sonidos nuevos (siguen apagados por defecto).
- Fin de partida: muestra los jefes superados y si se cumplió el reto.
- Pruebas: jugador automático con búsqueda que sobrevive 150 s (2 jefes) sin gastar el escudo en 8
  semillas a 60 y 144 fps y en vistas de 640 y 1400; pruebas de cada enemigo, zona, poder, jefe y reto.

## 0.2.1
- Arreglo crítico («ahora no me carga» en IRIS 0.2.0): con un anfitrión que no da alto a la app,
  el escenario quedaba a 0 px (flex-basis 0 y el ajuste por contenedores ancestros no encontraba
  ninguno medible): sin canvas visible y con la tarjeta de inicio recortada. Ahora el escenario usa
  `aspect-ratio: 2.8 / 1` (alto a partir del ancho) y, como respaldo, la app fija solo el min-height
  del propio escenario con la misma proporción. Se quitó la medición de contenedores del anfitrión.
- Errores de arranque, tamaño o dibujo se muestran en la línea de estado y en la consola
  (`[iris-corre]`) en lugar de dejar la zona en blanco.

## 0.2.0
- Arreglo: en IRIS el juego salía como una franja diminuta. Ahora el escenario se mide sin
  transformaciones (clientWidth/clientHeight), el canvas no decide su tamaño y, si la ventana no
  da alto, se usa uno proporcional. El juego llena el alto y adapta el ancho visible (640–1400).
- Arreglo: tras pulsar un botón con el ratón, Espacio vuelve a saltar (el foco regresa al juego).
  Con teclado, Enter/Espacio siguen activando el botón enfocado.
- Arreglo: se pausa cuando el foco sale del juego hacia otra parte de IRIS.
- Clases CSS con prefijo propio `irc-` (antes `ic-`, el mismo que Iris Chess).
- Velocidad por niveles de puntos (provisionales): 0 → 330, 150 → 390, 400 → 450, 750 → 510,
  1200 → 560, 1800 → 600 (tope). Cambio suave en cada subida. Se muestra «Nivel N».
- Chips de datos (GIF animado de Cristian), bajos o altos, en los huecos entre virus. No suman puntos.
  5 chips = escudo (GIF animado de Cristian, sobre la cabeza de Iris y en el marcador) que aguanta
  un choque, con 1,2 s de invulnerabilidad. No se acumulan escudos.
- Arreglo: dentro de una ventana sin alto definido, la raíz se ajusta al hueco real del contenedor
  del anfitrión (medido con la raíz colapsada); la barra puede ocupar 1 o 2 filas y el escenario
  absorbe el resto. La ayuda pasa a la tarjeta de inicio/pausa/fin (sin pie que se recorte).
- Chips desde el principio: el primer hueco válido siempre lleva uno y luego ~80 % de los huecos.

## 0.1.1
- Virus animado y fondo de ciudad dibujados por Cristian (sustituyen los del código).
- Fondo en dos capas: ciudad lenta y baranda/suelo al paso de Iris; los pies pisan el borde del suelo.
- Choque solo con el núcleo del virus (los pinchos no cuentan).
- Marcador, botones y ayudas más grandes.

## 0.1.0
- Primera versión: Iris corre y salta virus, velocidad progresiva con tope, puntos,
  récord local, pausa (también automática al ocultar o perder el foco), sonido opcional.
