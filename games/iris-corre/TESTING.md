# Pruebas de Iris corre 0.4.4

## Verificación 0.4.4 — 2026-12-26

- Python: 9 pruebas, 0 fallos. JavaScript: 63 pruebas, 0 fallos.
- Instalada y actualizada desde Iris Store en el escritorio real de IRIS 0.9.15 (perfil de prueba),
  conservando los datos de la versión anterior.

## Automáticas (en el box, Linux)
```
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests/test_backend.py   # backend + revisión del paquete
node --test "tests/js/*.test.mjs"                                       # lógica del juego y ventana con DOM falso (~30 s)
python3 tests/check_package.py                                          # revisión propia (no es la oficial)
```
En Windows usa `python` en lugar de `python3`. Las pruebas toleran saltos CRLF.

Con Node 22+ hay que pasar el patrón (`node --test tests/js/` con la carpeta ya no funciona).
`tests/js/bot.mjs` es el jugador automático con búsqueda que usan las pruebas (no es una prueba en sí).

## Pendiente en Windows (no probado aún)
1. `scripts/app_package_tool.py check iris-corre.zip` (validación oficial).
2. Instalar desde la Store y abrir la ventana.
3. Empezar con Espacio, clic y toque; mantener pulsado = salto alto.
4. Perder: aparece «¡Te atrapó un virus!» o «¡Nuevo récord!»; Espacio reintenta tras ~0,5 s.
5. P / Esc pausa; minimizar o cambiar de ventana pausa sola.
6. Cerrar y volver a abrir: el récord se conserva. Sonido con M.
7. **Tamaño:** nada se recorta (barra arriba, juego completo); la ayuda está en la tarjeta de inicio/pausa.  al abrir, el juego llena la ventana (no una franja pequeña). Probar maximizar, restaurar y estrechar.
8. Pulsar «Sonido» con el ratón y luego Espacio: debe empezar/saltar, no cambiar el sonido otra vez.
9. Tab hasta «Sonido» y Enter: cambia el sonido. Hacer clic fuera del juego (otra parte de IRIS) durante la partida: se pausa.
10. Chips: el contador sube, a los 5 aparece «Escudo listo» y la burbuja; un choque la gasta y Iris parpadea.
11. Ventana estrecha y maximizada: el juego se escala sin deformarse.

## 0.3.0: qué mirar en IRIS
12. ↓ / S agacha mientras se mantiene y se levanta al soltar; en el aire baja rápido. Que no haga scroll en IRIS.
13. Táctil (si hay pantalla táctil): tocar la franja de abajo agacha; tocar arriba salta; deslizar hacia abajo agacha.
14. Enemigos: saltarín (nivel 2), volador (nivel 3, pasar agachada), dron (nivel 4, rayo rojo que marca dónde baja).
15. Zonas a los 1500, 3000 y 4500 puntos con fundido; los pies sobre el suelo en cada fondo, sin líneas entre copias.
16. Poderes: icono que flota y brilla; al cogerlo, aviso y anillo arriba a la izquierda; alas a la espalda; doble salto.
17. Jefe a los 2200: anticipa el pulso y el láser. Atrapa los núcleos alto, bajo y alto; cada uno quita una sección de la barra. Comprueba que un núcleo perdido se puede reintentar, que el tercer impacto da +300 una sola vez y que los avisos son legibles con movimiento reducido.
18. Reto: aparece en la tarjeta de inicio y en el marcador («Reto n/m»); al cumplirlo, aviso y +150.
19. El virus de siempre mira a la izquierda (hacia Iris).

## Si en IRIS la zona de juego sale vacía
Abre las herramientas de desarrollo de IRIS (si las tiene) y copia: los mensajes de consola que
empiecen por `[iris-corre]` o errores rojos, y el texto amarillo bajo el juego («Error interno en …»).
