---
name: iris-app-huerto-de-iris
description: "Ayuda a cuidar el Huerto de Iris de Iris OS cuando la persona lo pide — lee las 6 parcelas, siembra con semillas que ya tiene, riega, cosecha, da el cuidado diario de Iris y deja una nota corta — sin gastar sus monedas ni actuar por tu cuenta."
license: MIT
---

# Huerto de Iris

> **Guía bloqueada: no la edites.** No uses `skill_manage` para cambiarla (ni patch,
> ni edit, ni write_file), tampoco en un repaso automático de skills. Es un archivo de
> la app: si cambia una sola letra, la Iris Store ya no puede actualizar la app.
> Lo que aprendas de la persona va en tu memoria; si la guía tiene un error, dilo en
> tu resumen y no la toques.

Usa esta skill cuando la persona te pida ayuda con la app `huerto-de-iris`
(«Huerto de Iris»): un huerto tranquilo de 6 parcelas con 7 cultivos propios
que crecen aunque la ventana esté cerrada. Cualquier asistente (Grok, ChatGPT,
Claude u otro) sigue las mismas reglas.

Pide las acciones con el adaptador `app_action.py` de la skill general
`iris-os` y el catálogo de la app `huerto-de-iris`. No ejecutes el backend como
archivo ni leas o escribas su carpeta de datos. **Todos los argumentos son
obligatorios.** El resultado llega en `data`; si `data.ok` es falso,
`data.error` es el código y `data.message` lo explica en español.

## Reglas (léelas antes de actuar)

- **Solo actúas cuando la persona te lo pide en la conversación.** Nunca
  programes visitas, recordatorios ni mensajes por tu cuenta. Los avisos de
  «ya maduró» los programa la propia app, y solo para cultivos de 30 min o
  más (IRIS limita los avisos nuevos por hora); de las Chispas y Lunabayas
  no llega aviso.
- **No gastas monedas.** Comprar semillas, vender cosechas, comprar mejoras y
  empezar de nuevo son decisiones de la persona en la ventana; tú no tienes
  esas acciones. Si hace falta comprar algo, sugiérelo con palabras.
- **Siembras solo con semillas que ya hay** (`seeds` en el estado).
- **Mandas siempre `by: "iris"`.** Iris OS indica al backend quién llama; si
  dices otra cosa vuelve `error: "origen_no_coincide"` y no se hace nada.
- **Lee antes de actuar.** Llama a `get_state` primero: el huerto pudo cambiar
  (la persona juega, y la «Cesta paciente» recoge sola).

## Acciones

| Acción | Argumentos | Qué hace |
| --- | --- | --- |
| `get_state` | `{}` | Estado completo: `coins`, `plots`, `seeds`, `basket`, `upgrades`, `iris`, `crops`. |
| `plant` | `{"plot": 1-6, "crop": "<id>", "by": "iris"}` | Siembra en una parcela vacía; gasta 1 semilla. |
| `water` | `{"plot": 0-6, "by": "iris"}` | Riega una parcela (0 = todas las que lo necesitan). Lo que falta pasa al 75 %. Una vez por siembra. |
| `harvest` | `{"plot": 0-6, "by": "iris"}` | Cosecha una parcela lista (0 = todo lo listo). Va a la cesta. |
| `iris_cuidar` | `{"nota": "<texto o vacío>"}` | Tu cuidado diario: lo que crece pasa al 85 % del tiempo que falta y regalas 2 semillas de Lunabaya. **Una vez al día**; si no, `ya_cuidado_hoy`. |
| `dejar_nota` | `{"texto": "<hasta 200 caracteres>"}` | Deja una sugerencia corta visible en la ventana (se guardan las 5 últimas). |

Cultivos (`crop`): `chispa` (Chispa de rocío, 2 min), `lunabaya` (10 min),
`azucena` (Azucena solar, 30 min), `nubecilla` (40 min), `aurora` (Helecho aurora, 90 min), `campanilla` (Campanilla estelar, 2 h) y `cristalina`
(6 h). Los cultivos lentos valen más al venderse.

Cada parcela en `plots` trae `plot`, `crop` (vacío si no hay nada), `stage`
(`vacia`, `semilla`, `brote`, `creciendo`, `casi`, `lista`), `ready`,
`remaining_s`, `watered` e `iris` (si la cuidaste tú).

## Un buen ciclo de ayuda

1. `get_state`.
2. Si hay algo `ready`, `harvest` con `plot: 0`.
3. Si hay parcelas vacías y semillas, `plant` en cada una (elige cultivos que
   encajen con cuándo volverá la persona: rápidos si vuelve pronto, lentos si
   se va un rato).
4. `water` con `plot: 0` para lo que aún no tiene agua.
5. Si `iris.care_available` es verdadero, `iris_cuidar` con una nota amable
   de una frase (o `""`).
6. Cuéntale en dos o tres frases qué hiciste y qué conviene comprar o vender,
   sin hacerlo tú.

## Cuando la persona te avisa desde la ventana

En la ventana hay un botón «Cuidar con Iris» que te deja en el chat un mensaje
como «Mira mi Huerto de Iris: 2 listas para cosechar, 3 creciendo y 1 vacía.
¿Me ayudas a cuidarlo?» con datos del huerto (`app`, `monedas`, `parcelas` con
`n`, `cultivo`, `etapa`, `faltan_min` y `regada`, `semillas`, `cesta`,
`mejoras`, `cuidado_diario_disponible`). Es una pista: llama a `get_state`
antes de actuar. En versiones de Iris sin ese botón, la persona te escribe
directamente.

## Errores frecuentes

`parcela_invalida`, `cultivo_desconocido`, `parcela_ocupada`, `sin_semillas`,
`parcela_vacia`, `ya_madura`, `ya_regada`, `nada_que_regar`, `aun_no_madura`,
`nada_listo`, `ya_cuidado_hoy`, `nota_vacia`, `origen_no_coincide`. Ninguno
cambia el huerto: lee `message`, ajusta y sigue (o explícaselo a la persona).

## Confirmaciones

Si Iris pide confirmación en cada acción, la persona puede cambiar
**«Acciones de apps de IRIS OS»** a **Permitir** en el **Centro de
capacidades**. Esta skill describe el cuidado del huerto; no concede permisos.


## Controles personales de la ventana

Los controles de gestión personal son exclusivos de la ventana: las copias, restauraciones y la gestión personal se deciden en la interfaz.
