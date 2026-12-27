// Generated from apps/store/ui/main.js by scripts/build_app_catalog.mjs: edit the original.
/**
 * Iris Store (F17): install IRIS OS apps from a .zip or from their folder.
 *
 * Core checks every package with the same rules as the build and keeps its files in the profile;
 * this window sends what the person chose and shows Core's review. The yes that installs is a
 * click in a Windows dialog that Core opens (core/install_confirmation.py): apps run in this same
 * page and could press any button drawn here, so a dialog of the page would prove nothing.
 * An installed app has the same access as Iris (the user's choice for this phase), and the window
 * says so before every installation. Uninstalling removes the app, its widgets and its shortcut.
 *
 * «Plugins del motor de IA» (2026-12-09): the official and verified plugins of the AI engine's
 * catalog (core/engine_plugins.py). Core installs one only after «Aceptar» in a Windows dialog, at
 * the catalog's exact pin, and disabled; Permisos enables it. This tab lists, installs, removes
 * and stores a plugin's keys in the engine's configuration (never shown again, never kept here).
 */
const CSS = 'store';
const API = '/api/app-packages';
export const MAX_FOLDER_FILES = 400;
// Sent as JSON with base64, a folder must stay under Core's 6 MB request limit.
export const MAX_FOLDER_BYTES = 4 * 1024 * 1024;
export const WARNING = 'Una app instalada tiene el mismo acceso que Iris: puede leer tu correo y tus conversaciones '
    + 'o solicitar acciones al motor de IA. Instala solo apps de personas en las que confíes. Si la descargaste de internet, '
    + 'revisa antes su código o pídele a una IA que lo revise.';
// What kind of app it is, shown first in the review: Python reaches the whole PC, an
// interface-only app runs inside Iris' window (both audits of 2026-11-17 asked for this).
// Inside that window it can use everything Iris' interface uses, the AI engine included
// (audit H07, 2026-12-08): the text says so.
export const KIND_UI = Object.freeze({ title: 'Solo interfaz',
    text: 'Funciona dentro de la ventana de Iris. Puede usar todo lo que usa Iris: tu correo, tus conversaciones '
        + 'y el motor de IA. Según tus Permisos, el motor de IA puede usar la consola y tus archivos. '
        + 'No instala programas propios.' });
// Shown while Core waits for the person's answer in the Windows dialog.
export const WINDOWS_CONFIRM = 'Confirma la instalación en la ventana de Windows que se abrió.';
export const PLUGIN_API = '/api/engine-plugins';
export const PLUGIN_INTRO = 'Plugins oficiales y verificados del catálogo del motor de IA. Se instalan desactivados; '
    + 'los activas después en Permisos › Plugins del motor de IA.';
export const PLUGIN_WARNING = 'Un plugin activado tiene acceso completo, como el motor de IA: tus archivos, tus claves y tus '
    + 'conversaciones. Permisos puede bloquear sus herramientas, pero no sus ganchos (hooks) ni su middleware: solo '
    + 'desactivarlo los apaga. Instala solo lo que vayas a usar.';
export const PLUGIN_WINDOWS_CONFIRM = 'Confirma la instalación del plugin en la ventana de Windows que se abrió.';
// Uninstalling with the data asks only there, for the same reason as installing.
export const WINDOWS_CONFIRM_ERASE = 'Confirma el borrado en la ventana de Windows que se abrió.';
// One cycle of the moving stripes of a bar whose size is unknown (style.css uses the same time).
const STRIPES_MS = 1200;
export const KIND_PYTHON = Object.freeze({ title: 'Ejecuta Python con tus permisos de Windows',
    text: 'Su código Python se ejecuta en tu equipo y puede leer y cambiar tus archivos, como cualquier '
        + 'programa que instales. No hay aislamiento.' });

export function formatSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${Math.round(bytes / 102.4) / 10} KB`;
    return `${Math.round(bytes / 104857.6) / 10} MB`;
}

function ignoredFolderPath(path) {
    return path.split('/').some((part) => part.startsWith('.') || part === 'node_modules' || part === '__MACOSX');
}

/** The files of a chosen folder worth sending: never hidden folders (.git), dependencies or macOS leftovers. */
export function folderEntries(items) {
    return [...items].map((item) => (item.file ? item : { file: item, path: item.webkitRelativePath || item.name }))
        .filter(({ path }) => path && !ignoredFolderPath(path));
}

export function toBase64(bytes) {
    let text = '';
    for (let index = 0; index < bytes.length; index += 0x8000) text += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
    return btoa(text);
}

/** A dropped folder, read with the browser's entries API ({ file, path } like a chosen folder). */
async function readEntry(entry, prefix = '', found = []) {
    const path = prefix + entry.name;
    if (found.length > MAX_FOLDER_FILES || ignoredFolderPath(path)) return found;
    if (entry.isFile) {
        found.push({ file: await new Promise((resolve, reject) => entry.file(resolve, reject)), path });
        return found;
    }
    const reader = entry.createReader();
    for (;;) {
        const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
        if (!batch.length || found.length > MAX_FOLDER_FILES) return found;
        for (const child of batch) await readEntry(child, `${path}/`, found);
    }
}

async function request(path, options = {}, base = API) {
    const response = await globalThis.fetch(`${base}${path}`, { cache: 'no-store', ...options });
    let data = null;
    try { data = await response.json(); } catch { /* the message below stands in */ }
    if (!response.ok) throw new Error(data?.error?.message || (typeof data?.detail === 'string' ? data.detail : '') || 'Iris Store no pudo completar la operación.');
    return data;
}

function el(tag, part, text) {
    const node = document.createElement(tag);
    node.className = `${CSS}-${part}`;
    node.dataset.part = part;
    if (text != null) node.textContent = text;
    return node;
}

function button(part, text, action, { primary = false } = {}) {
    const node = el('button', part, text);
    node.type = 'button';
    if (primary) node.classList.add(`${CSS}-primary`);
    node.addEventListener('click', action);
    return node;
}

function pluginRequest(path, options = {}) {
    return request(path, options, PLUGIN_API);
}

const JSON_HEADERS = Object.freeze({ 'Content-Type': 'application/json' });

/** «names: a, b, c…» for a card, at most eight names. */
export function listText(label, names) {
    const shown = names.slice(0, 8).join(', ');
    return `${label}: ${shown}${names.length > 8 ? `… (${names.length})` : ''}`;
}

export function createApp(context = {}) {
    let root = null, disposed = false, generation = 0, focusPart = '';
    // `desktopFailed`: the last change Core saved but the running desktop could not take yet.
    const state = { busy: '', error: '', notice: '', review: null, installed: [], games: [], loaded: false, changed: false, desktopFailed: null, removeData: new Set(),
        tab: 'apps', plugins: null, pluginsLoaded: false, pluginBusy: '', pluginError: '', pluginNotice: '', job: null };
    // Keys typed for a plugin, until «Guardar»: never rendered from Core, never sent anywhere else.
    const envDrafts = new Map();
    const pollMs = Number.isFinite(context.pluginPollMs) ? context.pluginPollMs : 800;
    let pollTimer = null;

    function set(changes, focus = '') {
        if (disposed) return;
        Object.assign(state, changes);
        focusPart = focus || focusPart;
        render();
    }

    async function loadInstalled() {
        try {
            const data = await request('');
            set({ installed: Array.isArray(data?.apps) ? data.apps : [], games: Array.isArray(data?.included?.games) ? data.included.games : [], loaded: true });
        } catch (error) {
            set({ loaded: true, error: error.message });
        }
    }

    /** Send a .zip (Blob) or a folder ({ file, path } list) to Core and show its review. */
    async function inspect(source) {
        const mine = ++generation;
        set({ busy: 'Revisando la app…', error: '', notice: '', review: null });
        try {
            let init;
            if (Array.isArray(source)) {
                const entries = folderEntries(source);
                if (!entries.length) throw new Error('La carpeta está vacía.');
                if (entries.length > MAX_FOLDER_FILES) throw new Error(`La carpeta tiene más de ${MAX_FOLDER_FILES} archivos.`);
                const total = entries.reduce((sum, entry) => sum + entry.file.size, 0);
                if (total > MAX_FOLDER_BYTES) throw new Error('La carpeta supera 4 MB. Elige solo la carpeta de la app.');
                const files = [];
                for (const { file, path } of entries) files.push({ path, data: toBase64(new Uint8Array(await file.arrayBuffer())) });
                init = { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ files }) };
            } else {
                if (!/\.zip$/i.test(source?.name || '')) throw new Error('Elige un archivo .zip o la carpeta de la app.');
                init = { headers: { 'Content-Type': 'application/zip' }, body: source };
            }
            const data = await request('/inspect', { method: 'POST', ...init });
            if (mine === generation) set({ busy: '', review: data }, 'review-title');
        } catch (error) {
            if (mine === generation) set({ busy: '', error: error.message }, 'error');
        }
    }

    /**
     * F17: take an install, update or removal into the running desktop, without reloading it.
     * If the desktop cannot be updated, the Store says so and offers «Reintentar»; reloading the
     * page stays as the last resort. An older shell without that ability gets the reload button.
     */
    async function applyToDesktop(done, focus = '') {
        if (typeof context.refreshApps !== 'function') {
            await loadInstalled();
            set({ busy: '', changed: true, notice: `${done} Recarga el escritorio para aplicar el cambio.` }, 'reload');
            return;
        }
        set({ busy: 'Actualizando el escritorio…', desktopFailed: null });
        const result = await Promise.resolve().then(() => context.refreshApps()).catch((error) => ({ ok: false, error: error?.message }));
        if (disposed) return;
        await loadInstalled();
        if (result?.ok) set({ busy: '', desktopFailed: null, notice: done }, focus);
        else set({ busy: '', desktopFailed: { done, focus }, notice: `${done} Pero el escritorio no se pudo actualizar.` }, 'retry-desktop');
    }

    /**
     * Have again a game that comes with IRIS (core/included_games.py). Core reads it from IRIS'
     * own folder, so there is no file to choose and no review to read: only the Windows dialog.
     */
    async function recover(game) {
        if (state.busy) return;
        const mine = ++generation;
        set({ busy: `Preparando «${game.name}»…`, error: '', notice: '', review: null });
        let review;
        try {
            review = await request(`/inspect/${encodeURIComponent(game.id)}`, { method: 'POST' });
        } catch (error) {
            if (mine === generation) set({ busy: '', error: error.message }, 'error');
            return;
        }
        if (mine !== generation || disposed) return;
        state.busy = '';
        await install(review);
    }

    async function install(review = state.review) {
        if (!review || state.busy) return;
        const update = !!review.app.current;
        const running = update && !!context.appInUse?.(review.app.id);
        // The review above already showed the kind of app and the warning. Core now opens a
        // Windows dialog with the same facts («Cancelar» is its default button) and installs
        // only after «Aceptar». `open` only adds Core's sentence about the restart.
        set({ busy: WINDOWS_CONFIRM, error: '', notice: '' });
        let data;
        try {
            data = await request('/install', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token: review.token, open: running }) });
        } catch (error) {
            // Cancelled, unanswered or refused: the review stays, so «Instalar» can ask again.
            set({ busy: '', error: error.message }, 'error');
            return;
        }
        if (disposed) return;
        const { id, name, widgets = [] } = data.installed.manifest;
        state.removeData.delete(id);
        set({ review: null });
        await applyToDesktop((update
            ? `«${name}» se actualizó${running ? ' y se reinició con la nueva versión' : ''}.`
            : `«${name}» ya está en Aplicaciones.${widgets.length ? ' Sus widgets están en Personalizar → Widgets.' : ''}`)
            + (data.warnings?.length ? ' ' + data.warnings.join(' ') : ''), `open-${id}`);
    }

    async function uninstall(app) {
        if (state.busy) return;
        const keepData = !state.removeData.has(app.id);
        // Erasing data asks once, in Core's Windows dialog; keeping it, here.
        const ok = !keepData || await context.confirm?.({
            title: `Desinstalar «${app.manifest.name}»`,
            message: 'Se cerrarán sus ventanas y se quitarán la app, sus widgets y su acceso del inicio.'
                + (app.manifest.extension ? ' También se detendrán sus funciones Python y se retirará su skill administrada, si la incluye.'
                    + ' Se conservarán sus datos locales.' : ''),
            question: '¿Quieres desinstalarla?', confirmLabel: 'Desinstalar', cancelLabel: 'Cancelar',
        });
        if (!ok || disposed) return;
        set({ busy: keepData ? 'Desinstalando…' : WINDOWS_CONFIRM_ERASE, error: '', notice: '' });
        let data;
        try {
            const installation = /\/files\/(ins_[a-f0-9]{32})\//.exec(app.entry || '')?.[1];
            data = await request(`/${encodeURIComponent(app.id)}${keepData ? '' : '?keep_data=false'}`, {
                method: 'DELETE', ...(installation ? { headers: { 'X-Iris-App-Installation': installation } } : {}),
            });
        } catch (error) {
            set({ busy: '', error: error.message }, 'error');
            return;
        }
        state.removeData.delete(app.id);
        await applyToDesktop(`«${app.manifest.name}» se desinstaló.`
            + (data.warnings?.length ? ' ' + data.warnings.join(' ') : '')
            + (state.games.some((game) => game.id === app.id) ? ' Para tenerla de vuelta, está abajo, en «Vienen con IRIS».' : '')
            + (data.desktop_cleaned ? '' : ' Si quedó un widget, aparece como no disponible y puedes quitarlo.'), 'pick-zip');
    }

    async function loadPlugins() {
        try {
            const data = await pluginRequest('');
            if (disposed) return;
            set({ plugins: data, pluginsLoaded: true });
            if (data?.job?.state === 'running' && !state.job) watchJob(data.job);
        } catch (error) {
            set({ pluginsLoaded: true, pluginError: error.message });
        }
    }

    /** Follow Core's job until it ends, then read the list again. */
    function watchJob(job) {
        set({ job, pluginBusy: job.phase_text || 'Trabajando…' });
        const tick = async () => {
            pollTimer = null;
            if (disposed) return;
            let current;
            try {
                current = (await pluginRequest(`/jobs/${encodeURIComponent(job.id)}`))?.job;
            } catch (error) {
                set({ job: null, pluginBusy: '', pluginError: error.message }, 'plugins-error');
                return;
            }
            if (disposed) return;
            if (current?.state === 'running') {
                set({ job: current, pluginBusy: current.phase_text || 'Trabajando…' });
                pollTimer = setTimeout(tick, pollMs);
                return;
            }
            await loadPlugins();
            if (current?.state === 'done') set({ job: null, pluginBusy: '', pluginNotice: current.message || 'Listo.' }, 'plugins-status');
            else set({ job: null, pluginBusy: '', pluginError: current?.message || 'No se pudo completar.' }, 'plugins-error');
        };
        pollTimer = setTimeout(tick, pollMs);
    }

    async function startPluginJob(path, options, waiting) {
        if (state.pluginBusy || state.job) return;
        set({ pluginBusy: waiting, pluginError: '', pluginNotice: '' });
        let data;
        try {
            data = await pluginRequest(path, options);
        } catch (error) {
            set({ pluginBusy: '', pluginError: error.message }, 'plugins-error');
            return;
        }
        if (disposed) return;
        if (data?.job) watchJob(data.job);
        else set({ pluginBusy: '', pluginNotice: data?.message || '' });
    }

    function installPlugin(card) {
        // The card already showed what it brings and the warning. Core asks in a Windows dialog
        // («Cancelar» is its default) and downloads only after «Aceptar».
        return startPluginJob('/install', { method: 'POST', headers: JSON_HEADERS,
            body: JSON.stringify({ name: card.name, sha: card.sha }) }, PLUGIN_WINDOWS_CONFIRM);
    }

    async function removePlugin(card) {
        if (state.pluginBusy || state.job) return;
        const ok = await context.confirm?.({
            title: `Quitar «${card.title}»`,
            message: 'Se borra su código del motor de IA. Las claves que guardaste para él se quedan en la configuración del motor de IA.',
            question: '¿Quieres quitarlo?', confirmLabel: 'Quitar', cancelLabel: 'Cancelar',
        });
        if (!ok || disposed) return;
        await startPluginJob(`/${encodeURIComponent(card.name)}`, { method: 'DELETE' }, 'Quitándolo…');
    }

    async function saveEnv(card) {
        if (state.pluginBusy || state.job) return;
        const values = {};
        for (const name of card.provides.env) {
            const value = envDrafts.get(`${card.name}:${name}`);
            if (value && value.trim()) values[name] = value.trim();
        }
        if (!Object.keys(values).length) {
            set({ pluginError: 'Escribe al menos un valor antes de guardar.' }, 'plugins-error');
            return;
        }
        set({ pluginBusy: 'Guardando en la configuración del motor de IA…', pluginError: '', pluginNotice: '' });
        try {
            await pluginRequest(`/${encodeURIComponent(card.name)}/env`, { method: 'POST', headers: JSON_HEADERS,
                body: JSON.stringify({ values }) });
        } catch (error) {
            set({ pluginBusy: '', pluginError: error.message }, 'plugins-error');
            return;
        }
        for (const name of card.provides.env) envDrafts.delete(`${card.name}:${name}`);
        await loadPlugins();
        set({ pluginBusy: '', pluginNotice: `Guardado. «${card.title}» lo usará en la próxima conversación.` }, 'plugins-status');
    }

    function envForm(card) {
        const form = el('div', `env-${card.name}`);
        form.classList.add(`${CSS}-env`);
        form.append(el('p', 'env-title', card.env_missing.length
            ? `Necesita ${card.env_missing.length === 1 ? 'una clave' : `${card.env_missing.length} claves`} para funcionar. Se guardan en la configuración del motor de IA.`
            : 'Sus claves ya están guardadas. Escribe una nueva solo si quieres cambiarla.'));
        for (const name of card.provides.env) {
            const label = el('label', 'env-field');
            const input = el('input', `env-${card.name}-${name}`);
            input.type = 'password';
            input.autocomplete = 'off';
            input.spellcheck = false;
            input.value = envDrafts.get(`${card.name}:${name}`) || '';
            input.setAttribute('aria-label', name);
            input.addEventListener('input', () => envDrafts.set(`${card.name}:${name}`, input.value));
            const missing = card.env_missing.includes(name);
            label.append(el('span', 'env-name', `${name}${missing ? ' · falta' : ' · guardada'}`), input);
            form.append(label);
        }
        form.append(button(`save-env-${card.name}`, 'Guardar claves', () => void saveEnv(card)));
        return form;
    }

    function pluginCard(card, engine) {
        const item = el('li', `plugin-${card.name}`);
        item.classList.add(`${CSS}-plugin`);
        if (!card.available) item.classList.add(`${CSS}-plugin-off`);
        const heading = el('div', 'plugin-heading');
        const pin = card.version ? `v${card.version} · pin ${card.short_sha}` : `pin ${card.short_sha}`;
        heading.append(el('h4', 'plugin-title', card.title), el('p', 'plugin-meta', `${card.tier_label} · ${card.category_label} · ${pin}`));
        item.append(heading, el('p', 'plugin-description', card.summary || card.description));
        if (card.summary) {  // the catalog's own words, in technical English, for who wants the detail
            const original = el('details', 'plugin-original');
            original.append(el('summary', 'plugin-original-summary', 'Descripción original, en inglés'), el('p', 'plugin-original-text', card.description));
            item.append(original);
        }
        item.append(el('p', card.compatible ? 'plugin-compatible' : 'plugin-incompatible', card.compatible
            ? `Compatible con el motor de IA${engine ? ` ${engine}` : ''}${card.requires_engine ? ` (pide ${card.requires_engine})` : ''}.`
            : `No es compatible con el motor de IA${engine ? ` ${engine}` : ''}: pide ${card.requires_engine}.`));
        const provides = el('ul', 'plugin-provides');
        const add = (part, label, names) => { if (names.length) provides.append(el('li', part, listText(label, names))); };
        add('plugin-tools', 'Herramientas', card.provides.tools);
        add('plugin-hooks', 'Ganchos (hooks)', card.provides.hooks);
        add('plugin-middleware', 'Middleware', card.provides.middleware);
        if (card.provides.mcp) provides.append(el('li', 'plugin-mcp', 'Incluye un servidor MCP.'));
        add('plugin-env', 'Variables que necesita', card.provides.env);
        if (!provides.children.length) provides.append(el('li', 'plugin-none', 'No declara herramientas: trae instrucciones o configuración para el motor de IA.'));
        item.append(provides);
        if (card.provides.hooks.length || card.provides.middleware.length) {
            item.append(el('p', 'plugin-hooks-note', 'Sus ganchos y su middleware se ejecutan mientras esté activado: Permisos no puede limitarlos.'));
        }
        for (const issue of card.known_issues || []) item.append(el('p', 'plugin-issue', `Aviso del catálogo: ${issue}`));
        const actions = el('div', 'plugin-actions');
        if (card.installed) {
            const status = card.outside ? 'Instalado · activado fuera de IRIS: sus herramientas siguen bloqueadas'
                : card.allowed ? 'Instalado · activado en Permisos' : 'Instalado · desactivado: actívalo en Permisos';
            actions.append(el('span', `plugin-state-${card.name}`, status),
                button(`remove-plugin-${card.name}`, 'Quitar', () => void removePlugin(card)));
            item.append(actions);
            if (card.provides.env.length) item.append(envForm(card));
        } else if (card.available) {
            const install = button(`install-plugin-${card.name}`, 'Instalar', () => void installPlugin(card), { primary: true });
            if (state.job) install.disabled = true;
            actions.append(install);
            item.append(actions);
        } else {
            item.append(el('p', `plugin-reason-${card.name}`, card.reason));
        }
        const job = state.job;
        if (job && job.name === card.name && job.state === 'running') item.append(jobProgress(job));
        return item;
    }

    /**
     * What Core is doing for this card now, drawn like «Actualizaciones del sistema»: the step and
     * its percent, the bar and the sizes under it. GitHub does not send the archive's size, so the
     * bar is usually striped and moving (no value) while the downloaded megabytes grow below it.
     */
    function jobProgress(job) {
        const box = el('div', `plugin-progress-${job.name}`);
        box.classList.add(`${CSS}-plugin-progress`);
        const title = job.phase_title || job.phase_text || 'Trabajando…';
        const head = el('div', 'plugin-progress-head');
        const text = el('strong', `plugin-progress-text-${job.name}`, title);
        text.setAttribute('aria-live', 'polite');
        head.append(text);
        const bar = el('progress', `plugin-progress-bar-${job.name}`);
        bar.setAttribute('aria-label', title);
        const done = Number(job.progress?.done) || 0;
        const total = Number(job.progress?.total) || 0;
        if (total > 0) {
            const finished = Math.min(done, total);
            bar.max = total;
            bar.value = finished;
            const percent = el('span', `plugin-progress-percent-${job.name}`, `${Math.floor((finished / total) * 100)} %`);
            percent.setAttribute('aria-hidden', 'true');
            head.append(percent);
        } else {
            // The card is drawn again on every poll: start the stripes where they were, not from 0.
            bar.style?.setProperty?.('animation-delay', `-${Date.now() % STRIPES_MS}ms`);
        }
        box.append(head, bar);
        if (job.detail) box.append(el('span', `plugin-progress-detail-${job.name}`, job.detail));
        return box;
    }

    function pluginsSection() {
        const section = el('section', 'plugins');
        section.append(el('p', 'plugins-intro', PLUGIN_INTRO));
        const warning = el('p', 'plugins-warning', PLUGIN_WARNING);
        warning.setAttribute('role', 'note');
        section.append(warning);
        const status = el('p', 'plugins-status', state.pluginBusy || state.pluginNotice);
        status.setAttribute('role', 'status');
        status.tabIndex = -1;
        section.append(status);
        if (state.pluginError) {
            const error = el('p', 'plugins-error', state.pluginError);
            error.setAttribute('role', 'alert');
            error.tabIndex = -1;
            section.append(error);
        }
        if (!state.pluginsLoaded) { section.append(el('p', 'plugins-loading', 'Leyendo el catálogo…')); return section; }
        const data = state.plugins;
        const cards = Array.isArray(data?.plugins) ? data.plugins : [];
        if (!cards.length) { section.append(el('p', 'plugins-empty', 'Este motor de IA no trae un catálogo de plugins.')); return section; }
        const engine = data.engine_version || '';
        const offered = cards.filter((card) => card.installed || card.available);
        const other = cards.filter((card) => !card.installed && !card.available);
        section.append(el('p', 'plugins-count', `${offered.length} disponibles · ${other.length} no disponibles desde IRIS${engine ? ` · motor de IA ${engine}` : ''}`));
        const list = el('ul', 'plugins-list');
        for (const card of offered) list.append(pluginCard(card, engine));
        section.append(list);
        if (other.length) {
            const details = el('details', 'plugins-other');
            details.append(el('summary', 'plugins-other-summary', `No disponibles desde IRIS todavía (${other.length})`));
            const rest = el('ul', 'plugins-other-list');
            for (const card of other) rest.append(pluginCard(card, engine));
            details.append(rest);
            section.append(details);
        }
        return section;
    }

    function tabs() {
        const bar = el('div', 'tabs');
        bar.setAttribute('role', 'tablist');
        for (const [id, label] of [['apps', 'Apps'], ['plugins', 'Plugins del motor de IA']]) {
            const tab = button(`tab-${id}`, label, () => {
                if (state.tab === id) return;
                set({ tab: id }, `tab-${id}`);
                if (id === 'plugins' && !state.pluginsLoaded) void loadPlugins();
            });
            tab.setAttribute('role', 'tab');
            tab.setAttribute('aria-selected', String(state.tab === id));
            if (state.tab === id) tab.classList.add(`${CSS}-tab-active`);
            bar.append(tab);
        }
        return bar;
    }

    function picker(part, label, options) {
        const input = el('input', `${part}-input`);
        input.type = 'file';
        input.hidden = true;
        input.tabIndex = -1;
        Object.assign(input, options);
        input.addEventListener('change', () => {
            const files = [...(input.files || [])];
            input.value = '';
            if (files.length) void inspect(options.webkitdirectory ? files : files[0]);
        });
        return [button(part, label, () => input.click(), { primary: part === 'pick-zip' }), input];
    }

    function dropZone() {
        const zone = el('div', 'drop');
        zone.setAttribute('role', 'group');
        zone.setAttribute('aria-label', 'Elegir la app que quieres instalar');
        zone.append(el('p', 'drop-text', 'Arrastra aquí el .zip o la carpeta de la app'),
            ...picker('pick-zip', 'Elegir archivo .zip', { accept: '.zip,application/zip' }),
            ...picker('pick-folder', 'Elegir carpeta', { webkitdirectory: true }));
        zone.addEventListener('dragover', (event) => { event.preventDefault(); zone.classList.add(`${CSS}-dragging`); });
        zone.addEventListener('dragleave', () => zone.classList.remove(`${CSS}-dragging`));
        zone.addEventListener('drop', async (event) => {
            event.preventDefault();
            zone.classList.remove(`${CSS}-dragging`);
            const item = [...(event.dataTransfer?.items || [])].find((entry) => entry.kind === 'file');
            const entry = item?.webkitGetAsEntry?.();
            if (entry?.isDirectory) void inspect(await readEntry(entry).catch(() => []));
            else if (event.dataTransfer?.files?.[0]) void inspect(event.dataTransfer.files[0]);
        });
        return zone;
    }

    function icon(name) {
        const holder = el('span', 'icon');
        holder.setAttribute('aria-hidden', 'true');
        // The shell's own icon set (os_icons.js), passed in by the shell; never markup from a package.
        if (typeof context.icon === 'function') holder.innerHTML = context.icon(name);
        return holder;
    }

    function reviewCard(review) {
        const { app } = review;
        const card = el('section', 'review');
        const title = el('h3', 'review-title', app.name);
        title.tabIndex = -1;
        const head = el('header', 'review-head');
        const heading = el('div', 'review-heading');
        const replaces = !app.current ? '' : app.current.version === app.version ? ' · ya instalada: se reinstalará'
            : ` · reemplaza la ${app.current.version}`;
        heading.append(title, el('p', 'review-version', `Versión ${app.version}${replaces}`));
        head.append(icon(app.icon), heading);
        const python = !!app.extension?.python;
        const kind = python ? KIND_PYTHON : KIND_UI;
        const kindNote = el('p', python ? 'kind-python' : 'kind-ui');
        kindNote.setAttribute('role', 'note');
        // The leading space keeps the two parts apart when read aloud; the flex layout hides it.
        kindNote.append(el('strong', 'kind-title', kind.title), el('span', 'kind-text', ` ${kind.text}`));
        card.append(head, kindNote, el('p', 'review-description', app.description));
        if (app.widgets.length) card.append(el('p', 'review-widgets', `Incluye ${app.widgets.length === 1 ? 'un widget' : `${app.widgets.length} widgets`}: ${app.widgets.map((widget) => widget.name).join(', ')}.`));
        if (app.extension) {
            const components = el('section', 'components');
            components.append(el('h4', 'components-title', 'Qué se añadirá'));
            if (app.extension.python) components.append(el('p', 'component-python', 'Funciones locales en Python, en un proceso propio de esta app.'));
            if (app.extension.skill) components.append(el('p', 'component-skill', 'Unas instrucciones (skill) para que Iris sepa usar la app.'));
            // Operations only its own window uses never reach Iris, so they are not listed as hers.
            const forIris = app.extension.operations.filter(op => op.audience !== 'ui');
            if (forIris.length) components.append(el('p', 'component-actions', `Acciones que Iris podrá usar: ${forIris.map(op => op.label).join(', ')}.`));
            components.append(el('p', 'component-dependencies', 'No requiere descargar motores ni instalar librerías adicionales.'));
            card.append(components);
        }
        card.append(el('p', 'review-size', `${formatSize(app.size)} · ${app.files} ${app.files === 1 ? 'archivo' : 'archivos'}`));
        if (app.ignored.length) {
            const details = el('details', 'review-ignored');
            details.append(el('summary', 'review-ignored-summary', `No se instalan ${app.ignored.length} archivos (documentación y pruebas)`));
            const list = el('ul', 'review-ignored-list');
            for (const name of app.ignored.slice(0, 30)) list.append(el('li', 'review-ignored-item', name));
            details.append(list);
            card.append(details);
        }
        card.append(el('h4', 'risks-title', 'Lo que hace su código'));
        if (app.risks.length) {
            const list = el('ul', 'risks');
            for (const risk of app.risks) {
                const item = el('li', `risk-${risk.code}`, risk.label);
                item.classList.add(`${CSS}-risk`);
                item.append(el('small', 'risk-files', ` (${risk.files.slice(0, 4).join(', ')}${risk.files.length > 4 ? '…' : ''})`));
                list.append(item);
            }
            card.append(list);
        } else {
            card.append(el('p', 'risks-none', 'No encontramos conexiones a internet, llamadas a funciones de Iris ni código oculto.'));
        }
        card.append(el('p', 'risks-note', 'Esta revisión es automática y orientativa: no garantiza que la app sea segura.'));
        const warning = el('p', 'warning', WARNING);
        warning.setAttribute('role', 'note');
        const actions = el('div', 'review-actions');
        actions.append(button('install', app.current ? 'Actualizar' : 'Instalar', () => void install(), { primary: true }),
            button('cancel', 'Cancelar', () => { generation++; set({ review: null }, 'pick-zip'); }));
        card.append(warning, actions);
        return card;
    }

    function installedList() {
        const section = el('section', 'installed');
        section.append(el('h3', 'installed-title', 'Apps instaladas'));
        if (!state.loaded) { section.append(el('p', 'installed-loading', 'Leyendo…')); return section; }
        if (!state.installed.length) { section.append(el('p', 'installed-empty', 'Todavía no hay apps instaladas.')); return section; }
        const list = el('ul', 'installed-list');
        for (const app of state.installed) {
            const row = el('li', `installed-${app.id}`);
            row.classList.add(`${CSS}-row`);
            const text = el('div', 'row-text');
            const date = Number.isNaN(Date.parse(app.installed_at)) ? '' : ` · ${new Date(app.installed_at).toLocaleDateString('es', { day: 'numeric', month: 'short', year: 'numeric' })}`;
            text.append(el('strong', 'row-name', app.manifest.name), el('small', 'row-meta', `${app.included ? 'Viene con IRIS · v' : 'V'}ersión ${app.version} · ${formatSize(app.size)}${date}`));
            if (app.manifest.extension?.python) {
                const label = el('label', 'remove-data');
                const input = el('input', `remove-data-${app.id}`);
                input.type = 'checkbox'; input.checked = state.removeData.has(app.id);
                input.addEventListener('change', () => input.checked ? state.removeData.add(app.id) : state.removeData.delete(app.id));
                label.append(input, el('span', 'remove-data-label', 'Eliminar también sus datos al desinstalar'));
                text.append(label);
            }
            const actions = el('div', 'row-actions');
            if (context.installedApps?.has?.(app.id)) actions.append(button(`open-${app.id}`, 'Abrir', () => context.openApp?.(app.id)));
            else actions.append(el('small', 'row-reload', 'Recarga el escritorio para usarla'));
            actions.append(button(`uninstall-${app.id}`, 'Desinstalar', () => void uninstall(app)));
            row.append(icon(app.manifest.icon), text, actions);
            list.append(row);
        }
        section.append(list);
        return section;
    }

    /** The games of this IRIS that are not installed, with one button to have each again. */
    function gamesList() {
        const away = state.games.filter((game) => game.state !== 'installed');
        if (!away.length) return null;
        const section = el('section', 'games');
        section.append(el('h3', 'games-title', 'Vienen con IRIS'));
        if (away.some((game) => game.state === 'coming')) {
            section.append(el('p', 'games-note', 'IRIS lo está preparando todo. En un momento estará en Aplicaciones.'));
            return section;
        }
        section.append(el('p', 'games-note', 'Juegos y lectores que quitaste o que faltan. No hace falta internet ni ningún archivo.'));
        const list = el('ul', 'games-list');
        for (const game of away) {
            const row = el('li', `game-${game.id}`);
            row.classList.add(`${CSS}-row`);
            const text = el('div', 'row-text');
            text.append(el('strong', 'row-name', game.name), el('small', 'row-meta', game.state === 'removed'
                ? game.description : 'No se pudo instalar automáticamente. Puedes ponerla tú.'));
            const actions = el('div', 'row-actions');
            const action = button(`recover-${game.id}`, game.state === 'removed' ? 'Recuperar' : 'Instalar', () => void recover(game));
            action.setAttribute('aria-label', `${action.textContent} ${game.name}`);
            actions.append(action);
            row.append(icon(game.icon), text, actions);
            list.append(row);
        }
        section.append(list);
        return section;
    }

    function render() {
        if (!root || disposed) return;
        const wrap = el('div', 'root');
        wrap.append(el('h2', 'title', 'Iris Store'), tabs());
        if (state.tab === 'plugins') {
            wrap.append(pluginsSection());
            root.replaceChildren(wrap);
            const busy = !!(state.pluginBusy || state.job);
            for (const node of wrap.querySelectorAll?.('button') || []) {
                if (!node.dataset.part.startsWith('tab-') && busy) node.disabled = true;
            }
            if (focusPart) {
                const target = root.querySelector?.(`[data-part="${focusPart}"]`);
                focusPart = '';
                target?.focus?.();
            }
            return;
        }
        wrap.append(el('p', 'intro', 'Aquí se instalan apps para tu escritorio, desde un archivo .zip o desde su carpeta. Las habilidades para la IA están en «Habilidades de IA». Iris comprueba que la app tenga el formato correcto antes de instalarla.'),
            dropZone());
        const status = el('p', 'status', state.busy || state.notice);
        status.setAttribute('role', 'status');
        wrap.append(status);
        if (state.error) {
            const error = el('p', 'error', state.error);
            error.setAttribute('role', 'alert');
            error.tabIndex = -1;
            wrap.append(error);
        }
        const reload = () => (context.reload || (() => globalThis.location?.reload()))();
        if (state.desktopFailed) {
            const { done, focus } = state.desktopFailed;
            const actions = el('div', 'desktop-actions');
            actions.append(button('retry-desktop', 'Reintentar', () => void applyToDesktop(done, focus), { primary: true }),
                button('reload', 'Recargar el escritorio', reload));
            wrap.append(actions);
        } else if (state.changed) wrap.append(button('reload', 'Recargar el escritorio', reload, { primary: true }));
        if (state.review) wrap.append(reviewCard(state.review));
        wrap.append(installedList());
        const games = state.loaded ? gamesList() : null;
        if (games) wrap.append(games);
        root.replaceChildren(wrap);
        for (const node of wrap.querySelectorAll?.('button') || []) {
            node.disabled = !!state.busy && node.dataset.part !== 'cancel' && !node.dataset.part.startsWith('tab-');
        }
        if (focusPart) {
            const target = root.querySelector?.(`[data-part="${focusPart}"]`);
            focusPart = '';
            target?.focus?.();
        }
    }

    return {
        mount(node) { root = node; render(); },
        async refresh() { await loadInstalled(); if (state.tab === 'plugins' && !state.job) await loadPlugins(); },
        setVisibility() { /* a plugin job keeps being followed; nothing else runs in the background */ },
        dispose() {
            disposed = true; generation++;
            if (pollTimer) clearTimeout(pollTimer);
            pollTimer = null; envDrafts.clear();
            root?.replaceChildren(); root = null;
        },
    };
}
