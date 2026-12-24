/**
 * Pure state adapters for the IRIS OS Command Center.
 *
 * Keeping these decisions outside panel.js makes the UI honest and testable:
 * an open TCP port is not treated as a healthy Hermes Gateway, and the global
 * badge never says "Live" before the IRIS WebSocket is actually connected.
 */

/** Core's supervisor (core/engine_supervisor.py): the engine is on its way, nothing has to be started. */
export const engineOnItsWay = (state) => state === 'starting' || state === 'restarting';

export function gatewayViewFromProbe(report = {}, { engineState = '' } = {}) {
    if (report?.managed === false) {
        const healthy = report?.healthy === true;
        return {
            state: healthy ? 'online' : 'attention',
            panelState: healthy ? 'running' : 'degraded',
            label: healthy ? 'El servicio de IA remoto está listo' : 'El servicio de IA remoto no responde',
            detail: report.detail || (healthy
                ? 'La conexión remota respondió correctamente.'
                : 'Revisa la URL, el token y la disponibilidad del servidor remoto.'),
            action: 'probe',
            actionLabel: 'Actualizar estado',
        };
    }

    if (report?.healthy === true) {
        return {
            state: 'online',
            panelState: 'running',
            label: 'IRIS puede responder',
            detail: report.detail || 'El servicio de IA respondió correctamente.',
            action: 'restart',
            actionLabel: 'Reiniciar IRIS',
        };
    }

    if (engineOnItsWay(engineState)) {
        return {
            state: 'starting',
            panelState: 'busy',
            label: 'Preparando la IA…',
            detail: 'Ya puedes escribir: IRIS te contesta en cuanto esté lista.',
            action: 'probe',
            actionLabel: 'Actualizar estado',
        };
    }

    // The supervisor sees its process alive and has seen it answer: a late answer is an engine at work
    // (its first reply keeps it busy for seconds). It says so itself if it goes on (`unresponsive`).
    if (engineState === 'ready') {
        return {
            state: 'busy',
            panelState: 'busy',
            label: 'La IA está ocupada',
            detail: 'Está trabajando y tarda un poco en contestar. No tienes que hacer nada.',
            action: 'probe',
            actionLabel: 'Actualizar estado',
        };
    }

    if (report?.running === true) {
        return {
            state: 'attention',
            panelState: 'degraded',
            label: 'La conexión de IA necesita revisión',
            detail: report.detail || report.health_error || 'El puerto está abierto, pero el motor de IA no respondió a la comprobación.',
            action: 'probe',
            actionLabel: 'Volver a comprobar',
        };
    }

    return {
        state: 'offline',
        panelState: 'stopped',
        label: 'El servicio de IA está detenido',
        detail: report.detail || '',
        action: 'start',
        actionLabel: 'Iniciar IRIS',
    };
}

export function commandCenterSummary({ runtimeConnected = false, gatewayState = 'checking' } = {}) {
    if (!runtimeConnected) {
        return { state: 'offline', label: 'Reconectando' };
    }
    if (gatewayState === 'attention' || gatewayState === 'error') {
        return { state: 'attention', label: 'La conexión de IA requiere atención' };
    }
    if (gatewayState === 'online') {
        return { state: 'online', label: 'Todo listo' };
    }
    if (gatewayState === 'starting') {
        return { state: 'ready', label: 'Preparando la IA…' };
    }
    if (gatewayState === 'busy') {
        return { state: 'online', label: 'La IA está ocupada' };
    }
    if (gatewayState === 'offline') {
        return { state: 'ready', label: 'IRIS OS abierto · IA sin conexión' };
    }
    return { state: 'ready', label: 'IRIS lista' };
}

/** What each section says of itself, in one or two words, and in which tone. */
const MODULE_VIEWS = {
    camera: { optional: ['Apagada', 'idle'], checking: ['Abriendo', 'busy'], online: ['Activa', 'ok'], attention: ['Revisar', 'wait'] },
    chat: { checking: ['Conectando', 'busy'], online: ['Conectado', 'ok'], offline: ['Sin conexión', 'error'] },
    status: { checking: ['Conectando', 'busy'], ready: ['Lista', 'ok'], offline: ['Sin conexión', 'error'] },
    // A closed window or one not installed is a choice, not a problem.
    companion: { checking: ['Comprobando', 'busy'], online: ['Abierta', 'ok'], ready: ['Cerrada', 'idle'], optional: ['Sin instalar', 'idle'], attention: ['Revisar', 'wait'] },
    gateway: { checking: ['Comprobando', 'busy'], starting: ['Preparando', 'busy'], busy: ['Ocupada', 'busy'], online: ['Lista', 'ok'], attention: ['Revisar', 'wait'], offline: ['Detenida', 'wait'], error: ['Revisar', 'error'] },
    devices: { checking: ['Comprobando', 'busy'], online: ['Disponible', 'ok'], optional: ['Apagado', 'idle'], attention: ['Reiniciar', 'wait'], error: ['Revisar', 'error'] },
};

export function moduleStateView(key, state) {
    const [word, tone] = MODULE_VIEWS[key]?.[state] || ['', 'idle'];
    return { word, tone };
}
