/**
 * IRIS Subtitles — Speech Text Overlay
 * 
 * Displays IRIS's speech as text with golden highlight animation.
 */

export class SubtitleManager {
    constructor({ announcer = null } = {}) {
        this.container = document.getElementById('subtitle-text');
        this.hideTimeout = null;
        this.announcer = announcer;
        this._scrolledAt = -Infinity;
        this.container?.addEventListener('scroll', () => { this._scrolledAt = performance.now(); }, { passive: true });
    }

    /**
     * The overlay is a copy for the eyes. A notice shown here is also said to screen readers;
     * what they hear by another way (a reply) comes with `announce: false`.
     */
    show(text, _duration, { announce = true } = {}) {
        const safeText = String(text ?? '');
        if (announce) this.announcer?.notice(safeText);
        if (!this.container) return;

        // Clear previous timeout
        if (this.hideTimeout) {
            clearTimeout(this.hideTimeout);
        }

        // Build the highlight with DOM text nodes. Speech comes from an LLM
        // and must never be interpreted as markup (event attributes included).
        if (safeText.length > 0) {
            const highlight = document.createElement('span');
            highlight.className = 'highlight';
            highlight.textContent = safeText.charAt(0);
            this.container.replaceChildren(highlight, document.createTextNode(safeText.slice(1)));
        } else {
            this.container.textContent = safeText;
        }

        // Show with animation
        this.container.classList.add('visible');
        this._fit();

        // Auto-hide after a calculated duration based on text length
        const duration = Math.max(3000, safeText.length * 60); // ~60ms per character
        this.hideTimeout = setTimeout(() => this.hide(), duration);
    }

    /** Hides it, unless the person is reading a long one: then it waits until they leave it. */
    hide() {
        if (!this.container) return;
        clearTimeout(this.hideTimeout);
        if (this._reading()) {
            this.hideTimeout = setTimeout(() => this.hide(), 1000);
            return;
        }
        this.container.classList.remove('visible');
    }

    /** From the top, and with the mouse only when there is more text than fits. */
    _fit() {
        this.container.scrollTop = 0;
        this._scrolledAt = -Infinity;
        this.container.classList.toggle('scrollable', this.container.scrollHeight > this.container.clientHeight + 1);
    }

    _reading() {
        return this.container.classList.contains('scrollable') && this.container.classList.contains('visible')
            && (this.container.matches(':hover') || performance.now() - this._scrolledAt < 2500);
    }

    update(text) {
        // For real-time streaming updates
        if (!this.container) return;
        this.container.textContent = text;
        this.container.classList.add('visible');
        this._fit();
    }
}

