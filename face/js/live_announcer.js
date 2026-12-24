/**
 * The one voice of an IRIS window for screen readers (Narrador, NVDA).
 *
 * A reply shows in several places at once: the chat, the subtitles, Companion's bubble. If each
 * of them were a live region the same sentence would be read two or three times, so none is:
 * they stay readable, and what must be heard on its own goes through this single hidden region.
 *
 * - A finished reply is said once. The person's own message and the restored history are not.
 * - Room and Companion can be open together. Core names the window in use in every reply
 *   (`announce_surface_id`, the same choice it makes for her voice) and only that one speaks.
 * - Narrador reads the whole region when it changes, so the region holds one message at a
 *   time and later ones wait their turn.
 */

const GAP_MS = 900;       // between two messages, so the second does not replace an unread first
const CLEAR_MS = 9000;    // then the text goes: it is a copy of what is already on the page
const REPEAT_MS = 2500;   // the same notice shown in the chat and over the avatar counts once
const WAITING_MS = 1500;  // a quick reply needs no «está pensando»

const HIDDEN_STYLE = 'position:absolute;width:1px;height:1px;margin:-1px;padding:0;border:0;'
    + 'overflow:hidden;clip-path:inset(50%);white-space:nowrap;pointer-events:none;';

const LOOPBACK = new Set(['127.0.0.1', 'localhost', '[::1]', '::1', 'tauri.localhost', '']);

/** Without the Markdown marks, which are read out loud one by one («asterisco, asterisco, Pasear»). */
export function spokenText(value) {
    return String(value ?? '')
        .replace(/^[ \t]*```.*$/gm, '')
        .replace(/!?\[([^\]\n]*)\]\([^)\s]*\)/g, '$1')
        .replace(/^[ \t]*(?:#{1,6}|>|[-*+])[ \t]+/gm, '')
        .replace(/(\*\*|__)(?=\S)(.+?)\1/g, '$2')
        .replace(/(^|[^\w*])\*(?=\S)([^*\n]+?)\*(?![\w*])/gm, '$1$2')
        .replace(/`([^`\n]+)`/g, '$1')
        .replace(/\n{3,}/g, '\n\n')
        .trim();
}

export class LiveAnnouncer {
    constructor({
        documentLike = globalThis.document,
        name = () => 'IRIS',
        hostname = globalThis.location?.hostname ?? '',
        setTimer = (fn, ms) => setTimeout(fn, ms),
        clearTimer = (id) => clearTimeout(id),
        now = () => Date.now(),
    } = {}) {
        this.document = documentLike;
        this.name = name;
        // A phone or another PC on the network is somebody else's screen reader: it always speaks.
        this.sameComputer = LOOPBACK.has(hostname);
        this.setTimer = setTimer;
        this.clearTimer = clearTimer;
        this.now = now;
        this.queue = [];
        this.recent = [];
        this.timer = null;
        this.clearing = null;
        this.waiting = null;
        this.progressSaid = null;
    }

    /** A finished reply of hers. `payload` is Core's `speech_start`. */
    reply(payload = {}, surfaceId = '') {
        this.settled();
        const chosen = payload?.announce_surface_id;
        if (this.sameComputer && chosen && surfaceId && chosen !== surfaceId) return false;
        const text = String(payload?.text ?? '').trim();
        return text ? this.announce(`${this.name()}: ${text}`) : false;
    }

    /** An error, a notice or the result of a command. */
    notice(text) {
        this.settled();
        return this.announce(text);
    }

    /** The person sent something: say she is thinking only if the reply takes a while. */
    awaitReply() {
        this.settled();
        this.progressSaid = new Set();
        this.waiting = this.setTimer(() => {
            this.waiting = null;
            this.announce(`${this.name()} está pensando…`);
        }, WAITING_MS);
    }

    /** What she is doing meanwhile («buscando en internet»), each thing once per turn. */
    progress(label) {
        const text = String(label ?? '').trim();
        if (!this.progressSaid || !text || this.progressSaid.has(text)) return false;
        this.progressSaid.add(text);
        this.cancelWaiting();
        return this.announce(`${this.name()} está ${text}…`);
    }

    /** The connection with Core was lost, or came back. The first one is just the page opening. */
    connection(connected) {
        const before = this.connected;
        if (connected || before) this.connected = connected;
        if (before === undefined || before === connected) return false;
        return this.notice(connected ? 'IRIS volvió a conectarse.' : 'IRIS se desconectó.');
    }

    /** The turn has something to show: nothing is being waited for any more. */
    settled() {
        this.cancelWaiting();
        this.progressSaid = null;
    }

    cancelWaiting() {
        if (this.waiting !== null) this.clearTimer(this.waiting);
        this.waiting = null;
    }

    announce(value) {
        const text = spokenText(value);
        if (!text) return false;
        const at = this.now();
        this.recent = this.recent.filter((entry) => at - entry.at < REPEAT_MS);
        if (this.recent.some((entry) => entry.text === text)) return false;
        this.recent.push({ text, at });
        this.queue.push(text);
        if (this.timer === null) this.next();
        return true;
    }

    next() {
        this.timer = null;
        const text = this.queue.shift();
        if (text === undefined) return;
        const region = this.ensureRegion();
        if (!region) { this.queue.length = 0; return; }
        const line = this.document.createElement('p');
        line.textContent = text;
        region.replaceChildren(line);
        if (this.clearing !== null) this.clearTimer(this.clearing);
        this.clearing = this.setTimer(() => { this.clearing = null; region.replaceChildren(); }, CLEAR_MS);
        this.timer = this.setTimer(() => this.next(), GAP_MS);
    }

    /** Created empty before the first message: a region that appears already filled is often not read. */
    ensureRegion() {
        if (this.region?.isConnected !== false && this.region) return this.region;
        const doc = this.document;
        if (!doc?.body || typeof doc.createElement !== 'function') return null;
        const region = doc.createElement('div');
        region.id = 'iris-live-announcer';
        region.setAttribute('role', 'status');
        region.setAttribute('aria-live', 'polite');
        region.setAttribute('aria-atomic', 'true');
        region.style.cssText = HIDDEN_STYLE;
        // Straight under <body>: a closed panel or an inert view would silence it.
        doc.body.appendChild(region);
        this.region = region;
        return region;
    }

    dispose() {
        for (const id of [this.timer, this.clearing, this.waiting]) if (id !== null) this.clearTimer(id);
        this.timer = this.clearing = this.waiting = null;
        this.queue.length = 0;
        this.region?.remove?.();
        this.region = null;
    }
}
