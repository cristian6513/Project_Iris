// The AI engine cannot answer (js/engine_status.js): the header's sentence, the sidebar's few words
// and the tone they share, so both places always say the same.
const ENGINE_DOWN = {
    ai: ['Tu IA no está lista', 'Falta tu IA', 'waiting'],
    restarting: ['Reiniciando el motor de IA…', 'Reiniciando IA', 'checking'],
    starting: ['Arrancando el motor de IA…', 'Arrancando IA', 'checking'],
    failed: ['El motor de IA no funciona', 'IA detenida', 'error'],
    setup: ['El motor de IA necesita atención', 'Revisa tu IA', 'error'],
    unresponsive: ['El motor de IA no responde', 'IA sin respuesta', 'error'],
};

/** Whether the AI engine is in a state that keeps IRIS from answering. */
export const engineIsDown = (engine = '') => Object.hasOwn(ENGINE_DOWN, engine);

/** The words under the portrait: never «En línea» while the header says that the AI is not ready. */
export function sidebarStatus({ runtimeChecked = false, runtimeReady = false, engine = '' } = {}) {
    if (runtimeChecked && !runtimeReady) return { text: 'Sin conexión', tone: 'offline' };
    if (engineIsDown(engine)) return { text: ENGINE_DOWN[engine][1], tone: ENGINE_DOWN[engine][2] };
    return runtimeChecked ? { text: 'En línea', tone: 'ready' } : { text: 'Comprobando', tone: 'checking' };
}

/** Short desktop copy from confirmed runtime state; no tool arguments or private details. */
export function desktopStatus({ state = 'idle', runtimeChecked = false, runtimeReady = false, wake = {}, manualVoice = {}, engine = '' } = {}) {
    if (runtimeChecked && !runtimeReady) return { text: 'Sin conexión local', tone: 'offline' };
    // The AI engine ended by itself (core/engine_supervisor.py); its notice on the home says what to do.
    if (engineIsDown(engine)) return { text: ENGINE_DOWN[engine][0], tone: ENGINE_DOWN[engine][2] };
    if (state === 'error') return { text: 'Necesito atención', tone: 'error' };
    if (manualVoice?.state === 'recording' || wake?.state === 'recording') return { text: 'Escuchando…', tone: 'busy' };
    if (manualVoice?.state === 'transcribing' || wake?.state === 'transcribing') return { text: 'Transcribiendo…', tone: 'busy' };
    const active = {
        thinking: 'Pensando…', speaking: 'Respondiendo…', tool: 'Usando una herramienta…',
        skill: 'Usando una habilidad…', subagent: 'Coordinando tareas…', job: 'Ejecutando una tarea programada…',
        waiting: 'Esperando tu respuesta', done: 'Trabajo terminado',
    };
    if (active[state]) return { text: active[state], tone: state === 'waiting' ? 'waiting' : state === 'done' ? 'ready' : 'busy' };
    if (!runtimeChecked) return { text: 'Comprobando conexión…', tone: 'checking' };
    // An armed wake detector is not a recording of the person's request.
    return { text: 'En espera', tone: 'ready' };
}
