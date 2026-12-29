import { irisConfirm } from './iris_dialog.js?v=10';

const ICONS = new Set(['player', 'desktop']);
const clean = (value, limit) => String(value ?? '').replace(/\s+/g, ' ').trim().slice(0, limit);

/**
 * IRIS OS' dialog for a desktop action Iris asked for (core.desktop_actions): a media key, the
 * list of open windows, or minimizing, restoring, focusing or closing one window. Core writes
 * every word of it; the model only chose to ask. One dialog at a time, one answer per request,
 * and nothing is sent once Core cancelled it (a new message, a permission change, the timeout).
 */
export class DesktopActionRequests {
    constructor({ send, confirm = irisConfirm, doc = globalThis.document } = {}) {
        Object.assign(this, { send, confirm, doc });
        this.active = null;
        this.seen = new Set();
        doc?.defaultView?.addEventListener?.('pagehide', () => this.cancel());
    }

    cancel(id = '') {
        if (!id || this.active?.id === id) this.active?.controller.abort();
    }

    async handle(request) {
        const id = clean(request?.request_id, 96);
        const title = clean(request?.title, 120);
        const message = clean(request?.message, 900);
        if (!id || !title || !message || this.seen.has(id)) return;
        this.seen.add(id);
        if (this.seen.size > 128) this.seen.delete(this.seen.values().next().value);
        this.cancel();
        const state = { id, controller: new AbortController() };
        this.active = state;
        const { signal } = state.controller;
        const timeout = setTimeout(() => state.controller.abort(),
            Math.min(120000, Math.max(1000, Number(request.timeout_s || 60) * 1000)));
        const reply = confirmed => {
            if (!signal.aborted && this.active === state) this.send({ request_id: id, confirmed });
        };
        try {
            const confirmed = await this.confirm({
                title, message, icon: ICONS.has(request.icon) ? request.icon : 'permissions',
                tone: request.tone === 'danger' ? 'danger' : 'default',
                confirmLabel: clean(request.confirm_label, 40) || 'Permitir una vez',
                cancelLabel: clean(request.cancel_label, 40) || 'No',
                signal,
            });
            reply(confirmed === true);
        } catch {
            reply(false);
        } finally {
            clearTimeout(timeout);
            if (this.active === state) this.active = null;
        }
    }
}

/** The chat line after Iris acted on the desktop: Core's words, never the model's. */
export function desktopActionNotice(payload) {
    return clean(payload?.text, 400);
}
