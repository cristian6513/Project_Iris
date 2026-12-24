/**
 * How far the room's start has got, from what is really done: the furniture read, the avatar's
 * bytes, and what the graphics card has ready to draw. Shown on the page's own loading screen
 * and, when it opens inside IRIS' window, on the welcome in front of it (wizard/ui/desktop.js).
 */
import { publishDesktopFaceProgress } from './desktop_host.js?v=4';

/** Each step, what it says, and the part of the bar it fills: about its share of the wait. */
export const LOADING_STEPS = Object.freeze({
    room: { text: 'Preparando la habitación…', from: 0, to: 15 },
    avatar: { text: 'Cargando el avatar…', from: 15, to: 55 },
    image: { text: 'Preparando la imagen…', from: 55, to: 100 },
});

const OS_THEME_STORAGE_KEY = 'irisOsTheme.v1';

/** «Reducir movimiento» before the panel that applies the theme exists (hermes_activity.js). */
export function applyStoredReducedMotion(root = document.documentElement, storage) {
    try {
        const theme = JSON.parse((storage ?? window.localStorage).getItem(OS_THEME_STORAGE_KEY));
        if (theme?.reducedMotion === true) root.dataset.irisReducedMotion = 'true';
    } catch { /* nothing kept, or not readable: the system's own setting still counts */ }
}

export class LoadingProgress {
    constructor({ root = document, publish = publishDesktopFaceProgress } = {}) {
        this._text = root.getElementById('loading-text');
        this._bar = root.getElementById('loading-bar');
        this._publish = publish;
        this.percent = -1;
    }

    /** `part` of `step`, 0 to 1. It never goes back: a late or repeated report is not news. */
    report(step, part = 0) {
        const { text, from, to } = LOADING_STEPS[step];
        const percent = Math.floor(from + (to - from) * Math.min(1, Math.max(0, part || 0)));
        if (percent <= this.percent) return;
        this.percent = percent;
        if (this._text && this._text.textContent !== text) this._text.textContent = text;
        this._bar?.setAttribute('aria-valuenow', String(percent));
        this._bar?.style.setProperty('--loaded', String(percent / 100));
        this._publish(step, percent);
    }
}
