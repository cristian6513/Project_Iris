// Generated from apps/conexiones/ui/nous.js by scripts/build_app_catalog.mjs: edit the original.
/**
 * Conexiones · «Cuenta de Nous (conectores en la nube)»: the Nous account, where the person links
 * Gmail, Google Calendar and many other apps (Notion, Slack, Drive…). Correo and Calendario show
 * Gmail and Calendar beside «Google (en este PC)», the advanced way; the AI engine may use
 * every linked app (owner's decision of 2026-12-17: no per-app switch, the person is told instead).
 *
 * The person links apps in their Nous account; Nous keeps the tokens and IRIS reads through the AI
 * engine's connectors (core/nous_connectors.py). This section never holds a credential. Everything
 * is off while Permisos blocks «Conectores en la nube»: the section then only explains how to
 * allow it. Signing in and linking say plainly what the AI engine may then do; the click on
 * «Iniciar sesión en Nous» is the acceptance. Opening the window reads IRIS' state once and
 * reaches nothing: checking Nous, signing in, linking and reading only happen on a click. Pages of
 * Nous open in the system browser from real https links. Polling runs only while the window is
 * visible.
 */

const API = '/api/connections/nous';
const POLL_SIGN_IN_MS = 2000;
const POLL_LINK_MS = 8000;
const POLL_READING_MS = 3000;

export const NOUS_SERVICES = Object.freeze([
    { id: 'calendar.read', name: 'Google Calendar', connector: 'googlecalendar', unit: ['evento', 'eventos'] },
    { id: 'gmail.read', name: 'Gmail', connector: 'gmail', unit: ['correo', 'correos'] },
]);

/** What signing in and linking apps accept, said before the click (the click is the acceptance). */
export const NOUS_CONSENT = Object.freeze([
    'Si inicias sesión y vinculas apps en Nous, aceptas que el motor de IA las use por ti: puede leer, y también enviar, cambiar o borrar, sin preguntarte cada vez.',
    'Lo que lea en esas apps (un correo, una página) podría intentar engañarlo.',
    'Puedes desvincular una app en el portal de Nous cuando quieras, o pulsar «Dejar de usar en IRIS» para que el motor de IA deje de usarlas todas.',
]);
export const NOUS_LINK_REMINDER = 'Recuerda: el motor de IA puede usar cada app que vincules, para leer y también para enviar, cambiar o borrar, sin preguntarte cada vez.';

/** «Dejar de usar en IRIS» also sets Permisos «Conectores en la nube» to Bloquear (Core does it). */
const STOP_MESSAGE = 'El motor de IA dejará de usar todas las apps de tu cuenta de Nous: Permisos pasará a «Bloquear» en «Conectores en la nube». Correo y Calendario dejarán de leerlas, e IRIS olvidará lo que leyó. Las apps siguen vinculadas en Nous; puedes desvincularlas en el portal de Nous.';

/** What «Dejar de usar en IRIS» did, from Core's answer: never says blocked when it was not, and
 *  repeats Permisos' own message about the AI engine (applied, another PC's engine, not confirmed). */
function stoppedText(stopped) {
    if (stopped?.blocked !== true) {
        return 'Correo y Calendario ya no leen tus cuentas de Nous, pero no se pudo bloquear «Conectores en la nube». Elige «Bloquear» en Permisos para que el motor de IA deje de usar tus apps de Nous.';
    }
    const engine = typeof stopped.engine === 'string' && stopped.engine ? ` ${stopped.engine.slice(0, 300)}` : '';
    return `Listo: Permisos bloquea «Conectores en la nube» y Correo y Calendario ya no leen tus cuentas de Nous.${engine}`;
}

const APP_STATES = Object.freeze({
    linked: 'Vinculada',
    off: 'Vinculada, pero tu cuenta de Nous no la deja usar',
    pending: 'No vinculada: falta terminar en Nous',
    lapsed: 'No vinculada: la vinculación venció',
});

const https = (value) => (typeof value === 'string' && value.startsWith('https://') && value.length <= 2000 ? value : '');

function failure(status) {
    if (status === 403) return 'Las conexiones solo se administran en este equipo.';
    if (status === 503) return 'Los conectores en la nube no están disponibles en esta instalación.';
    return 'IRIS no respondió como se esperaba. Inténtalo de nuevo.';
}

/**
 * `ui` lends Conexiones' own builders (el, button, checkbox, relativeTime) so both sections look
 * and behave alike; `redraw` asks Conexiones to draw the window again.
 */
export function createNousSection(context, { fetchImpl, now, ui, redraw }) {
    const { el, button, checkbox, relativeTime } = ui;
    const state = { status: 'loading', error: '', notice: '', snap: null, signIn: null, busy: new Set() };
    let visible = false;
    let disposed = false;
    let timer = null;
    let generation = 0;
    const inFlight = new Set();

    async function call(path, { method = 'GET', body } = {}) {
        const controller = new AbortController();
        inFlight.add(controller);
        try {
            const response = await fetchImpl(`${API}${path}`, {
                method, cache: 'no-store', signal: controller.signal,
                headers: body ? { 'Content-Type': 'application/json' } : undefined,
                body: body ? JSON.stringify(body) : undefined,
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                const error = new Error(payload?.error?.message || failure(response.status));
                error.code = payload?.error?.code || '';
                error.status = response.status;
                throw error;
            }
            return payload;
        } finally {
            inFlight.delete(controller);
        }
    }

    const allowed = () => state.snap?.permission?.allowed === true;
    const signingIn = () => state.signIn?.status === 'starting' || state.signIn?.status === 'pending';
    const linking = () => Boolean(allowed() && state.snap?.pending);
    const reading = () => Boolean(state.snap?.reading
        || Object.values(state.snap?.services || {}).some((item) => item?.sync?.state === 'running'));
    const shown = () => JSON.stringify([state.status, state.error, state.notice, state.snap, state.signIn]);

    function schedule() {
        clearTimeout(timer);
        timer = null;
        if (disposed || !visible) return;
        if (signingIn()) timer = setTimeout(() => { void pollSignIn(); }, POLL_SIGN_IN_MS);
        else if (linking()) timer = setTimeout(() => { void check({ quiet: true }); }, POLL_LINK_MS);
        else if (reading()) timer = setTimeout(() => { void load(); }, POLL_READING_MS);
    }

    function accept(snapshot) {
        state.snap = snapshot && typeof snapshot === 'object' ? snapshot : null;
        state.status = 'ready';
        state.error = '';
        if (!allowed()) state.signIn = null;
    }

    async function load() {
        const mine = ++generation;
        const before = shown();
        try {
            const snapshot = await call('');
            if (mine !== generation || disposed) return;
            accept(snapshot);
        } catch (error) {
            if (mine !== generation || disposed || error?.name === 'AbortError') return;
            state.status = 'error';
            state.error = error?.message || failure(0);
        }
        if (shown() !== before) redraw();
        schedule();
    }

    async function act(key, work) {
        if (state.busy.has(key) || disposed) return;  // a double click is one request
        state.busy.add(key);
        state.notice = '';
        redraw();
        try {
            await work();
        } catch (error) {
            if (disposed || error?.name === 'AbortError') return;
            state.notice = error?.message || failure(0);
            if (error?.code === 'permission_blocked') await load();
        } finally {
            state.busy.delete(key);
            if (!disposed) {
                redraw();
                schedule();
            }
        }
    }

    const post = async (path, body, method = 'POST') => {
        const snapshot = await call(path, { method, body: body || {} });
        if (!disposed) accept(snapshot);
        return snapshot;
    };

    async function check({ quiet = false } = {}) {
        if (quiet) {  // the link poll: no busy state, no notice, never two at once
            if (state.busy.has('check') || disposed) return;
            state.busy.add('check');
            const before = shown();
            try { await post('/check'); } catch (error) {
                if (!disposed && error?.name !== 'AbortError') state.notice = error?.message || failure(0);
            } finally { state.busy.delete('check'); }
            if (!disposed) {
                if (shown() !== before) redraw();
                schedule();
            }
            return;
        }
        return act('check', () => post('/check'));
    }

    const startSignIn = () => act('sign-in', async () => {
        state.signIn = await call('/sign-in', { method: 'POST', body: {} });
        if (state.signIn?.status === 'approved') await signedIn();
    });

    async function signedIn() {
        state.signIn = null;
        state.notice = 'Sesión de Nous iniciada. Comprobando tus conectores…';
        redraw();
        await post('/check');
        state.notice = 'Sesión de Nous iniciada.';
    }

    async function pollSignIn() {
        const session = state.signIn;
        if (!session?.id || disposed) return;
        try {
            const current = await call(`/sign-in/${encodeURIComponent(session.id)}`);
            if (disposed || state.signIn?.id !== session.id) return;
            if (current.status === 'approved') await signedIn();
            else if (current.status === 'error' || current.status === 'cancelled') {
                state.signIn = null;
                state.notice = current.error?.message || 'El inicio de sesión no se completó.';
                await load();
            } else state.signIn = current;
        } catch (error) {
            if (disposed || error?.name === 'AbortError') return;
            state.signIn = null;
            state.notice = error?.message || failure(0);
        }
        if (!disposed) {
            redraw();
            schedule();
        }
    }

    const cancelSignIn = () => act('sign-in-cancel', async () => {
        const session = state.signIn;
        state.signIn = null;
        if (session?.id) await call(`/sign-in/${encodeURIComponent(session.id)}/cancel`, { method: 'POST', body: {} }).catch(() => null);
        state.notice = 'Inicio de sesión cancelado.';
    });

    const link = (service) => act(`link:${service.id}`, () => post('/connect', { service: service.id }));
    const cancelLink = () => act('link-cancel', () => post('/connect/cancel'));
    const sync = (service) => act(`sync:${service.id}`, () => post('/sync', { services: [service.id] }));

    const setAuto = (service, on) => act(`auto:${service.id}`, () => {
        const services = NOUS_SERVICES.map((item) => item.id)
            .filter((id) => (id === service.id ? on : state.snap?.services?.[id]?.auto === true));
        return post('/services', { services }, 'PATCH');
    });

    const stop = () => act('stop', async () => {
        const confirmed = await context.confirm?.({
            title: 'Dejar de usar Nous en IRIS',
            message: STOP_MESSAGE, tone: 'danger', confirmLabel: 'Dejar de usar', cancelLabel: 'Volver' });
        if (confirmed !== true) return;  // without IRIS' dialog, nothing changes
        const answer = await post('/stop', { confirm: true });
        state.notice = stoppedText(answer?.stopped);
    });

    // ── Drawing ─────────────────────────────────────────────────────────

    const externalLink = (part, text, key, href) => {
        const node = el('a', part, text, key);
        node.href = href;
        node.target = '_blank';
        node.rel = 'noopener noreferrer';
        return node;
    };

    function readingText(service, sync) {
        if (!sync || sync.state === 'never') return 'IRIS aún no la ha leído.';
        if (sync.state === 'running') return 'Leyendo…';
        if (sync.state === 'error') return sync.error?.message || 'No se pudo leer.';
        if (!sync.last_success_at) return 'IRIS aún no la ha leído.';
        const count = Number(sync.records) || 0;
        const partial = sync.complete === false ? ' (lectura limitada)' : '';
        return `Última lectura ${relativeTime(sync.last_success_at, now())} · ${count} ${count === 1 ? service.unit[0] : service.unit[1]}${partial}`;
    }

    function blocked() {
        const panel = el('div', 'nous-blocked');
        panel.append(el('p', 'nous-blocked-text', 'Permisos bloquea «Conectores en la nube», y así viene de serie. Para usar esta opción, abre Permisos → Red y servicios y elige «Permitir».'));
        if (typeof context.openApp === 'function') {
            panel.append(button('nous-permissions', 'Abrir Permisos', 'nous-permissions', () => context.openApp('permissions')));
        }
        return panel;
    }

    /** The plain notice above «Iniciar sesión en Nous»: what signing in and linking apps accept. */
    function consent() {
        const box = el('div', 'nous-consent');
        box.append(el('strong', 'nous-consent-title', 'Antes de iniciar sesión'));
        const list = el('ul', 'nous-consent-list');
        list.append(...NOUS_CONSENT.map((line, index) => el('li', 'nous-consent-item', line, `nous-consent:${index}`)));
        box.append(list);
        return box;
    }

    function signInPanel() {
        const panel = el('div', 'nous-login');
        panel.setAttribute('aria-live', 'polite');
        panel.append(consent());
        const session = state.signIn;
        const url = https(session?.url);
        if (signingIn()) {
            panel.append(el('p', 'nous-sign-in-text', url
                ? 'Abre Nous en tu navegador y escribe este código. Esta ventana se actualiza sola.'
                : 'Preparando el inicio de sesión…'));
            if (session?.user_code) panel.append(el('p', 'nous-code', session.user_code));
            if (url) panel.append(externalLink('nous-sign-in-link', 'Abrir Nous', 'nous-sign-in-link', url));
            panel.append(button('nous-sign-in-cancel', 'Cancelar', 'nous-sign-in-cancel', cancelSignIn,
                { disabled: state.busy.has('sign-in-cancel') }));
        } else {
            panel.append(el('p', 'nous-sign-in-text', 'Inicia sesión con tu cuenta de Nous. Se abre la página de Nous en tu navegador. El proveedor de IA del chat no cambia.'));
            panel.append(button('nous-sign-in', state.busy.has('sign-in') ? 'Iniciando…' : 'Iniciar sesión en Nous', 'nous-sign-in',
                startSignIn, { disabled: state.busy.has('sign-in') }));
        }
        return panel;
    }

    function linkPanel() {
        const pending = state.snap.pending;
        const service = NOUS_SERVICES.find((item) => item.id === pending.service);
        const panel = el('div', 'nous-link');
        panel.setAttribute('aria-live', 'polite');
        panel.append(el('h4', 'nous-link-title', `Esperando la vinculación de ${service?.name || 'la app'}`),
            el('p', 'nous-link-text', 'Abre Nous en tu navegador, elige tu cuenta de Google y acepta. Esta ventana lo comprueba sola.'),
            el('p', 'nous-link-reminder', NOUS_LINK_REMINDER));
        const url = https(pending.url);
        if (url) panel.append(externalLink('nous-link-open', 'Abrir Nous', 'nous-link-open', url));
        const row = el('div', 'panel-actions');
        row.append(button('nous-link-check', state.busy.has('check') ? 'Comprobando…' : 'Ya lo hice: comprobar', 'nous-link-check',
            () => check(), { disabled: state.busy.has('check') }),
        button('nous-link-cancel', 'Cancelar', 'nous-link-cancel', cancelLink, { disabled: state.busy.has('link-cancel') }));
        panel.append(row);
        return panel;
    }

    function serviceRow(service) {
        const info = state.snap.services?.[service.id] || {};
        const row = el('li', 'nous-service');
        row.dataset.service = service.id;
        const head = el('div', 'service-head');
        const linked = info.connected === true;
        head.append(el('strong', 'service-name', service.name),
            el('span', 'nous-linked', linked ? 'Vinculada en Nous' : info.connected === false ? 'Sin vincular' : 'Sin comprobar'));
        row.append(head);
        for (const account of info.accounts || []) {
            const item = el('p', 'nous-account', account.email || account.label || 'Cuenta de Google');
            row.append(item);
            if (account.duplicate) row.append(el('p', 'nous-duplicate', 'Esta cuenta también está conectada en este PC. Calendario y Correo usan la de este PC.'));
        }
        if (info.connected === false && !state.snap.pending) {
            row.append(button('nous-connect', state.busy.has(`link:${service.id}`) ? 'Pidiendo el enlace…' : `Vincular ${service.name}`,
                `nous-connect:${service.id}`, () => link(service), { disabled: state.busy.has(`link:${service.id}`) }));
        }
        if (linked) {
            row.append(checkbox('periodic', 'Actualizar automáticamente', `nous-auto:${service.id}`, info.auto === true,
                (on) => setAuto(service, on), { disabled: state.busy.has(`auto:${service.id}`), hint: 'Cada 15 minutos mientras IRIS está abierto.' }));
            row.append(el('p', 'reading', readingText(service, info.sync)));
            const running = info.sync?.state === 'running' || state.snap.reading;
            row.append(button('nous-sync', running ? 'Leyendo…' : 'Actualizar datos', `nous-sync:${service.id}`, () => sync(service),
                { disabled: running || state.busy.has(`sync:${service.id}`) }));
        } else if (info.sync?.state === 'error' && info.sync.error?.message) {
            row.append(el('p', 'reading', info.sync.error.message));
        }
        return row;
    }

    /**
     * «Otras apps vinculadas»: every app linked in the Nous account but Gmail and Google Calendar,
     * which have their own rows above. Names and states only; a list that could not be read is
     * said in one line and never hides the rest of the section.
     */
    function linkedApps() {
        const listed = state.snap.linked_apps;
        // Without a list from a ready check, the list is unavailable; before any check, «Pulsa
        // «Comprobar»» above already says what to do.
        const status = typeof listed?.state === 'string' ? listed.state : state.snap.state === 'ready' ? 'unavailable' : 'unchecked';
        const box = el('div', 'nous-apps');
        box.append(el('h4', 'nous-apps-title', 'Otras apps vinculadas en tu cuenta de Nous'));
        const own = new Set(NOUS_SERVICES.map((service) => service.connector));
        const apps = (Array.isArray(listed?.apps) ? listed.apps : [])
            .filter((app) => app && typeof app.connector === 'string' && !own.has(app.connector)
                && Object.hasOwn(APP_STATES, app.state));
        if (status === 'ready' && apps.length) {
            const list = el('ul', 'nous-apps-list');
            for (const app of apps) {
                const row = el('li', 'nous-app', '', `nous-app:${app.connector}`);
                row.dataset.connector = app.connector;
                row.dataset.state = app.state;
                row.append(el('strong', 'nous-app-name', typeof app.name === 'string' && app.name ? app.name : app.connector),
                    el('span', 'nous-app-state', APP_STATES[app.state]));
                list.append(row);
            }
            box.append(list);
        } else if (status === 'ready') {
            box.append(el('p', 'nous-apps-empty', 'Todavía no hay otras apps vinculadas. En el portal de Nous puedes vincular Notion, Google Drive, Slack, Canva y muchas más.'));
        } else if (status !== 'unchecked') {
            box.append(el('p', 'nous-apps-note', 'No se pudo leer la lista de apps vinculadas. Gmail y Google Calendar se muestran arriba; pulsa «Comprobar» para intentarlo de nuevo.'));
        }
        box.append(el('p', 'nous-link-reminder', NOUS_LINK_REMINDER));
        const portal = https(state.snap.portal_url);
        if (portal) box.append(externalLink('nous-link-other', 'Vincular otra app en Nous', 'nous-link-other', portal));
        return box;
    }

    function view() {
        const section = el('section', 'nous');
        section.append(el('h3', 'source-title', 'Cuenta de Nous (conectores en la nube) · lo más fácil'),
            el('p', 'source-text', 'Inicias sesión en el navegador y eliges tu cuenta de Google, sin archivos ni proyectos. Con tu cuenta de Nous puedes vincular Gmail, Google Calendar y muchas otras apps (Notion, Slack, Google Drive, Canva…). Correo y Calendario muestran Gmail y Google Calendar, y el motor de IA puede usar todas las apps que vincules. Los accesos a esas apps los guarda Nous, no este PC, y los datos pasan por los servidores de Nous.'));
        if (state.status === 'loading') {
            section.append(el('p', 'nous-status', 'Cargando…'));
            return section;
        }
        if (state.status === 'error') {
            section.append(el('p', 'nous-status', state.error),
                button('nous-retry', 'Reintentar', 'nous-retry', load));
            return section;
        }
        if (state.notice) {
            const notice = el('p', 'nous-status', state.notice);
            notice.setAttribute('role', 'status');
            section.append(notice);
        }
        if (!allowed()) {
            section.append(blocked());
            return section;
        }
        if (state.snap.signed_in !== true || signingIn()) {
            section.append(signInPanel());
            return section;
        }
        if (state.snap.error?.message) section.append(el('p', 'nous-error', state.snap.error.message));
        if (state.snap.pending) section.append(linkPanel());
        if (state.snap.state === 'unchecked') {
            section.append(el('p', 'nous-hint', 'Pulsa «Comprobar» para ver qué apps tienes vinculadas en Nous.'));
        }
        const list = el('ul', 'services');
        list.append(...NOUS_SERVICES.map(serviceRow));
        section.append(list, linkedApps());
        const actions = el('div', 'actions');
        actions.append(button('nous-check', state.busy.has('check') && !linking() ? 'Comprobando…' : 'Comprobar', 'nous-check',
            () => check(), { disabled: state.busy.has('check') }));
        const portal = https(state.snap.portal_url);
        if (portal) actions.append(externalLink('nous-portal', 'Abrir el portal de Nous', 'nous-portal', portal));
        actions.append(button('nous-stop', 'Dejar de usar en IRIS', 'nous-stop', stop,
            { tone: 'danger', disabled: state.busy.has('stop') }));
        section.append(actions,
            el('p', 'nous-hint', 'Para desvincular una app, hazlo en el portal de Nous. Si una cuenta de Google está conectada de las dos formas, Correo y Calendario usan la de este PC.'));
        return section;
    }

    return {
        load,
        view,
        setVisibility(shown) {
            visible = Boolean(shown);
            schedule();
        },
        dispose() {
            if (disposed) return;
            disposed = true;
            generation += 1;
            clearTimeout(timer);
            timer = null;
            for (const controller of inFlight) controller.abort();
            inFlight.clear();
        },
    };
}
