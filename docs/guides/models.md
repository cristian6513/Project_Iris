# Modelos de conversación y visión

[← Índice](../README.md) · [Estado y disponibilidad](../estado-actual.md)

## Modelo de esta conversación

En el chat, abre el botón de modelo situado sobre **Razonamiento**. También
puedes escribir `/model`. El selector permite buscar, actualizar el catálogo y
elegir **Predeterminado** o un modelo de un proveedor con credenciales disponibles.
Que aparezca en el catálogo no garantiza que tu cuenta tenga acceso a él.

La selección pertenece a esta conversación. Si Iris está respondiendo, el cambio
se aplica al siguiente mensaje. El botón distingue selección pendiente,
confirmada, fallida o detenida: elegir un modelo no prueba que ya haya respondido.
Un fallo se muestra con su motivo; puedes volver a Predeterminado o elegir otro.

El transporte de sesiones de F01 usa el modelo mostrado y no cambia
silenciosamente a un modelo de respaldo. **Detener** detiene el turno; no borra
la selección ni confirma una respuesta que no terminó. Tu siguiente mensaje en esa
conversación le dice a la IA qué detuviste, para que no lo repita si no se lo pides
otra vez. Lo que ya había hecho no se deshace.

### Mientras la IA se prepara o falla

Al abrir IRIS OS, Iris aparece antes de que su IA esté lista y lo dice: «Estoy preparando
la IA…». Puedes escribir: tu mensaje espera y se responde solo.

Si tu servicio de IA falla o no hay conexión, el motor lo intenta varias veces antes de
rendirse. Mientras tanto Iris te avisa de que lo está intentando otra vez; puedes esperar
o pulsar **Detener**.

### Conversación en pausa

Si el motor de IA se cierra a mitad de una respuesta (IRIS se cerró a la fuerza,
el PC se apagó o se colgó), no puede saber si esa respuesta terminó. Por
seguridad deja la conversación **en pausa** y no acepta mensajes nuevos en ella.
El chat lo dice así: «Esta conversación quedó en pausa…». No es culpa del modelo
ni de tu clave, y cambiar de modelo no lo arregla.

Pulsa **Recuperar conversación** debajo de ese aviso:

- la respuesta cortada se da por perdida y no se repite;
- los mensajes que mandaste mientras estaba en pausa se descartan, para que no se
  ejecuten todos seguidos;
- después vuelve a escribir tu mensaje.

Si el motor de IA aún no está listo, espera unos segundos y vuelve a pulsar. Como
alternativa, **Perfiles y sesiones → Nueva conversación** abre una conversación
limpia.

Cuando IRIS reinicia el motor de IA (por ejemplo, al guardar un cambio de
proveedor o al actualizar), le pide que termine la respuesta en curso antes de
cerrarse. Solo fuerza el cierre si tarda más de 30 segundos.

## Predeterminado de Hermes y varios proveedores

Cambiar el predeterminado es una acción aparte y pide confirmación. Puede afectar
a otras conversaciones que usan ese valor, a los canales y a las tareas
programadas. No equivale a cambiar solo el modelo de la conversación abierta.

En el wizard, **Guardar proveedor** pliega la sección al quedar configurada.
**Cambiar proveedor** modifica el principal; **Agregar otro proveedor** guarda
una credencial adicional sin reemplazarlo. Sus modelos pueden aparecer en el
selector. Los servidores locales y endpoints personalizados se configuran como
principal, no como otra credencial genérica. Véase [Configuración](configuration.md).

## Modelo de visión

Abre **IRIS OS → Modelos → Visión** para ver la ruta que utilizará una imagen.
La selección es independiente del modelo principal. Las opciones dependen de
los proveedores, credenciales y capacidades que confirme el Hermes conectado;
un endpoint configurado fuera de Iris puede requerir administrarse desde Hermes.

Las señales de presencia/movimiento del asistente de visión se calculan localmente.
En cambio, una foto a petición puede usar un proveedor remoto. Antes de tomarla,
Iris muestra el destino y pide el permiso correspondiente, salvo que hayas
recordado ese destino de forma explícita. Permitir la cámara no autoriza enviar
fotos a cualquier proveedor. Véase [Cámara](camera.md).

## Límites de esta guía

Lo comprobado en cada versión se registra en [Estado actual](../estado-actual.md). Los modelos auxiliares de voz y la transcripción en directo conservan
sus entregas pendientes; no aparecen por cambiar solo el motor de Hermes.
