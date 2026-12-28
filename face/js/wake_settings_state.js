function clean(value = '') {
    return String(value ?? '').trim();
}

// The only phrase bundled with the voice engine. It names the engine, so the UI
// says where it comes from whenever it asks the person to say it.
export const ENGINE_WAKE_PHRASE = 'hey hermes';

export function isEngineWakePhrase(phrase = '') {
    return clean(phrase).toLowerCase() === ENGINE_WAKE_PHRASE;
}

/** «di “frase”», plus a short note when it is the voice engine's own phrase. */
export function wakeSayText(phrase = '') {
    const value = clean(phrase) || ENGINE_WAKE_PHRASE;
    const note = isEngineWakePhrase(value) ? ' (la frase del motor de voz)' : '';
    return `di “${value}”${note}`;
}

export function wakeListeningLabel(phrase = '') {
    const text = wakeSayText(phrase);
    return text.charAt(0).toUpperCase() + text.slice(1);
}

export function mergeWakeSettingsSnapshot(current = {}, incoming = {}) {
    const next = { ...(current || {}), ...(incoming || {}) };
    const incomingCapabilities = incoming?.capabilities;
    if (!incomingCapabilities || !Object.keys(incomingCapabilities).length) {
        next.capabilities = { ...(current?.capabilities || {}) };
    }
    return next;
}

export function wakeReadinessState(settings = {}, runtime = {}) {
    const capabilities = settings?.capabilities || {};
    const inputError = clean(runtime?.input_device?.error);
    const runtimeError = clean(runtime?.error || runtime?.hint);
    const blocked = !runtime?.active && Boolean(
        inputError
        || runtimeError
        || clean(runtime?.state).toLowerCase() === 'blocked'
    );
    const hint = clean(capabilities.hint)
        || (inputError
            ? 'No se encontró un micrófono utilizable. Conecta uno y vuelve a comprobar.'
            : runtimeError);
    return {
        blocked,
        ready: !blocked && capabilities.ready === true,
        hint,
    };
}
