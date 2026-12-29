import {
    continuityDefaultProfile,
    continuityModeCopy,
    continuityTimeLabel,
    filterContinuitySessions,
    normalizeContinuitySnapshot,
} from './continuity_state.js?v=6';
import { irisConfirm, irisForm } from './iris_dialog.js?v=10';
import { osIconSvg } from './os_icons.js?v=4';
import { countOf } from './plural.js?v=1';

const escapeHtml = (value = '') => String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');

/** The engine calls the first profile «default». */
const profileLabel = (name = '') => (!name || name === 'default' ? 'Principal' : name);

/** Where a conversation was held; a channel (Telegram, Discord…) keeps its own name. */
const SOURCES = Object.freeze({ api_server: 'IRIS', api: 'IRIS', cli: 'Consola', tui: 'Consola', cron: 'Tarea programada' });
const sourceLabel = (source = '') => SOURCES[source] || (source ? source[0].toUpperCase() + source.slice(1) : 'IRIS');

export class ContinuityCenterApp {
    constructor({
        root = null,
        fetchImpl = globalThis.fetch?.bind(globalThis),
        dialogs = { confirm: irisConfirm, form: irisForm },
    } = {}) {
        this.root = root;
        this.fetchImpl = fetchImpl;
        // IRIS OS' own dialogs: the browser's confirm/prompt would show as
        // «Una página incrustada en 127.0.0.1 dice…» in the desktop app.
        this.dialogs = dialogs;
        this.snapshot = normalizeContinuitySnapshot();
        this.loading = false;
        this.notice = '';
        this.error = '';
        this.query = '';
        this.profile = 'all';
        this.workspace = 'all';
        this.selectedSessionId = '';
        this.createOpen = false;
        this.busyAction = '';
        this._loaded = false;
        this._bound = false;
        this._bind();
        this.render();
    }

    _bind() {
        if (!this.root || this._bound) return;
        this._bound = true;
        this.root.addEventListener('click', (event) => this._handleClick(event));
        this.root.addEventListener('input', (event) => {
            if (!event.target?.matches?.('[data-continuity-search]')) return;
            this.query = event.target.value || '';
            this._ensureSelectedSession();
            this._renderSessionRegion();
        });
        this.root.addEventListener('submit', (event) => {
            const form = event.target?.closest?.('[data-continuity-create-form]');
            if (!form) return;
            event.preventDefault();
            this._createProfile(new FormData(form));
        });
    }

    async _request(path, options = {}) {
        if (!this.fetchImpl) throw new Error('La red local de IRIS no está disponible.');
        const response = await this.fetchImpl(path, {
            cache: 'no-store',
            headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
            ...options,
        });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = payload?.detail;
            const message = Array.isArray(detail)
                ? detail.map((item) => item?.msg || '').filter(Boolean).join(' · ')
                : detail || payload?.error || payload?.message;
            throw new Error(message || `IRIS respondió ${response.status}.`);
        }
        return payload;
    }

    async load(force = false) {
        if (this.loading || (this._loaded && !force)) return;
        this.loading = true;
        this.error = '';
        this.render();
        try {
            const payload = await this._request(`/api/hermes/continuity?limit=200${force ? '&force=true' : ''}`);
            this.snapshot = normalizeContinuitySnapshot(payload);
            this.profile = continuityDefaultProfile(this.snapshot, this.profile);
            this.workspace = this.snapshot.workspaces.some(({ id }) => id === this.workspace)
                ? this.workspace
                : 'all';
            this.selectedSessionId = this.snapshot.sessions.some(({ id }) => id === this.selectedSessionId)
                ? this.selectedSessionId
                : this.snapshot.sessions.find(({ isCurrent }) => isCurrent)?.id
                    || this.snapshot.sessions[0]?.id
                    || '';
            this._ensureSelectedSession();
            this._loaded = true;
        } catch (error) {
            this.error = error?.message || 'No pude leer tus perfiles y sesiones.';
        } finally {
            this.loading = false;
            this.render();
        }
    }

    _modeMarkup() {
        if (this.loading && !this._loaded) {
            return '<span class="continuity-mode" data-tone="partial"><i></i>Consultando perfiles</span>';
        }
        const mode = continuityModeCopy(this.snapshot.mode);
        return `<span class="continuity-mode" data-tone="${mode.tone}"><i></i>${escapeHtml(mode.label)}</span>`;
    }

    _profileMarkup() {
        if (!this.snapshot.profiles.length) {
            const reason = this.snapshot.profileScope === 'remote'
                ? 'El motor de IA está en otro equipo; IRIS no mostrará los perfiles de este equipo.'
                : 'El motor de IA no respondió o todavía no está listo.';
            return `<div class="continuity-empty"><strong>Sin perfiles visibles</strong><span>${reason}</span></div>`;
        }
        return this.snapshot.profiles.map((profile) => {
            const selected = this.profile === profile.name;
            const model = profile.model || 'Modelo pendiente';
            const activate = profile.active ? '' : `
                <button type="button" data-continuity-activate="${escapeHtml(profile.name)}">
                    Usar al reiniciar
                </button>`;
            return `
                <article class="continuity-profile ${selected ? 'selected' : ''}" data-profile="${escapeHtml(profile.name)}">
                    <button class="continuity-profile-main" type="button" data-continuity-profile="${escapeHtml(profile.name)}">
                        <span class="continuity-profile-sigil">${escapeHtml(profile.name.slice(0, 2).toUpperCase())}</span>
                        <span>
                            <strong>${escapeHtml(profileLabel(profile.name))}</strong>
                            <small>${escapeHtml(model)}</small>
                        </span>
                        ${profile.active ? '<em>ACTIVO</em>' : ''}
                    </button>
                    <div class="continuity-profile-meta">
                        <span>${profile.gateway === 'running' ? 'En marcha' : 'En pausa'}</span>
                        ${profile.distribution ? `<span>${escapeHtml(profile.distribution)}</span>` : ''}
                        ${activate}
                    </div>
                </article>`;
        }).join('');
    }

    _workspaceMarkup() {
        const profileWorkspaces = this.snapshot.workspaces.filter((workspace) => (
            this.profile === 'all' || workspace.profile === this.profile
        ));
        if (!profileWorkspaces.length) {
            return `
                <button type="button" class="active" data-continuity-workspace="all">
                    <strong>Conversaciones</strong>
                    <span>Esta versión no muestra las carpetas.</span>
                </button>`;
        }
        return [
            `<button type="button" class="${this.workspace === 'all' ? 'active' : ''}" data-continuity-workspace="all"><strong>Todos</strong><span>${countOf(profileWorkspaces.length, 'carpeta')}</span></button>`,
            ...profileWorkspaces.map((workspace) => `
                <button type="button" class="${this.workspace === workspace.id ? 'active' : ''}" data-continuity-workspace="${escapeHtml(workspace.id)}">
                    <strong>${escapeHtml(workspace.label)}</strong>
                    <span>${countOf(workspace.sessionCount, 'sesión', 'sesiones')} · ${escapeHtml(workspace.profile)}</span>
                </button>`),
        ].join('');
    }

    _filteredSessions() {
        return filterContinuitySessions(this.snapshot.sessions, {
            query: this.query,
            profile: this.profile,
            workspace: this.workspace,
            includeArchived: true,
        });
    }

    _ensureSelectedSession() {
        const visible = this._filteredSessions();
        if (!visible.some(({ id }) => id === this.selectedSessionId)) {
            this.selectedSessionId = visible[0]?.id || '';
        }
    }

    _sessionsMarkup() {
        const sessions = this._filteredSessions();
        if (!this.snapshot.supports.sessions) {
            const recovery = this.snapshot.apiReachable
                ? 'Esta versión del motor de IA no ofrece esta vista. Llegará con una actualización de Iris.'
                : 'Pulsa «Iniciar IRIS» para habilitar esta vista.';
            return `<div class="continuity-empty"><strong>Vista no disponible</strong><span>Iris no lee la base de datos de sesiones por su cuenta. ${recovery}</span></div>`;
        }
        if (!sessions.length) {
            const selectedProfile = this.snapshot.profiles.find(({ name }) => name === this.profile);
            if (
                selectedProfile
                && this.snapshot.gatewayProfile
                && selectedProfile.name !== this.snapshot.gatewayProfile
            ) {
                return '<div class="continuity-empty"><strong>Este perfil no está en uso</strong><span>Pulsa «Usar al reiniciar» y reinicia IRIS para ver sus sesiones.</span></div>';
            }
            return '<div class="continuity-empty"><strong>No hay coincidencias</strong><span>Cambia los filtros o inicia una conversación con IRIS.</span></div>';
        }
        const rows = sessions.map((session) => `
            <button type="button" class="continuity-session ${session.id === this.selectedSessionId ? 'selected' : ''}" data-continuity-session="${escapeHtml(session.id)}">
                <span class="continuity-session-line"><i></i></span>
                <span class="continuity-session-copy">
                    <span>
                        <strong>${escapeHtml(session.title)}</strong>
                        ${session.isCurrent ? '<em>AHORA</em>' : ''}
                        ${session.pinned ? '<em>FIJADA</em>' : ''}
                        ${session.archived ? '<em>ARCHIVADA</em>' : ''}
                    </span>
                    <small>${escapeHtml(session.preview || 'Sin vista previa guardada')}</small>
                    <span class="continuity-session-meta">
                        <b>${escapeHtml(continuityTimeLabel(session.lastActive))}</b>
                        <b>${countOf(session.messageCount, 'mensaje')}</b>
                        <b>${escapeHtml(sourceLabel(session.source))}</b>
                    </span>
                </span>
            </button>`).join('');
        const more = this.snapshot.hasMore
            ? '<div class="continuity-more">Hay más sesiones. Se muestran las 200 más recientes y las fijadas.</div>'
            : '';
        return rows + more;
    }

    _detailMarkup() {
        const session = this.snapshot.sessions.find(({ id }) => id === this.selectedSessionId);
        if (!session) {
            return `
                <div class="continuity-detail-empty">
                    <span class="continuity-orbit-mini"><i></i><i></i><i></i></span>
                    <strong>Selecciona una sesión</strong>
                    <p>IRIS mostrará solo datos seguros de la sesión, como el título y la fecha.</p>
                </div>`;
        }
        const canUpdate = this.snapshot.supports.sessionUpdate;
        const canFork = this.snapshot.supports.sessionFork
            && this.snapshot.supports.resumeInIris
            && !session.archived;
        const canResume = this.snapshot.supports.resumeInIris && !session.archived;
        const isCurrent = session.isCurrent;
        const resumeCopy = session.archived
            ? 'Esta sesión está archivada. Restáurala antes de continuar.'
            : canResume
                ? 'IRIS reemplazará el chat visible y seguirá esta conversación donde quedó.'
                : 'El motor de IA no está listo para continuarla. Revisa Diagnóstico.';
        return `
            <div class="continuity-detail-head">
                <span>${escapeHtml(profileLabel(session.profile))} / ${escapeHtml(sourceLabel(session.source))}</span>
                <strong>${escapeHtml(session.title)}</strong>
                <p>${escapeHtml(session.preview || 'Esta sesión no tiene vista previa.')}</p>
            </div>
            <dl class="continuity-ledger">
                <div><dt>Modelo</dt><dd>${escapeHtml(session.model || 'No registrado')}</dd></div>
                <div><dt>Mensajes</dt><dd>${session.messageCount}</dd></div>
                <div><dt>Tokens</dt><dd>${session.inputTokens + session.outputTokens}</dd></div>
                <div><dt>Carpeta</dt><dd>${escapeHtml(session.workspaceLabel || 'Ninguna')}</dd></div>
            </dl>
            <div class="continuity-detail-actions">
                <button type="button" data-continuity-copy-id="${escapeHtml(session.id)}">Copiar ID</button>
                <button type="button" data-continuity-session-action="rename" ${canUpdate ? '' : 'disabled'}>Renombrar</button>
                <button type="button" data-continuity-session-action="pin" ${canUpdate ? '' : 'disabled'}>${session.pinned ? 'Desfijar' : 'Fijar'}</button>
                <button type="button" data-continuity-fork ${canFork ? '' : 'disabled'}>Crear rama</button>
            </div>
            <div class="continuity-resume-boundary">
                <strong>Continuar dentro de IRIS</strong>
                <p>${escapeHtml(resumeCopy)}</p>
                <button type="button" data-continuity-resume ${canResume && !isCurrent && !this.busyAction ? '' : 'disabled'}>${isCurrent ? 'Conversación activa' : this.busyAction === 'resume' ? 'Cambiando de conversación…' : 'Continuar esta conversación'}</button>
            </div>`;
    }

    _createMarkup() {
        const sources = this.snapshot.profiles.map(({ name }) => `<option value="${escapeHtml(name)}">${escapeHtml(profileLabel(name))}</option>`).join('');
        return `
            <form class="continuity-create ${this.createOpen ? 'open' : ''}" data-continuity-create-form>
                <header><strong>Nuevo perfil</strong><button type="button" data-continuity-create-close aria-label="Cerrar creación">${osIconSvg('close')}</button></header>
                <label>Nombre<input name="name" required maxlength="64" pattern="[A-Za-z0-9][A-Za-z0-9_-]{0,63}" placeholder="trabajo"></label>
                <label>Descripción<input name="description" maxlength="280" placeholder="Qué debe hacer este perfil"></label>
                <label>Base<select name="clone_mode"><option value="blank">Perfil nuevo, por configurar</option><option value="config">Copiar configuración, identidad, skills, memoria y claves</option><option value="all">Copiar todo, menos las conversaciones</option></select></label>
                <label>Perfil de origen<select name="clone_from">${sources}</select></label>
                <p>Si copias otro perfil, también se copian sus claves, su identidad y su memoria. Las conversaciones no se copian.</p>
                <button type="submit">Crear perfil</button>
            </form>`;
    }

    render() {
        if (!this.root) return;
        const counts = this.snapshot.counts || {
            profiles: this.snapshot.profiles.length,
            sessions: this.snapshot.sessions.length,
            workspaces: this.snapshot.workspaces.length,
        };
        this.root.innerHTML = `
            <section class="continuity-surface" data-mode="${escapeHtml(this.snapshot.mode)}">
                <header class="continuity-hero">
                    <div class="continuity-orbit" aria-hidden="true"><i></i><i></i><i></i><b></b></div>
                    <div class="continuity-title">
                        <span>IRIS OS · CONTINUIDAD</span>
                        <strong>Perfiles y sesiones</strong>
                        <p>Cambia de propósito sin mezclar memoria, sesiones ni personalidad.</p>
                    </div>
                    <div class="continuity-stats">
                        <article><span>Perfiles</span><strong>${counts.profiles ?? this.snapshot.profiles.length}</strong></article>
                        <article><span>Sesiones</span><strong>${counts.sessions ?? this.snapshot.sessions.length}</strong></article>
                        <article><span>Carpetas</span><strong>${counts.workspaces ?? this.snapshot.workspaces.length}</strong></article>
                    </div>
                    <div class="continuity-hero-actions">
                        ${this._modeMarkup()}
                        <button type="button" data-continuity-refresh ${this.loading ? 'disabled' : ''}>${this.loading ? 'Leyendo perfiles…' : 'Actualizar'}</button>
                        <button type="button" data-continuity-session-create ${this.snapshot.supports.sessionCreate && this.snapshot.supports.resumeInIris && !this.busyAction ? '' : 'disabled'}>Nueva conversación</button>
                        <button type="button" data-continuity-create-open ${this.snapshot.supports.profiles ? '' : 'disabled'}>Nuevo perfil</button>
                    </div>
                </header>
                <div class="continuity-notice ${this.error || this.snapshot.error ? 'error' : ''}">
                    <strong>${escapeHtml(this.notice || this.error || this.snapshot.error || this.snapshot.notice || 'Preparando Perfiles y sesiones…')}</strong>
                    <span>${escapeHtml(this.snapshot.hermesVersion || 'Versión del motor de IA sin detectar')} · Perfil en uso: ${escapeHtml(profileLabel(this.snapshot.gatewayProfile || this.snapshot.activeProfile))}</span>
                </div>
                <div class="continuity-grid">
                    <aside class="continuity-profiles">
                        <header><span>01</span><div><strong>Perfiles</strong><small>Cada perfil guarda lo suyo por separado</small></div></header>
                        <div class="continuity-profile-list">${this._profileMarkup()}</div>
                    </aside>
                    <main class="continuity-journey">
                        <header class="continuity-journey-tools">
                            <label><span>Buscar</span><input type="search" data-continuity-search value="${escapeHtml(this.query)}" placeholder="Título, modelo o actividad"></label>
                        </header>
                        <nav class="continuity-workspaces" aria-label="Carpetas">${this._workspaceMarkup()}</nav>
                        <div class="continuity-session-list">${this._sessionsMarkup()}</div>
                    </main>
                    <aside class="continuity-detail">${this._detailMarkup()}</aside>
                </div>
                <footer class="continuity-doctrine">
                    <span>DÓNDE SE GUARDA</span>
                    <strong>El motor de IA guarda perfiles, memoria y sesiones.</strong>
                    <p>IRIS solo los muestra aquí: no los copia.</p>
                </footer>
                ${this._createMarkup()}
            </section>`;
    }

    _renderSessionRegion() {
        const list = this.root?.querySelector('.continuity-session-list');
        const detail = this.root?.querySelector('.continuity-detail');
        if (list) list.innerHTML = this._sessionsMarkup();
        if (detail) detail.innerHTML = this._detailMarkup();
    }

    async _handleClick(event) {
        const refresh = event.target?.closest?.('[data-continuity-refresh]');
        if (refresh) return this.load(true);
        if (event.target?.closest?.('[data-continuity-create-open]')) {
            this.createOpen = true;
            this.render();
            this.root?.querySelector('[data-continuity-create-form] input')?.focus();
            return;
        }
        if (event.target?.closest?.('[data-continuity-create-close]')) {
            this.createOpen = false;
            this.render();
            return;
        }
        const profileButton = event.target?.closest?.('[data-continuity-profile]');
        if (profileButton) {
            this.profile = profileButton.dataset.continuityProfile || 'all';
            this.workspace = 'all';
            const first = this._filteredSessions()[0];
            this.selectedSessionId = first?.id || '';
            this.render();
            return;
        }
        const workspaceButton = event.target?.closest?.('[data-continuity-workspace]');
        if (workspaceButton) {
            this.workspace = workspaceButton.dataset.continuityWorkspace || 'all';
            const first = this._filteredSessions()[0];
            this.selectedSessionId = first?.id || '';
            this.render();
            return;
        }
        const sessionButton = event.target?.closest?.('[data-continuity-session]');
        if (sessionButton) {
            this.selectedSessionId = sessionButton.dataset.continuitySession || '';
            this._renderSessionRegion();
            return;
        }
        const activate = event.target?.closest?.('[data-continuity-activate]');
        if (activate) return this._activateProfile(activate.dataset.continuityActivate || '');
        const copy = event.target?.closest?.('[data-continuity-copy-id]');
        if (copy) return this._copySessionId(copy.dataset.continuityCopyId || '');
        const action = event.target?.closest?.('[data-continuity-session-action]');
        if (action && !action.disabled) return this._updateSession(action.dataset.continuitySessionAction || '');
        const resume = event.target?.closest?.('[data-continuity-resume]');
        if (resume && !resume.disabled) return this._resumeSession();
        const createSession = event.target?.closest?.('[data-continuity-session-create]');
        if (createSession && !createSession.disabled) return this._createSession();
        const fork = event.target?.closest?.('[data-continuity-fork]');
        if (fork && !fork.disabled) return this._forkSession();
    }

    async _activateProfile(name) {
        if (!name) return;
        const agreed = await this.dialogs.confirm({
            title: 'Cambiar de perfil',
            icon: 'swap',
            message: `El motor de IA usará «${profileLabel(name)}» cuando se reinicie. Hasta entonces sigue con el perfil actual.`,
            question: '¿Continuar?',
            confirmLabel: 'Usar al reiniciar',
        });
        if (!agreed) return;
        this.notice = `Activando «${profileLabel(name)}»…`;
        this.render();
        try {
            const result = await this._request('/api/hermes/continuity/profiles/activate', {
                method: 'POST',
                body: JSON.stringify({ name, confirm: true }),
            });
            this.notice = result.message || `Perfil ${name} activado.`;
            await this.load(true);
        } catch (error) {
            this.error = error?.message || 'No pude activar el perfil.';
            this.render();
        }
    }

    async _createProfile(formData) {
        const payload = {
            name: String(formData.get('name') || ''),
            description: String(formData.get('description') || ''),
            clone_mode: String(formData.get('clone_mode') || 'blank'),
            clone_from: String(formData.get('clone_from') || 'default'),
        };
        this.notice = `Creando ${payload.name || 'el perfil'}…`;
        this.error = '';
        this.render();
        try {
            const result = await this._request('/api/hermes/continuity/profiles', {
                method: 'POST',
                body: JSON.stringify(payload),
            });
            this.createOpen = false;
            this.notice = result.message || 'Perfil creado.';
            await this.load(true);
        } catch (error) {
            this.error = error?.message || 'No pude crear el perfil.';
            this.createOpen = true;
            this.render();
        }
    }

    async _copySessionId(id) {
        try {
            await navigator.clipboard.writeText(id);
            this.notice = 'ID de sesión copiado. La consola del motor de IA puede reanudarla con --resume.';
        } catch {
            this.notice = `ID de sesión: ${id}`;
        }
        this.render();
    }

    _publishResumedSession(result) {
        const requestedId = result?.requested_session_id || result?.session_id || '';
        if (requestedId) this.selectedSessionId = requestedId;
        globalThis.dispatchEvent?.(new CustomEvent('IRIS:continuity-session-resumed', {
            detail: {
                sessionId: result?.session_id || requestedId,
                requestedSessionId: requestedId,
                title: result?.title || 'Sesión anterior',
                messages: Array.isArray(result?.messages) ? result.messages : [],
            },
        }));
    }

    async _resumeSession() {
        const session = this.snapshot.sessions.find(({ id }) => id === this.selectedSessionId);
        if (!session || session.isCurrent || this.busyAction) return;
        const agreed = await this.dialogs.confirm({
            title: 'Continuar conversación',
            icon: 'chat',
            message: `El chat mostrará «${session.title}». La conversación actual queda guardada en el motor de IA.`,
            question: '¿Continuar?',
            confirmLabel: 'Continuar aquí',
        });
        if (!agreed || this.busyAction) return;
        this.busyAction = 'resume';
        this.error = '';
        this.notice = `Abriendo ${session.title}…`;
        this.render();
        try {
            const result = await this._request(`/api/hermes/continuity/sessions/${encodeURIComponent(session.id)}/resume`, {
                method: 'POST',
                body: JSON.stringify({ confirm: true }),
            });
            this._publishResumedSession(result);
            this.notice = result.message || 'Conversación reanudada.';
            await this.load(true);
        } catch (error) {
            this.error = error?.message || 'No pude reanudar la conversación.';
        } finally {
            this.busyAction = '';
            this.render();
        }
    }

    async _createSession() {
        if (this.busyAction) return;
        const answer = await this.dialogs.form({
            title: 'Nueva conversación',
            icon: 'plus',
            fields: [{ name: 'title', label: 'Nombre (opcional)', placeholder: 'Sin nombre' }],
            confirmLabel: 'Crear',
        });
        if (answer == null || this.busyAction) return;
        const title = String(answer.title ?? '');
        this.busyAction = 'create';
        this.error = '';
        this.notice = 'Creando una conversación nueva…';
        this.render();
        try {
            const result = await this._request('/api/hermes/continuity/sessions', {
                method: 'POST',
                body: JSON.stringify({ title: title.trim(), confirm: true }),
            });
            this._publishResumedSession(result);
            this.notice = result.message || 'Nueva conversación abierta.';
            await this.load(true);
        } catch (error) {
            this.error = error?.message || 'No pude crear la conversación.';
        } finally {
            this.busyAction = '';
            this.render();
        }
    }

    async _forkSession() {
        const session = this.snapshot.sessions.find(({ id }) => id === this.selectedSessionId);
        if (!session || this.busyAction) return;
        // One dialog: what happens, the optional name and an explicit «Crear y abrir».
        const answer = await this.dialogs.form({
            title: 'Crear rama',
            icon: 'continuity',
            message: 'El motor de IA copiará esta conversación a una rama nueva y la abrirá. La original se conserva.',
            fields: [{ name: 'title', label: 'Nombre de la rama (opcional)', placeholder: 'Sin nombre' }],
            confirmLabel: 'Crear y abrir',
        });
        if (answer == null || this.busyAction) return;
        const title = String(answer.title ?? '');
        this.busyAction = 'fork';
        this.error = '';
        this.notice = `Creando una copia de ${session.title} para seguir por otro camino…`;
        this.render();
        try {
            const result = await this._request(`/api/hermes/continuity/sessions/${encodeURIComponent(session.id)}/fork`, {
                method: 'POST',
                body: JSON.stringify({ title: title.trim(), confirm: true }),
            });
            this._publishResumedSession(result);
            this.notice = result.message || 'Rama creada y abierta.';
            await this.load(true);
        } catch (error) {
            this.error = error?.message || 'No pude crear la rama.';
        } finally {
            this.busyAction = '';
            this.render();
        }
    }

    async _updateSession(action) {
        const session = this.snapshot.sessions.find(({ id }) => id === this.selectedSessionId);
        if (!session) return;
        let body = {};
        if (action === 'rename') {
            const answer = await this.dialogs.form({
                title: 'Renombrar sesión',
                icon: 'edit',
                fields: [{ name: 'title', label: 'Nuevo título', value: session.title, required: true }],
                confirmLabel: 'Renombrar',
            });
            const title = String(answer?.title ?? '').trim();
            if (answer == null || !title || title === session.title) return;
            body = { title };
        } else if (action === 'pin') {
            body = { pinned: !session.pinned };
        } else {
            return;
        }
        this.notice = 'Actualizando la sesión…';
        this.error = '';
        this.render();
        try {
            const result = await this._request(`/api/hermes/continuity/sessions/${encodeURIComponent(session.id)}`, {
                method: 'PATCH',
                body: JSON.stringify(body),
            });
            this.notice = result.message || 'Sesión actualizada.';
            await this.load(true);
        } catch (error) {
            this.error = error?.message || 'No pude actualizar la sesión.';
            this.render();
        }
    }
}
