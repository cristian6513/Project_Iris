/**
 * What IRIS OS shows when IRIS cannot answer: one notice in the chat, above the message box, and
 * the same one on the home. Three different things, never mixed:
 *  - No AI is ready (Core's /api/ai-readiness): «Configura tu IA» opens that step of the setup.
 *  - The AI engine ended by itself (core/engine_supervisor.py): Core restarts it; when it cannot,
 *    the notice offers «Reiniciar motor».
 *  - The AI service fails and the engine is trying again (core/ai_retries.py): only while that reply
 *    lasts, and it leaves as soon as Iris moves on.
 *
 * Nothing here sends the person's message again: a reply cut by the engine may already have done
 * something, and the chat has «Recuperar conversación» for the conversation it leaves on hold.
 */

const STATES = new Set(['off', 'ready', 'starting', 'restarting', 'failed', 'setup', 'unresponsive']);
const NEEDS_PERSON = new Set(['failed', 'setup', 'unresponsive']);
const BACK = 'El motor de IA ya funciona otra vez.';
const BACK_MS = 8000;
const AI_CHECK_MS = 20_000;  // while the AI is not ready: the notice leaves by itself once it is
const NOT_CONFIGURED = new Set(['missing_provider', 'missing_api_key', 'missing_oauth']);
const FALLBACK = {
    starting: 'El motor de IA está arrancando.',
    restarting: 'Estoy reiniciando el motor de IA…',
    failed: 'El motor de IA no está funcionando. Pulsa «Reiniciar motor».',
    setup: 'El motor de IA necesita que revises Configuración.',
    unresponsive: 'El motor de IA no responde.',
};

/** Core's ``engine_state`` payload with only what the interface uses. */
export function normalizeEngine(payload) {
    const state = STATES.has(payload?.state) ? payload.state : 'off';
    const message = String(payload?.message ?? '').replace(/\s+/g, ' ').trim().slice(0, 500);
    return { state, message: message || FALLBACK[state] || '' };
}

/** Core's answer about the chosen AI: what keeps it from talking, or null when nothing does (or nobody knows). */
export function normalizeAi(payload) {
    if (payload?.ready !== false) return null;
    return { code: String(payload.code ?? '').slice(0, 60),
        message: String(payload.message ?? '').replace(/\s+/g, ' ').trim().slice(0, 500) };
}

/** The notice for a state, or null when there is nothing to tell. The AI comes first: without it, restarting fixes nothing. */
export function engineNotice(engine, ai = null) {
    if (ai) {
        const configured = !NOT_CONFIGURED.has(ai.code);
        const chosen = configured || ai.code !== 'missing_provider';
        return { tone: 'ai', canRestart: false,
            title: configured ? 'Tu IA no está disponible' : chosen ? 'Tu IA no está conectada' : 'Falta un paso: elige tu IA',
            text: (chosen && ai.message) || 'IRIS necesita una IA para pensar y responderte. Elige una, conéctala y ya podrás hablar con ella.',
            configure: configured ? 'Revisar tu IA' : 'Configura tu IA' };
    }
    const { state, message } = normalizeEngine(engine);
    if (state === 'off' || state === 'ready') return null;
    return { tone: NEEDS_PERSON.has(state) ? 'failed' : 'busy', text: message, canRestart: NEEDS_PERSON.has(state) };
}

/** Whether the engine came back from something the person was told about. */
export function engineIsBack(before, now) {
    return now?.state === 'ready' && (before?.state === 'restarting' || NEEDS_PERSON.has(before?.state));
}

/** Core's answer to «Reiniciar motor» when it did not accept it, as one sentence with a next step. */
export function restartRefusal(status, body = {}) {
    // Core accepts it only from this PC; a paired phone can read why.
    if (status === 403) return 'Solo se puede reiniciar desde el PC donde está IRIS. Ábrelo allí y pulsa «Reiniciar motor».';
    const message = typeof body?.message === 'string' ? body.message.trim().slice(0, 500) : '';
    return message || 'No pude reiniciar el motor de IA. Vuelve a intentarlo en unos segundos.';
}

export class EngineStatus {
    constructor({
        doc = globalThis.document,
        request = () => fetch('/api/engine/restart', { method: 'POST' }),
        readiness = () => fetch('/api/ai-readiness', { cache: 'no-store' }),
        onConfigure = null,     // opens the AI step of the setup; false when it could not
        later = (work, ms) => setTimeout(work, ms),
        cancel = (timer) => clearTimeout(timer),
        onChange = () => {},
    } = {}) {
        Object.assign(this, { doc, request, readiness, onConfigure, later, cancel, onChange });
        this.engine = normalizeEngine();
        this.ai = null;         // what keeps the chosen AI from talking
        this.checkingAi = false;
        this.aiTimer = null;
        this.problem = '';      // why the button did nothing
        this.asking = false;    // the button was pressed and Core has not answered yet
        this.back = false;      // «ya funciona otra vez» is on screen for a moment
        this.timer = null;
        this.retrying = null;   // { turn, text }: the AI service failed in that reply and is asked again
        this.places = [];
    }

    /** Show the notice inside ``host`` too, in front of ``before`` when given. */
    mount(host, before = null) {
        if (!host) return;
        const node = this.doc.createElement('div');
        node.className = 'engine-notice';
        node.setAttribute('role', 'status');
        node.setAttribute('aria-live', 'polite');
        const dot = this.doc.createElement('span');
        dot.className = 'engine-notice-dot';
        dot.setAttribute('aria-hidden', 'true');
        const title = this.doc.createElement('strong');
        title.className = 'engine-notice-title';
        const text = this.doc.createElement('span');
        text.className = 'engine-notice-text';
        const button = this.doc.createElement('button');
        button.type = 'button';
        button.className = 'engine-notice-restart';
        button.addEventListener('click', () => { if (this.ai) this.configure(); else void this.restart(); });
        node.append(dot, title, text, button);
        if (before && before.parentNode === host) host.insertBefore(node, before);
        else host.append(node);
        this.places.push({ node, title, text, button });
        this._render();
    }

    /** Core's ``hello.engine`` and every ``engine_state`` event. */
    update(payload) {
        const before = this.engine;
        const now = normalizeEngine(payload);
        const changed = now.state !== before.state;
        this.engine = now;
        if (changed || now.message !== before.message) this.problem = '';
        if (engineIsBack(before, now)) this._sayItIsBack();
        else if (changed) this._forgetBack();
        this._render();
        if (changed) this._tell();
    }

    /** Core's ``ai_retry``: said once for each reply, however many times the engine tries. */
    retry(payload = {}) {
        const text = String(payload.message ?? '').replace(/\s+/g, ' ').trim().slice(0, 500);
        if (!text) return;
        this.retrying = { turn: payload.turn, text };
        this._render();
    }

    /** That reply moved on (a tool, her answer) or ended: with a turn, only if it is that one. */
    retryOver(turn = this.retrying?.turn) {
        if (!this.retrying || this.retrying.turn !== turn) return;
        this.retrying = null;
        this._render();
    }

    /** The label at the top of the home follows: «ai» while the chosen AI cannot talk. */
    _tell() {
        this.onChange(this.ai ? { ...this.engine, state: 'ai' } : this.engine);
    }

    /** Ask Core whether the chosen AI can talk. While it cannot, it is asked again. */
    async checkAi() {
        if (this.checkingAi) return;
        this.checkingAi = true;
        if (this.aiTimer !== null) this.cancel(this.aiTimer);
        this.aiTimer = null;
        try {
            const response = await this.readiness();
            const ai = response.ok ? normalizeAi(await response.json()) : null;
            if (ai?.code !== this.ai?.code) this.problem = '';
            const changed = !ai !== !this.ai;
            this.ai = ai;
            if (changed) this._tell();
        } catch { /* IRIS is not answering: another notice says so, and this one stays as it was. */ }
        this.checkingAi = false;
        if (this.ai) this.aiTimer = this.later(() => { void this.checkAi(); }, AI_CHECK_MS);
        this._render();
    }

    configure() {
        this.problem = this.onConfigure?.() ? '' : 'No pude abrir Configuración. Cierra IRIS, vuelve a abrirla e inténtalo de nuevo.';
        this._render();
    }

    async restart() {
        if (this.asking) return;
        this.asking = true;
        this.problem = '';
        this._render();
        try {
            const response = await this.request();
            const body = await response.json().catch(() => ({}));
            if (response.ok) this.update(body);
            else this.problem = restartRefusal(response.status, body);
        } catch {
            this.problem = 'No pude conectar con IRIS. Ciérrala, vuelve a abrirla e inténtalo de nuevo.';
        } finally {
            this.asking = false;
            this._render();
        }
    }

    _sayItIsBack() {
        this._forgetBack();
        this.back = true;
        this.timer = this.later(() => { this._forgetBack(); this._render(); }, BACK_MS);
    }

    _forgetBack() {
        if (this.timer !== null) this.cancel(this.timer);
        this.timer = null;
        this.back = false;
    }

    _render() {
        const notice = engineNotice(this.engine, this.ai)
            || (this.retrying && { tone: 'busy', text: this.retrying.text, canRestart: false })
            || (this.back ? { tone: 'ready', text: BACK, canRestart: false } : null);
        for (const { node, title, text, button } of this.places) {
            node.hidden = !notice;
            title.hidden = !notice?.title;
            if (title.textContent !== (notice?.title || '')) title.textContent = notice?.title || '';
            if (!notice) { text.textContent = ''; button.hidden = true; continue; }
            node.dataset.tone = notice.tone;
            const said = this.problem || notice.text;
            if (text.textContent !== said) text.textContent = said;
            button.hidden = notice.configure ? !this.onConfigure : !notice.canRestart;
            button.disabled = !notice.configure && this.asking;
            button.textContent = notice.configure || (this.asking ? 'Reiniciando…' : 'Reiniciar motor');
        }
    }
}
