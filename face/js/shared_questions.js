/**
 * What the person says shows in every open window, once in each.
 *
 * Core sends each question to all of them (`user_message`), also to the one that wrote it and
 * already shows it. The `message_id` tells them apart: the window that writes chooses it.
 */

const KEPT = 200;

/** `crypto.randomUUID` only exists on this PC or over HTTPS, and a phone on the network has neither. */
export function newMessageId(source = globalThis.crypto) {
    if (typeof source?.randomUUID === 'function') return source.randomUUID();
    const bytes = new Uint8Array(16);
    if (typeof source?.getRandomValues === 'function') source.getRandomValues(bytes);
    else bytes.forEach((_, index) => { bytes[index] = Math.floor(Math.random() * 256); });
    return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export class SeenMessages {
    constructor() { this.ids = new Set(); }

    /** True the first time an id is seen; without one there is nothing to compare. */
    first(id) {
        if (typeof id !== 'string' || !id) return true;
        if (this.ids.has(id)) return false;
        this.ids.add(id);
        if (this.ids.size > KEPT) this.ids.delete(this.ids.values().next().value);
        return true;
    }
}
