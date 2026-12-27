# Huerto de Iris

## Actualización 0.3.0

- Seis metas locales con recompensas que se recogen una sola vez.
- Dos cultivos nuevos: Azucena solar (30 min) y Helecho aurora (90 min).
- Copias de la partida, incluido el registro de recompensas.

En «Copias y datos», guarda o restaura un JSON local (hasta 8 MiB). Restaurar pide
confirmación y reemplaza los datos de esa app; valida el archivo antes de escribir.
Se conserva una copia local anterior y hay recuperación de escrituras interrumpidas.
Las copias pueden contener texto privado y, en PDF, tu firma: guárdalas con cuidado.
Estos controles no usan IA ni voz. Las consultas opcionales a Iris siguen usando tu proveedor.

Actualiza desde el ZIP de Iris Store sin desinstalar ni borrar los datos. Cierra y vuelve
a abrir la ventana de la app después de actualizar. Se mantienen los identificadores.
Comprobado en Edge y con el validador/worker oficial de IRIS en un perfil aislado.
Comprobado el 26 de diciembre de 2026 en el escritorio real de IRIS 0.9.15 (perfil de
prueba, en Edge) y con un modelo de IA real.


## Actualización 0.2.0

- Resumen de parcelas listas, creciendo y libres, con próxima cosecha.
- Botones «Regar todo» y «Cosechar todo», con el estado real del huerto.
- Ventana más clara, mejor adaptación al ancho disponible y conservación de la partida.

**Instalación:** en Iris Store, pulsa «Elegir archivo .zip» y selecciona el paquete de esta
app. Revisa la ficha y pulsa «Instalar» o «Actualizar». Cierra y vuelve a abrir su ventana
después de actualizar. Se conserva el identificador de la app y su formato de datos;
no hace falta desinstalarla ni borrar sus datos.

Necesita IRIS OS con la ampliación del SDK 2 incluida desde QA18. Esta entrega fue
validada con el comprobador oficial y el worker real en un perfil de pruebas aislado.
Los cambios de cada versión están en `CHANGELOG.md`.


Un huerto tranquilo dentro de IRIS OS: seis parcelas, siete cultivos
inventados y unas pocas mejoras que hacen que el huerto se cuide un poco
solo. Las plantas crecen con el reloj, aunque cierres la ventana, y Iris
puede echarte una mano cuando tú se lo pides. Versión **0.3.1**.

> **Versión de Iris:** usa la ampliación del 28 de octubre del SDK 2
> (`audience`, `askIris`, avisos programados y datos en `openApp`). Los
> instaladores QA15–QA17 rechazan campos desconocidos de `app.json`, así que
> probablemente no acepten esta app. Si la ventana corre en un Iris sin
> `askIris` o sin avisos, oculta el botón «Cuidar con Iris» y explica que
> hay que volver a mirar el huerto a mano.

## Cómo se juega

1. Empiezas con 30 monedas y 3 semillas de **Chispa de rocío**.
2. Pulsa una parcela vacía y elige qué sembrar. Cada cultivo tarda su tiempo
   en madurar; **regar** una vez por siembra quita un 25 % de lo que falta.
3. Cuando una planta está **lista**, coséchala: va a la **cesta**.
4. En **Cesta** vendes cosechas por monedas; en **Tienda** compras semillas.
5. En **Mejoras** cambias cosechas por ayudas permanentes.

| Cultivo | Tarda | Semilla | Se vende a |
|---|---|---|---|
| Chispa de rocío | 2 min | 4 | 7 |
| Lunabaya | 10 min | 10 | 18 |
| Nubecilla | 40 min | 22 | 40 |
| Campanilla estelar | 2 h | 45 | 85 |
| Cristalina | 6 h | 90 | 190 |

| Mejora | Qué hace | Cuesta |
|---|---|---|
| Lluvia de bolsillo | Cada siembra nace regada y lo que ya crece recibe agua | 5 Chispa + 2 Lunabaya |
| Cesta paciente | Lo que madura se recoge solo | 6 Lunabaya + 2 Nubecilla |
| Semillero que recuerda | Tras recoger solo, vuelve a sembrar lo mismo si quedan semillas (requiere Cesta paciente) | 3 Nubecilla + 2 Campanilla |

El crecimiento se calcula con marcas de tiempo en el backend; no hay nada
corriendo mientras la ventana está cerrada.

## Iris en el huerto

- **Iris no actúa sola.** El botón **«Cuidar con Iris»** llama a
  `context.askIris({ text, data })` solo desde un clic (o Enter/Espacio) de
  la persona. Nunca desde temporizadores, sondeos ni respuestas del backend.
  El texto es corto (1–300 caracteres, sin «/» al principio) y los datos
  (`parcelas`, `semillas`, `cesta`, `mejoras`, `monedas`,
  `cuidado_diario_disponible`) miden menos de 4096 bytes.
- Iris puede ver el huerto, sembrar, regar y cosechar (con `by: "iris"`),
  dar su **cuidado diario** (una vez por día: a lo que crece le falta un 15 % menos, y
  regala 2 semillas de Lunabaya) y **dejar una nota** corta.
- **Iris no gasta**: comprar, vender, mejoras y empezar de nuevo son solo de
  la ventana.

## Avisos «ya maduró»

IRIS acepta como mucho **30 avisos nuevos por hora y por app** (y 32
pendientes). Por eso el backend solo programa aviso para cultivos de **30
minutos o más** (Nubecilla, Campanilla estelar y Cristalina): las Chispas y
Lunabayas se ven madurar con la ventana abierta y no gastan avisos. Con 6
parcelas y la Lluvia de bolsillo eso son unos 12 avisos nuevos por hora como
mucho.

Hay un aviso por parcela (`parcela_1` … `parcela_6`). Se programa al sembrar
algo largo y se mueve al regar o recibir el cuidado de Iris (misma clave: no
cuenta como nuevo). Se cancela al cosechar, al comprar la Cesta paciente, al
empezar de nuevo y al **volver a sembrar la parcela con algo rápido**. El
backend guarda qué parcelas pidieron aviso (`notice_plots`) para cancelar
solo esas. Como sale del backend, funciona igual si siembra la persona o
Iris. Si el Iris no admite avisos, no se programa nada y la ventana lo dice.

Core no le dice al backend si rechazó un aviso (avisos desactivados o cuota
agotada). La ventana lo comprueba con `context.scheduledNotices()`: si falta
el aviso de una parcela que lo pidió, muestra una nota tranquila («IRIS no
aceptó el aviso de la parcela N… Pásate a mirarla tú cuando quieras») y
«· sin aviso» junto a su tiempo.

«Cuidar con Iris» muestra el motivo que da IRIS cuando no acepta el mensaje
(campo `message`, `detail`, `error` o `reason_text`), y si Iris no está
conectada dice «Iris no está conectada ahora; revisa el chat.».

## Contrato con IRIS OS (interfaz)

- `ui/main.js` exporta `createApp(context)` (con nombre, sin `default`) y
  devuelve `{ mount(root), refresh(), setVisibility({ visible }), navigate(payload), dispose() }`.
- `navigate` acepta `{ plot: 1–6 }`, `{ section: 'parcela' | 'tienda' | 'cesta' | 'mejoras' }`
  o ambos. Lo demás devuelve `false`. Si llega antes de que cargue el
  estado, se aplica al terminar. Ejemplo: `openApp('huerto-de-iris', { plot: 2 })`.
- `ui/widget.js` exporta `createWidget(context)` y devuelve
  `{ setVisibility(visible), configure(), dispose() }`. Mira el estado cada
  30 s solo mientras está visible y solo vuelve a pintar si algo cambió.
  «Ir a cosechar» abre la ventana en la primera parcela lista.
- Con la ventana oculta no hay intervalos. Un solo reloj de 1 s actualiza
  las cuentas atrás mientras se ve. `dispose()` libera todo.

## Operaciones (SDK 2)

| Acción | Efecto | `audience` | Argumentos |
|---|---|---|---|
| `get_state` | read | `all` | _(ninguno; pasa `{}`)_ |
| `plant` | local | `all` | `plot` (1–6), `crop`, `by` (`persona`\|`iris`) |
| `water` | local | `all` | `plot` (0 = todas), `by` |
| `harvest` | local | `all` | `plot` (0 = todo lo listo), `by` |
| `iris_cuidar` | local | `iris` | `nota` (puede ir vacía) |
| `dejar_nota` | local | `iris` | `texto` (≤ 200) |
| `buy_seeds` | local | `ui` | `crop`, `amount` |
| `sell` | local | `ui` | `crop`, `amount` |
| `buy_upgrade` | local | `ui` | `upgrade` |
| `reset` | local | `ui` | _(ninguno)_ |

`plant`, `water` y `harvest` comprueban `context.caller`: la ventana debe
mandar `by: "persona"` e Iris `by: "iris"`; si no coincide, devuelven
`origen_no_coincide`. Sin `caller` (Iris antiguo) se usa `by` tal cual y no
se programan avisos. Las operaciones `iris` vuelven a comprobar el origen en
el backend (`solo_iris`).

Todos los argumentos son obligatorios. Sin red. Respuestas ≤ 32 KiB medidas
como Core, listas ≤ 128, ≤ 64 claves y textos ≤ 8192. El estado se guarda en
`huerto.json` dentro de la carpeta de datos de la app.

## Empaquetado

El ZIP lleva `app.json` en la raíz (sin carpeta superior) y sin cachés:

```bash
cd /workspace/iris/apps/huerto-de-iris
find . -name __pycache__ -prune -exec rm -rf {} +
python3 - <<'PY'
import pathlib, zipfile
root = pathlib.Path('.')
with zipfile.ZipFile('../huerto-de-iris.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for p in sorted(root.rglob('*')):
        if p.is_file() and not any(x in p.parts for x in ('__pycache__', '.git')) and p.suffix not in ('.pyc', '.zip'):
            z.write(p, p.as_posix())
PY
python3 tests/check_package.py ../huerto-de-iris.zip
```

Ver también `CHANGELOG.md`, `TESTING.md`, `NOTICE.md` y `LICENSE` (MIT).
