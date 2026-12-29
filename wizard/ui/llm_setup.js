/* The AI provider step and the Gateway gate (pure logic, testable without a browser).
 *
 * The main provider is the one Hermes runs by default. Once it is saved and passes the
 * Gateway's pre-flight, its section folds into a summary with «Cambiar proveedor» and
 * «Agregar otro proveedor». Another provider is only its credential in Hermes: Iris
 * offers its models per conversation, and the main provider does not change. The
 * Gateway starts once the main provider is ready; messaging is optional.
 */
(function () {
    const AUTH_LABELS = Object.freeze({
        api: 'Con clave', 'api+oauth': 'Con clave', 'api-optional': 'Clave opcional', oauth: 'Con tu cuenta',
        none: 'Local, sin clave', aws: 'Credenciales de AWS', external: 'CLI externa', entra: 'Microsoft Entra',
    });

    const EMPTY = Object.freeze({ known: false, primary: null, additional: Object.freeze([]), addable: Object.freeze([]) });

    const text = (value, limit = 160) => (typeof value === 'string' ? value.trim().slice(0, limit) : '');

    // /api/llm-setup → a frozen state; anything malformed reads as "unknown".
    function normalize(payload) {
        if (!payload || typeof payload !== 'object') return EMPTY;
        const raw = payload.primary;
        const primary = raw && typeof raw === 'object' && text(raw.provider)
            ? Object.freeze({
                provider: text(raw.provider, 80),
                name: text(raw.name, 120) || text(raw.provider, 80),
                model: text(raw.model, 200),
                auth: text(raw.auth, 20) || 'api',
                ready: raw.ready === true ? true : raw.ready === false ? false : null,
                code: text(raw.code, 60),
                message: text(raw.message, 400),
            })
            : null;
        const additional = (Array.isArray(payload.additional) ? payload.additional : [])
            .filter(row => row && typeof row === 'object' && text(row.provider))
            .map(row => Object.freeze({
                provider: text(row.provider, 80),
                name: text(row.name, 120) || text(row.provider, 80),
                auth: row.auth === 'oauth' ? 'oauth' : 'api',
            }));
        const addable = (Array.isArray(payload.addable) ? payload.addable : [])
            .filter(id => typeof id === 'string' && id);
        return Object.freeze({ known: true, primary, additional: Object.freeze(additional), addable: Object.freeze(addable) });
    }

    // What the section shows. `requested` is the user's last choice: '' (follow the state),
    // 'change' (edit the main provider) or 'add' (one more provider).
    function view(state, requested = '') {
        if (requested === 'add' && state.primary) return 'add';
        if (requested === 'change') return 'change';
        return state.primary && state.primary.ready === true ? 'summary' : 'change';
    }

    // Only the form in 'change' view may become the main provider (the final save
    // included): the summary keeps the saved one and 'add' never replaces it.
    function formOwnsProvider(state, requested = '') {
        return !state.known || view(state, requested) === 'change';
    }

    // «Siguiente» with the provider section unsaved: what is pending, or '' to go on. `form` is what the
    // person has on screen ({provider, touched}); touched: they changed it since «Cambiar proveedor».
    function pending(state, requested = '', form = {}) {
        if (!state.known) return '';  // cannot tell: the summary says it, as before
        const shown = view(state, requested);
        if (shown === 'summary') return '';
        if (shown === 'add') return form.provider ? 'add' : '';
        if (state.primary && state.primary.ready === true) return form.touched ? 'change' : '';
        if (!form.provider) return 'none';
        return state.primary && !form.touched ? 'not-ready' : 'unsaved';
    }

    // The next thing to do in the provider form, so nobody leaves without a model or without saving.
    // `form` is what is on screen: {provider, signIn, waiting, connected, hasKey, needsList, list, model}; `list` is
    // 'idle', 'loading', 'ready' or 'error'. Null: the form is folded, or it only adds another provider.
    function guide(state, requested = '', form = {}, engine = 'ok') {
        if (view(state, requested) !== 'change') return null;
        const listed = !form.needsList || form.list === 'ready';
        const step = !form.provider ? 0 : form.model ? 2 : listed || form.connected ? 1 : 0;
        const text = !form.provider ? 'Elige con qué IA va a pensar IRIS. Si no quieres pagar, prueba una con modelos gratuitos.'
            : form.list === 'loading' ? 'Buscando tus modelos…'
                : step === 2 ? 'Modelo elegido. Ahora pulsa «Guardar proveedor».'
                    : step === 1 && !listed ? 'Cuenta conectada, pero no se cargaron los modelos. Pulsa «Cargar modelos».'
                        : step === 1 ? `${form.connected ? 'Cuenta conectada. ' : form.needsList ? 'Lista cargada. ' : ''}Ahora elige un modelo.`
                            : form.signIn ? form.waiting ? 'Entra en la página del proveedor. IRIS se da cuenta sola cuando terminas.'
                                : 'Pulsa «Conectar cuenta» y entra en la página del proveedor.'
                                : form.hasKey ? 'Ahora pulsa «Cargar modelos».' : 'Pega tu clave y pulsa «Cargar modelos».';
        const labels = [
            !form.provider || !form.needsList ? 'Elige tu IA' : form.signIn ? 'Conecta tu cuenta' : 'Pega tu clave',
            'Elige un modelo', 'Guarda', engine === 'running' ? 'Reinicia IRIS' : 'Inicia IRIS',
        ];
        return {
            step, text,
            steps: labels.map((label, index) => ({ label, state: index < step ? 'done' : index === step ? 'now' : 'next' })),
        };
    }

    // The Gateway refuses to start without a ready main provider: say so before trying.
    function gatewayGate(state, engine = 'ok') {
        if (engine === 'missing') return { allowed: false, reason: 'Primero prepara el motor de IA (arriba).' };
        if (engine === 'damaged') return { allowed: false, reason: 'El motor necesita reparación antes de iniciarse.' };
        if (!state.known) return { allowed: true, reason: '' };  // cannot tell: the Gateway decides, as before
        if (!state.primary) return { allowed: false, reason: 'Primero elige y guarda tu proveedor de IA.' };
        if (state.primary.ready === false) {
            return { allowed: false, reason: state.primary.message || 'Tu proveedor de IA todavía no está listo: complétalo arriba.' };
        }
        return { allowed: true, reason: '' };
    }

    function authLabel(auth) {
        return AUTH_LABELS[auth] || AUTH_LABELS.api;
    }

    // The provider cards the editor lists: every one to change the main provider,
    // only the addable ones (never the main provider) to add another.
    function listedProviders(ids, state, requested = '') {
        if (view(state, requested) !== 'add') return ids.slice();
        const addable = new Set(state.addable);
        return ids.filter(id => addable.has(id));
    }

    globalThis.IrisLlmSetup = Object.freeze({
        EMPTY, normalize, view, formOwnsProvider, pending, guide, gatewayGate, authLabel, listedProviders,
    });
})();
