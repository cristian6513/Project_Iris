/**
 * Notices that the room has been drawn slowly for a while, so «Ahorro» can be suggested
 * (software_rendering.js asks, once ever). It counts the frames that really came out: under
 * `SLOW_FPS` for a whole minute, stretch after stretch, whatever the cause. A PC that slept, a
 * window without the focus or one heavy moment start the count again.
 */
export const SLOW_FPS = 24;         // under this a movement stops looking continuous
export const STRETCH_MS = 5_000;
export const SLOW_STRETCHES = 12;   // one minute
const PAUSE_MS = 3_000;             // a longer gap is a pause, not a slow frame

export class SlowRendering {
    /** `onSlow` is called once. While `isBusy()`, it waits: nobody is interrupted. */
    constructor({ onSlow, isBusy = () => false }) {
        this._onSlow = onSlow;
        this._isBusy = isBusy;
        this._last = null;
        this._told = false;
        this._restart(0);
        this._slow = 0;
    }

    _restart(now) {
        this._start = now;
        this._frames = 0;
    }

    /** After each frame that was drawn. */
    frame(now) {
        if (this._told) return;
        const gap = this._last === null ? Infinity : now - this._last;
        this._last = now;
        if (!(gap >= 0 && gap <= PAUSE_MS)) {
            this._restart(now);
            this._slow = 0;
            return;
        }
        this._frames++;
        const elapsed = now - this._start;
        if (elapsed < STRETCH_MS) return;
        this._slow = this._frames * 1000 / elapsed < SLOW_FPS ? this._slow + 1 : 0;
        this._restart(now);
        if (this._slow < SLOW_STRETCHES || this._isBusy()) return;
        this._told = true;
        this._onSlow();
    }
}
