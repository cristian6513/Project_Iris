import { irisConfirm } from './iris_dialog.js?v=10';

/**
 * «Trabajando en …» for the task Iris left running in the background
 * (core.background_tasks), with its own «Cancelar». This button stops the
 * background task only; «Detener» stops the current reply, never this.
 *
 * Under the title, the step the task is on («Usando la consola: …»), as Core
 * wrote it: redacted and clipped, and sent to windows on this PC only.
 *
 * An ``unresolved`` task is a start Core could not confirm and may no longer
 * ask about (asking could create the work). It keeps its place until the user
 * releases it here, in two steps, knowing it may still run in the AI engine.
 */

const ID = /^[0-9a-f]{32}$/;
// ``uncertain``: Core is still confirming with the AI engine that the task started.
// ``approval``: the task waits for the person to answer IRIS OS' approval dialog.
const STATES = new Set(['launching', 'uncertain', 'running', 'approval', 'stopping', 'unresolved']);
const STEP_CHARS = 90;
const clean = (value, limit) => String(value ?? '').replace(/\s+/g, ' ').trim().slice(0, limit);

/** Core's ``background_tasks`` payload, keeping only well-formed active tasks. */
export function normalizeBackgroundTasks(payload) {
    const rows = Array.isArray(payload?.tasks) ? payload.tasks : [];
    return rows.filter(row => ID.test(String(row?.id || '')) && STATES.has(row?.state)
        && typeof row?.title === 'string' && row.title.trim())
        .map(row => {
            const task = { id: row.id, title: row.title.trim().slice(0, 80), state: row.state };
            const step = typeof row.step === 'string' ? clean(row.step, STEP_CHARS) : '';
            return step ? { ...task, step } : task;
        });
}

export class BackgroundTaskBar {
    /** ``host``: where the bar lives; ``before``: the node it goes in front of (optional). */
    constructor({ host, before = null, doc = globalThis.document, onCancel = () => {}, onRelease = () => {} } = {}) {
        Object.assign(this, { host, before, doc, onCancel, onRelease });
        this.node = null;
        this.task = null;
        this.cancelling = new Set();
        this.confirming = null;  // the id whose release waits for the second click
    }

    update(payload) {
        const [task] = normalizeBackgroundTasks(payload);  // Core runs one at a time
        if (!task) {
            this.node?.remove();
            Object.assign(this, { node: null, task: null, confirming: null });
            this.cancelling.clear();
            return;
        }
        if (!this.node) this.node = this._build();
        if (this.confirming !== task.id || task.state !== 'unresolved') this.confirming = null;
        this.task = task;
        this._render();
        if (!this.node.parentNode && this.host) {
            if (this.before && this.before.parentNode === this.host) this.host.insertBefore(this.node, this.before);
            else this.host.append(this.node);
        }
    }

    _render() {
        const { id, title, state } = this.task;
        const unresolved = state === 'unresolved';
        const stopping = !unresolved && (state === 'stopping' || this.cancelling.has(id));
        this.node.dataset.taskId = id;
        this.node.dataset.state = stopping ? 'stopping' : state;
        this._step('');
        if (unresolved) {
            this.text.textContent = this.confirming === id
                ? `Si «${title}» empezó, puede seguir en el motor de IA. ¿Liberar para otras tareas?`
                : `Sin confirmar: «${title}» puede seguir en el motor de IA`;
            this.button.textContent = this.confirming === id ? 'Sí, liberar' : 'Liberar';
            this.button.disabled = false;
            this.button.setAttribute('aria-label', this.confirming === id
                ? `Confirmar: liberar «${title}» aunque pueda seguir en el motor de IA`
                : `Liberar «${title}», que no se pudo confirmar`);
            return;
        }
        if (stopping) this.text.textContent = `Cancelando: ${title}…`;
        else if (state === 'uncertain') this.text.textContent = `Comprobando si empezó: ${title}`;
        else if (state === 'approval') {
            this.text.textContent = `Esperando tu permiso: ${title}`;
            this._step('Responde el aviso de IRIS OS para seguir');
        } else {
            this.text.textContent = `Trabajando en: ${title}`;
            this._step(this.task.step || '');
        }
        this.button.textContent = 'Cancelar';
        this.button.disabled = stopping;
        this.button.setAttribute('aria-label', `Cancelar la tarea en segundo plano «${title}»`);
    }

    _step(text) {
        this.stepText.textContent = text;
        this.stepText.hidden = !text;
    }

    _click() {
        const task = this.task;
        if (!task || !ID.test(task.id)) return;
        if (task.state === 'unresolved') {
            if (this.confirming !== task.id) {
                this.confirming = task.id;  // first click: say what releasing means
            } else {
                this.confirming = null;
                this.button.disabled = true;
                this.onRelease(task.id);
                return;
            }
        } else {
            if (this.cancelling.has(task.id)) return;
            this.cancelling.add(task.id);
            this.onCancel(task.id);
        }
        this._render();
    }

    _build() {
        const node = this.doc.createElement('div');
        node.className = 'background-task-bar';
        node.setAttribute('role', 'status');
        node.setAttribute('aria-live', 'polite');
        const pulse = this.doc.createElement('span');
        pulse.className = 'background-task-pulse';
        pulse.setAttribute('aria-hidden', 'true');
        const copy = this.doc.createElement('span');
        copy.className = 'background-task-copy';
        this.text = this.doc.createElement('span');
        this.text.className = 'background-task-text';
        this.stepText = this.doc.createElement('span');
        this.stepText.className = 'background-task-step';
        this.stepText.hidden = true;
        copy.append(this.text, this.stepText);
        this.button = this.doc.createElement('button');
        this.button.type = 'button';
        this.button.className = 'background-task-cancel';
        this.button.addEventListener('click', () => this._click());
        node.append(pulse, copy, this.button);
        return node;
    }
}

/**
 * IRIS OS' dialog for an approval a background task waits for (Core's
 * ``background_approval_request``): what will run, «Permitir una vez» or «No».
 * Core writes every word except the command, which the AI engine sent redacted;
 * a shortened command is shown in full under «Ver el comando completo». One
 * answer per request, and nothing is sent once Core cancelled it (the run moved
 * on, the task ended, the timeout). Only windows on this PC receive it.
 */
export class BackgroundApprovalRequests {
    constructor({ send, confirm = irisConfirm, doc = globalThis.document } = {}) {
        Object.assign(this, { send, confirm });
        this.active = new Map();  // request id → AbortController
        this.seen = new Set();
        doc?.defaultView?.addEventListener?.('pagehide', () => this.cancel());
    }

    /** Close one dialog (Core's ``background_approval_cancel``), or all of them. */
    cancel(id = '') {
        for (const [key, controller] of this.active) if (!id || key === id) controller.abort();
    }

    async handle(request) {
        const id = clean(request?.request_id, 96);
        const title = clean(request?.title, 120);
        const message = clean(request?.message, 1400);
        if (!id || !title || !message || this.seen.has(id)) return;
        this.seen.add(id);
        if (this.seen.size > 128) this.seen.delete(this.seen.values().next().value);
        const controller = new AbortController();
        this.active.set(id, controller);
        const { signal } = controller;
        const timeout = setTimeout(() => controller.abort(),
            Math.min(300000, Math.max(1000, Number(request.timeout_s || 60) * 1000)));
        const reply = confirmed => {
            if (!signal.aborted && this.active.get(id) === controller) this.send({ request_id: id, confirmed });
        };
        // The full command, kept as written (line breaks included); never cut below Core's limit.
        const full = typeof request?.details?.text === 'string' ? request.details.text.slice(0, 4000) : '';
        try {
            const confirmed = await this.confirm({
                title, message, icon: 'permissions', tone: request.tone === 'default' ? 'default' : 'danger',
                confirmLabel: clean(request.confirm_label, 40) || 'Permitir una vez',
                cancelLabel: clean(request.cancel_label, 40) || 'No',
                ...(full ? { details: { label: clean(request.details.label, 60) || 'Ver el comando completo', text: full } } : {}),
                signal,
            });
            reply(confirmed === true);
        } catch {
            reply(false);
        } finally {
            clearTimeout(timeout);
            if (this.active.get(id) === controller) this.active.delete(id);
        }
    }
}
