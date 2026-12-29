import { errorText } from './error_text.js?v=1';
import { irisConfirm } from './iris_dialog.js?v=10';
import { osIconSvg } from './os_icons.js?v=4';
import {
    ENFORCEMENT_LABELS,
    PERMISSION_MODES,
    groupCapabilities,
    normalizeCapabilitySnapshot,
} from './capability_center_state.js?v=5';

// «Plugins del motor de IA» (core/engine_plugins.py): installed from Iris Store, allowed here.
export const PLUGIN_API = '/api/engine-plugins';
export const PLUGIN_NOTE = 'Un plugin permitido tiene acceso completo, como el motor de IA. Mientras está bloqueado, sus '
    + 'herramientas no llegan al motor de IA. Lo que hace por su cuenta (sus funciones automáticas) no se puede limitar: '
    + 'solo se apaga bloqueando el plugin.';
export const PLUGIN_ENABLE_WAIT = 'Confirma la activación del plugin en la ventana de Windows que se abrió.';

const UNKNOWN_COUNT = Object.freeze({ loading: '…', failed: '—' });
const PRESET_LABELS = Object.freeze({
    strict: 'Privado',
    balanced: 'Equilibrado',
    collaborative: 'Colaborativo',
});

function escapeHtml(value = '') {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function timeLabel(value = '') {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export class CapabilityCenterApp {
    constructor({ root, onSummary = null } = {}) {
        this.root = root || null;
        this.onSummary = onSummary;
        this.state = normalizeCapabilitySnapshot({});
        this.loading = false;
        this.loadedAt = 0;
        this.busy = '';
        this.error = '';
        this.notice = '';
        this.probe = null;
        this.plugins = [];
        this.pluginJob = null;
        this.pluginStatus = '';
        this._pluginTimer = null;
        this._bind();
        this.render();
    }

    _bind() {
        this.root?.addEventListener('click', (event) => this._onClick(event));
        this.root?.addEventListener('submit', (event) => this._onSubmit(event));
    }

    /** Until the first answer arrives nothing is known: say that, never a count of 0 or «no instalado». */
    _known(value, { loading = 'Cargando…', failed = 'Sin datos' } = {}) {
        return this.loadedAt ? value : this.error ? failed : loading;
    }

    async _json(response, context) {
        if (!response?.ok) {
            let detail = '';
            try {
                const body = await response.json();
                detail = body?.detail || body?.message || body?.error || '';
            } catch {}
            throw new Error(detail || `${context}: no se pudo completar. Vuelve a intentarlo.`);
        }
        return response.json();
    }

    async load(force = false) {
        if (this.loading) return;
        if (!force && this.loadedAt && Date.now() - this.loadedAt < 20000) return;
        this.loading = true;
        this.error = '';
        this.render();
        try {
            const response = await fetch(`/api/capability-center${force ? '?force=true' : ''}`, { cache: 'no-store' });
            this._snapshot = await this._json(response, 'Permisos');
            this.state = normalizeCapabilitySnapshot(this._snapshot);
            this.loadedAt = Date.now();
            this.onSummary?.(`${this.state.counts.ask} preguntan antes · ${this.state.toolSummary.enabled} herramientas activas`);
        } catch (error) {
            this.error = errorText(error);
        } finally {
            await this._loadPlugins();
            this.loading = false;
            this.render();
        }
    }

    /** The plugins Iris Store installed (best effort: Permisos works without them). */
    async _loadPlugins() {
        try {
            const response = await fetch(PLUGIN_API, { cache: 'no-store' });
            const data = response?.ok ? await response.json() : null;
            this.plugins = Array.isArray(data?.plugins) ? data.plugins.filter(card => card.installed) : [];
            if (data?.job?.state === 'running' && !this.pluginJob) this._watchPluginJob(data.job);
        } catch {
            this.plugins = [];
        }
    }

    _watchPluginJob(job) {
        this.pluginJob = job;
        this.busy = 'plugin';
        this.pluginStatus = job.phase_text || 'Trabajando…';
        this.render();
        const tick = async () => {
            this._pluginTimer = null;
            let current = null;
            try {
                const response = await fetch(`${PLUGIN_API}/jobs/${encodeURIComponent(job.id)}`, { cache: 'no-store' });
                current = (await this._json(response, 'Plugins del motor de IA'))?.job || null;
            } catch (error) {
                this.error = errorText(error);
            }
            if (current?.state === 'running') {
                this.pluginJob = current;
                this.pluginStatus = current.phase_text || 'Trabajando…';
                this.render();
                this._pluginTimer = setTimeout(tick, 800);
                return;
            }
            this.pluginJob = null;
            this.busy = '';
            this.pluginStatus = '';
            if (current?.state === 'done') this.notice = current.message || 'Cambio aplicado.';
            else if (current) this.error = current.message || 'No se pudo completar.';
            await this.load(true);
        };
        this._pluginTimer = setTimeout(tick, 800);
    }

    /** «Permitir» asks Core, which asks in a Windows dialog; «Bloquear» needs no dialog. */
    async _pluginAction(name, action) {
        if (this.busy || this.pluginJob) return;
        const enable = action === 'enable';
        this.busy = 'plugin';
        this.pluginStatus = enable ? PLUGIN_ENABLE_WAIT : 'Bloqueando el plugin…';
        this.error = '';
        this.notice = '';
        this.render();
        try {
            const response = await fetch(`${PLUGIN_API}/${encodeURIComponent(name)}/${enable ? 'enable' : 'disable'}`, {
                method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: '{}',
            });
            let data = null;
            try { data = await response.json(); } catch {}
            if (!response.ok) throw new Error(data?.error?.message || 'No se pudo cambiar el plugin.');
            this.busy = '';
            this.pluginStatus = '';
            if (data?.job) { this._watchPluginJob(data.job); return; }
            this.notice = data?.message || 'Sin cambios.';
        } catch (error) {
            this.busy = '';
            this.pluginStatus = '';
            this.error = errorText(error);
        }
        this.render();
    }

    _pluginsPanel() {
        const disabled = this.busy || this.loading || this.pluginJob ? 'disabled' : '';
        const rows = this.plugins.map((card) => {
            const state = card.outside ? 'outside' : card.allowed ? 'allow' : 'deny';
            const label = card.outside ? 'Activo fuera de IRIS' : card.allowed ? 'Permitido' : 'Bloqueado';
            const hooks = card.provides.hooks.length + card.provides.middleware.length;
            const tools = card.provides.tools.length;
            const missing = card.env_missing.length;
            const detail = [
                tools ? `${tools} ${tools === 1 ? 'herramienta' : 'herramientas'}` : 'sin herramientas declaradas',
                hooks ? `${hooks} ${hooks === 1 ? 'función automática' : 'funciones automáticas'} que Permisos no limita` : '',
                missing ? `${missing === 1 ? 'le falta 1 clave' : `le faltan ${missing} claves`} (Iris Store)` : '',
            ].filter(Boolean).join(' · ');
            return `
                <article class="cap-plugin-row" data-state="${state}">
                    <div><strong>${escapeHtml(card.title)}</strong><small>${escapeHtml(label)} · ${escapeHtml(detail)}</small></div>
                    <div class="cap-mode-switch" role="group" aria-label="Plugin ${escapeHtml(card.title)}">
                        <button type="button" data-engine-plugin="${escapeHtml(card.name)}" data-plugin-action="disable"
                            class="${card.allowed ? '' : 'active'}" aria-pressed="${card.allowed ? 'false' : 'true'}" ${disabled}>Bloquear</button>
                        <button type="button" data-engine-plugin="${escapeHtml(card.name)}" data-plugin-action="enable"
                            class="${card.allowed ? 'active' : ''}" aria-pressed="${card.allowed ? 'true' : 'false'}" ${disabled}>Permitir</button>
                    </div>
                </article>`;
        }).join('');
        return `
            <section class="cap-plugins-panel">
                <header><div><span>Plugins del motor de IA</span><small>Se instalan desde Iris Store</small></div><strong>${this._known(`${this.plugins.filter(card => card.allowed).length}/${this.plugins.length}`, UNKNOWN_COUNT)}</strong></header>
                <p class="cap-plugin-note">${escapeHtml(PLUGIN_NOTE)}</p>
                <div>${rows || `<p class="cap-empty">${this._known('No hay plugins instalados. Están en Iris Store › Plugins del motor de IA.')}</p>`}</div>
            </section>`;
    }

    async _mutate(path, payload, busy) {
        if (this.busy) return null;
        this.busy = busy;
        this.error = '';
        this.notice = '';
        this.render();
        try {
            const response = await fetch(path, {
                method: 'POST',
                cache: 'no-store',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const result = await this._json(response, 'Permisos');
            this.notice = result.message || 'Cambio aplicado.';
            if (result.policy && this._snapshot) {
                const previous = new Map((this._snapshot.policy?.capabilities || []).map(row => [row.id, row]));
                this._snapshot = { ...this._snapshot, policy: { ...result.policy,
                    capabilities: result.policy.capabilities.map(row => ({ ...previous.get(row.id), ...row })),
                } };
                this.state = normalizeCapabilitySnapshot(this._snapshot);
                this.loadedAt = Date.now();
            } else {
                await this.load(true);
            }
            return result;
        } catch (error) {
            this.error = errorText(error);
            return null;
        } finally {
            this.busy = '';
            this.render();
        }
    }

    async _onClick(event) {
        const plugin = event.target?.closest?.('[data-engine-plugin]');
        if (plugin && !plugin.disabled) {
            const card = this.plugins.find(row => row.name === plugin.dataset.enginePlugin);
            const action = plugin.dataset.pluginAction;
            if (!card || (action === 'enable') === card.allowed) return;
            await this._pluginAction(card.name, action);
            return;
        }
        const sectionButton = event.target?.closest?.('[data-permit-section]');
        if (sectionButton && !sectionButton.disabled) {
            const group = groupCapabilities(this.state.capabilities).find(row => row.id === sectionButton.dataset.permitSection);
            const changes = group ? group.items.filter(row => row.mode !== 'allow' && row.modes.includes('allow')) : [];
            if (!group || this.busy || !changes.length) return;
            if (!await irisConfirm({ title: `Permitir ${group.label}`, icon: 'shield',
                message: `Se permitirá: ${changes.map(row => row.label).join(', ')}. No cambia otras secciones, y el motor de IA sigue pidiendo permiso para lo que marca como peligroso.`,
                question: '¿Permitir estas capacidades?', confirmLabel: 'Permitir sección',
            })) return;
            await this._mutate('/api/capability-center/section', { section: group.id, mode: 'allow', confirm: true }, `section:${group.id}`);
            return;
        }
        const forget = event.target?.closest?.('[data-forget-action]');
        if (forget && !forget.disabled) {
            await this._mutate('/api/capability-center/action-grant/remove', { id: forget.dataset.forgetAction, confirm: true }, 'forget-action');
            return;
        }
        const refresh = event.target?.closest?.('[data-cap-action="refresh"]');
        if (refresh && !refresh.disabled) {
            await this.load(true);
            return;
        }
        const mode = event.target?.closest?.('[data-capability-mode]');
        if (mode && !mode.disabled) {
            const capability = mode.dataset.capabilityId || '';
            const nextMode = mode.dataset.capabilityMode || '';
            const row = this.state.capabilities.find((item) => item.id === capability);
            if (!row || row.mode === nextMode || !row.modes.includes(nextMode)) return;
            const modeLabel = PERMISSION_MODES[nextMode]?.label || nextMode;
            const everywhere = row.enforcement === 'engine' || row.enforcement === 'both'
                ? ' Se aplica también a las automatizaciones, las tareas programadas y Telegram de este equipo.' : '';
            if (!await irisConfirm({
                title: `${row.label}: ${modeLabel}`, icon: 'shield',
                message: nextMode === 'allow'
                    ? `${row.allowNotice || `Permitir ${row.label} no activa sensores ni quita las confirmaciones del motor de IA.`}${everywhere}`
                    : `${row.label} pasará a «${modeLabel}».${everywhere}`,
                question: nextMode === 'allow' ? '¿Guardar esta política?' : '¿Deseas continuar?',
                confirmLabel: 'Guardar política', confirmIcon: 'check',
            })) return;
            await this._mutate('/api/capability-center/policy', {
                capability,
                mode: nextMode,
                confirm: true,
            }, `policy:${capability}`);
            return;
        }
        const preset = event.target?.closest?.('[data-capability-preset]');
        if (preset && !preset.disabled) {
            const name = preset.dataset.capabilityPreset || '';
            if (!await irisConfirm({
                title: 'Perfil de confianza', icon: 'shield',
                message: `El perfil «${PRESET_LABELS[name] || name}» reemplaza la política de todas las capacidades. Puedes revertirlo después.`,
                question: '¿Aplicarlo?', confirmLabel: 'Aplicar perfil', confirmIcon: 'check',
            })) return;
            await this._mutate('/api/capability-center/preset', { preset: name, confirm: true }, `preset:${name}`);
            return;
        }
        const tool = event.target?.closest?.('[data-hermes-tool]');
        if (tool && !tool.disabled) {
            const name = tool.dataset.hermesTool || '';
            const enabled = tool.dataset.toolEnabled !== 'true';
            if (!await irisConfirm({
                title: `${enabled ? 'Habilitar' : 'Deshabilitar'} herramienta`, icon: 'gear',
                message: `${enabled ? 'Se habilitará' : 'Se deshabilitará'} «${name}» en la consola del motor de IA.`,
                question: '¿Deseas continuar?', confirmLabel: enabled ? 'Habilitar' : 'Deshabilitar',
            })) return;
            await this._mutate('/api/capability-center/tool', { name, enabled, confirm: true }, `tool:${name}`);
            return;
        }
        const mcp = event.target?.closest?.('[data-mcp-test]');
        if (mcp && !mcp.disabled) {
            const name = mcp.dataset.mcpTest || '';
            const result = await this._mutate('/api/capability-center/probe', {
                action: 'mcp_test',
                value: name,
                confirm: true,
            }, `mcp:${name}`);
            if (result?.probe) this.probe = result.probe;
            this.render();
            return;
        }
        const audit = event.target?.closest?.('[data-cap-action="security-audit"]');
        if (audit && !audit.disabled) {
            if (!await irisConfirm({
                title: 'Auditoría de seguridad', icon: 'shield',
                message: 'El motor de IA consultará OSV.dev para revisar sus dependencias. Esta consulta sale a internet.',
                question: '¿Deseas continuar?', confirmLabel: 'Revisar dependencias',
            })) return;
            const result = await this._mutate('/api/capability-center/probe', {
                action: 'security_audit',
                value: '',
                confirm: true,
            }, 'security-audit');
            if (result?.probe) this.probe = result.probe;
            this.render();
            return;
        }
        const clear = event.target?.closest?.('[data-cap-action="clear-audit"]');
        if (clear && !clear.disabled) {
            if (!await irisConfirm({
                title: 'Borrar historial', icon: 'trash', tone: 'danger',
                message: 'Se borrará el historial local de decisiones de Permisos.',
                question: '¿Deseas continuar?', confirmLabel: 'Borrar', confirmIcon: 'trash',
            })) return;
            await this._mutate('/api/capability-center/audit/clear', { confirm: true }, 'clear-audit');
        }
    }

    async _onSubmit(event) {
        const form = event.target?.closest?.('[data-approval-lab]');
        if (!form) return;
        event.preventDefault();
        const command = form.querySelector('input')?.value?.trim() || '';
        if (!command) return;
        const result = await this._mutate('/api/capability-center/probe', {
            action: 'approval_test',
            value: command,
            confirm: true,
        }, 'approval-test');
        if (result?.probe) this.probe = result.probe;
        this.render();
    }

    _permissionCard(item) {
        // Who applies it, never a count of engine tools: «Bloquear» holds whatever the CLI lists.
        const who = ENFORCEMENT_LABELS[item.enforcement] || ENFORCEMENT_LABELS.iris;
        const runtime = `<span class="cap-runtime ${who.tone}" title="${escapeHtml(who.title)}">${escapeHtml(who.label)}</span>`;
        // Only the choices this permission really has; an informative one has none.
        const modes = item.modes.length ? `
                <div class="cap-mode-switch" role="group" aria-label="Política para ${escapeHtml(item.label)}">
                    ${item.modes.map(mode => `
                        <button type="button" data-capability-id="${escapeHtml(item.id)}" data-capability-mode="${mode}"
                            class="${item.mode === mode ? 'active' : ''}" aria-pressed="${item.mode === mode ? 'true' : 'false'}"
                            ${this.busy || this.loading ? 'disabled' : ''}>${PERMISSION_MODES[mode].label}</button>
                    `).join('')}
                </div>` : '<div class="cap-mode-switch cap-mode-info"><small>Lo decide el motor de IA</small></div>';
        return `
            <article class="cap-permission-card" data-mode="${escapeHtml(item.mode)}" data-risk="${escapeHtml(item.risk)}">
                <div class="cap-permission-copy">
                    <div><strong>${escapeHtml(item.label)}</strong>${runtime}</div>
                    <p>${escapeHtml(item.description)}</p>
                    <small>${escapeHtml(item.note)}</small>
                </div>${modes}
            </article>
        `;
    }

    _toolCard(tool) {
        return `
            <article class="cap-tool-row" data-state="${tool.enabled ? 'enabled' : 'disabled'}">
                <span class="cap-tool-led"></span>
                <div><strong>${escapeHtml(tool.name)}</strong><small>${escapeHtml(tool.description)}</small></div>
                <em>${escapeHtml(tool.source)}</em>
                <button type="button" data-hermes-tool="${escapeHtml(tool.name)}" data-tool-enabled="${tool.enabled ? 'true' : 'false'}"
                    aria-label="${tool.enabled ? 'Deshabilitar' : 'Habilitar'} ${escapeHtml(tool.name)} en la consola del motor de IA"
                    ${this.busy || this.loading ? 'disabled' : ''}>${tool.enabled ? 'SÍ' : 'NO'}</button>
            </article>
        `;
    }

    render() {
        if (!this.root) return;
        const scrolls = [];
        for (let node = this.root; node; node = node.parentElement) scrolls.push([node, node.scrollTop, node.scrollLeft]);
        const innerScrolls = [...(this.root.querySelectorAll?.('[class]') || [])]
            .filter(node => node.scrollTop || node.scrollLeft).map(node => ({ className: node.className, top: node.scrollTop, left: node.scrollLeft }));
        const active = globalThis.document?.activeElement;
        if (active && this.root.contains?.(active)) {
            const attrs = ['id', 'data-capability-id', 'data-capability-mode', 'data-permit-section', 'data-cap-action', 'data-forget-action', 'data-hermes-tool', 'data-mcp-test', 'data-engine-plugin', 'data-plugin-action'];
            this._focusRestore = { tag: active.tagName, attrs: attrs.map(name => [name, active.getAttribute(name)]).filter(([, value]) => value !== null) };
        }
        const { counts, hermes, guards, tools, toolSummary, mcp, audit } = this.state;
        const groups = groupCapabilities(this.state.capabilities);
        const known = Boolean(this.loadedAt);
        const count = (value) => this._known(value, UNKNOWN_COUNT);
        const hermesState = !known
            ? { key: 'unknown', label: this._known('', { loading: 'CARGANDO', failed: 'SIN DATOS' }), detail: this._known('', { loading: 'Comprobando el motor de IA…', failed: 'No se pudo comprobar' }) }
            : hermes.reachable
            ? { key: 'online', label: 'EN MARCHA', detail: hermes.version }
            : hermes.installed && hermes.tools_available
                ? { key: 'ready', label: 'LISTO', detail: `${hermes.version || 'Motor de IA instalado'} · detenido` }
                : hermes.installed
                    ? { key: 'limited', label: 'LIMITADO', detail: hermes.version || 'Consola detectada' }
                    : { key: 'missing', label: 'NO INSTALADO', detail: 'Motor de IA no detectado' };
        const status = this.loading || (!known && !this.error)
            ? (known ? 'Sincronizando permisos...' : 'Cargando tus permisos…')
            : this.error || this.pluginStatus || this.notice || 'Lo marcado «Motor de IA» se aplica en todo el motor de este equipo: chat de Iris, tareas en segundo plano, automatizaciones, tareas programadas y Telegram.';
        const probe = this.probe ? `
            <div class="cap-probe-result" role="status" aria-live="polite" data-verdict="${escapeHtml(this.probe.verdict || (this.probe.success ? 'allow' : 'deny'))}">
                <strong>${escapeHtml(this.probe.verdict || (this.probe.success ? 'Completado' : 'Error'))}</strong>
                <p>${escapeHtml(this.probe.detail || this.probe.message || 'Sin detalle adicional.')}</p>
                ${this.probe.rule ? `<small>Regla: ${escapeHtml(this.probe.rule)}</small>` : ''}
            </div>
        ` : '';
        this.root.innerHTML = `
            <div class="capability-center" data-loading="${this.loading ? 'true' : 'false'}">
                <section class="cap-hero">
                    <div class="cap-hero-mark" aria-hidden="true"><span></span><i></i><b></b></div>
                    <div class="cap-hero-copy">
                        <span>PERMISOS LOCALES · IRIS Y MOTOR DE IA</span>
                        <h2>Permisos</h2>
                        <p>Decide qué puede proponer o iniciar IRIS y comprueba los permisos de su motor de IA.</p>
                    </div>
                    <div class="cap-hero-state" data-state="${hermesState.key}">
                        <small>MOTOR DE IA</small><strong>${hermesState.label}</strong>
                        <span>${escapeHtml(hermesState.detail)}</span>
                    </div>
                </section>
                <section class="cap-metrics" aria-label="Resumen de permisos">
                    <article data-tone="deny"><span>Bloqueadas</span><strong>${count(counts.deny)}</strong></article>
                    <article data-tone="ask"><span>Preguntan</span><strong>${count(counts.ask)}</strong></article>
                    <article data-tone="allow"><span>Permitidas</span><strong>${count(counts.allow)}</strong></article>
                    <article data-tone="tools"><span>Herramientas de IA</span><strong>${count(`${toolSummary.enabled}/${toolSummary.total}`)}</strong></article>
                </section>
                <div class="cap-status ${this.error ? 'error' : ''}" role="status" aria-live="polite"><span></span>${escapeHtml(status)}<button type="button" data-cap-action="refresh" ${this.loading || this.busy ? 'disabled' : ''}>Sincronizar</button></div>
                ${this.state.notice ? `<p class="cap-recovery">${osIconSvg('shield', { className: 'cap-section-icon' })}<span>${escapeHtml(this.state.notice)}</span></p>` : ''}
                <section class="cap-presets">
                    <div><strong>Perfiles de confianza</strong><small>Reemplazan la política completa y pueden revertirse.</small></div>
                    <div>${this.state.presets.map((name) => `<button type="button" data-capability-preset="${escapeHtml(name)}" ${this.busy || this.loading ? 'disabled' : ''}>${escapeHtml(PRESET_LABELS[name] || name)}</button>`).join('')}</div>
                </section>
                <div class="cap-grid">
                    <main class="cap-policy-plane">
                        ${groups.map((group) => `
                            <section class="cap-group">
                                <header><span>${escapeHtml(group.label)}</span><small>${group.items.length} capacidades</small><button type="button" data-permit-section="${escapeHtml(group.id)}" aria-disabled="${group.items.every(row => row.mode === 'allow' || !row.modes.includes('allow'))}" ${this.busy || this.loading ? 'disabled' : ''}>${osIconSvg('shield', { className: 'cap-section-icon' })} Permitir sección</button></header>
                                <div>${group.items.map((item) => this._permissionCard(item)).join('')}</div>
                            </section>
                        `).join('') || `<div class="cap-empty">${this._known('No hay permisos que mostrar.', { loading: 'Cargando tus permisos…', failed: 'No se pudieron cargar tus permisos. Pulsa «Sincronizar» para volver a intentarlo.' })}</div>`}
                    </main>
                    <aside class="cap-enforcement-plane">
                        ${this._pluginsPanel()}
                        <section class="cap-guard-stack">
                            <header><span>Protecciones del motor de IA</span><strong>PROPIAS</strong></header>
                            <article><i data-state="${guards.approvals?.available ? 'on' : 'off'}"></i><div><strong>Confirmaciones</strong><small>${escapeHtml(guards.approvals?.detail || this._known('No detectado'))}</small></div></article>
                            <article><i data-state="${guards.egress?.enabled ? 'on' : 'off'}"></i><div><strong>Cortafuegos de salida</strong><small>${this._known(`${guards.egress?.enabled ? 'Activo' : 'Desactivado por defecto'} · ${escapeHtml(guards.egress?.process || 'unknown')}`)}</small></div></article>
                            <article><i data-state="${guards.security_audit?.available ? 'standby' : 'off'}"></i><div><strong>Revisión de dependencias</strong><small>${escapeHtml(guards.security_audit?.detail || this._known('No disponible'))}</small></div><button type="button" data-cap-action="security-audit" ${!guards.security_audit?.available || this.busy || this.loading ? 'disabled' : ''}>Ejecutar</button></article>
                        </section>
                        <section class="cap-tools-panel">
                            <header><div><span>Herramientas · consola</span><small>Según el motor de IA, para su consola</small></div><strong>${count(`${toolSummary.enabled} activas`)}</strong></header>
                            <div class="cap-tool-list">${tools.map((tool) => this._toolCard(tool)).join('') || `<div class="cap-empty">${this._known('El motor de IA no entregó su lista de herramientas.')}</div>`}</div>
                        </section>
                        <section class="cap-mcp-panel">
                            <header><span>MCP configurados</span><strong>${count(`${mcp.enabledCount}/${mcp.installedCount}`)}</strong></header>
                            <div>${mcp.installed.map((item) => `
                                <article><div><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(item.transport || 'managed')} · ${escapeHtml(item.auth || 'unknown')}</small></div><button type="button" data-mcp-test="${escapeHtml(item.name)}" aria-label="Probar conexión MCP ${escapeHtml(item.name)}" ${this.busy || this.loading ? 'disabled' : ''}>Probar</button></article>
                            `).join('') || `<p>${this._known(mcp.available ? 'Sin servidores MCP configurados.' : 'No se pudo consultar el inventario MCP.')}</p>`}</div>
                        </section>
                    </aside>
                </div>
                <section class="cap-decision-lab">
                    <div class="cap-lab-copy"><span>PRUEBA SEGURA</span><strong>Prueba un comando sin ejecutarlo</strong><p>Usa la protección real del motor de IA y muestra si lo permite, lo pregunta o lo bloquea.</p></div>
                    <form data-approval-lab><input type="text" maxlength="320" placeholder="git status --short" aria-label="Comando para evaluar sin ejecutarlo" autocomplete="off"><button type="submit" ${this.busy || this.loading ? 'disabled' : ''}>Evaluar</button></form>
                    ${probe}
                </section>
                <section class="cap-audit-panel cap-remembered">
                    <header><div><span>Permisos recordados</span><small>Solo la operación y el alcance que aprobaste.</small></div></header>
                    <div>${this.state.actionGrants.map(row => `<article><strong>${escapeHtml(row.app)}</strong><span>${escapeHtml(row.label || row.action)}</span><button type="button" data-forget-action="${escapeHtml(row.id)}" ${this.busy ? 'disabled' : ''}>Volver a preguntar</button></article>`).join('') || `<p class="cap-empty">${this._known('No hay operaciones recordadas.')}</p>`}</div>
                </section>
                <section class="cap-audit-panel">
                    <header><div><span>Registro de decisiones</span><small>Se guarda en este equipo, sin tus mensajes, comandos ni claves.</small></div><button type="button" data-cap-action="clear-audit" ${!audit.length || this.busy || this.loading ? 'disabled' : ''}>Limpiar</button></header>
                    <div>${audit.slice(0, 24).map((item) => `
                        <article><time>${escapeHtml(timeLabel(item.at))}</time><strong>${escapeHtml(item.kind)}</strong><span>${escapeHtml(item.capability || item.verdict)}</span><p>${escapeHtml(item.detail)}</p></article>
                    `).join('') || `<p class="cap-empty">${this._known('Aún no hay decisiones registradas.')}</p>`}</div>
                </section>
                <footer class="cap-invariants"><span>NO ACTIVA SENSORES</span><span>NO GUARDA SECRETOS</span><span>NO QUITA LAS CONFIRMACIONES DEL MOTOR</span><span>ADMINISTRACIÓN SOLO LOCAL</span></footer>
            </div>
        `;
        for (const [node, top, left] of scrolls) { node.scrollTop = top; node.scrollLeft = left; }
        for (const saved of innerScrolls) {
            const node = [...(this.root.querySelectorAll?.('[class]') || [])].find(node => node.className === saved.className);
            if (node) { node.scrollTop = saved.top; node.scrollLeft = saved.left; }
        }
        if (!this.busy && !this.loading && this._focusRestore) {
            const saved = this._focusRestore;
            const node = [...(this.root.querySelectorAll?.('button,input,select') || [])].find(node =>
                node.tagName === saved.tag && saved.attrs.every(([name, value]) => node.getAttribute(name) === value));
            if (node && !node.disabled && (!globalThis.document?.activeElement || globalThis.document.activeElement === document.body || this.root.contains?.(document.activeElement))) node.focus?.({ preventScroll: true });
            this._focusRestore = null;
        }
    }
}
