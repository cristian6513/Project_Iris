/**
 * The graphics card can let go of the room: a driver that restarts or updates, a PC that wakes
 * up, too many programs asking for it. The canvas then turns white. Usually Windows gives it back
 * in a moment and three.js builds everything again from memory; if not, only a new page can.
 *
 * Meanwhile a quiet cover takes the canvas' place, under the chat and the panels, which keep
 * working. It goes when the picture is ready again, and offers «Volver a cargar» if it is late.
 */
export const RELOAD_AFTER_MS = 8_000;

const TEXTS = {
    waiting: 'Recuperando la imagen…',
    late: 'La imagen no ha vuelto. Vuelve a cargar para recuperarla; la conversación no se pierde.',
};

export class LostGraphics {
    /**
     * @param {{canvas: HTMLCanvasElement, prepare?: () => unknown, reload?: () => void}} options -
     *   `prepare`: what must be ready before the picture is shown again. Create it after the
     *   renderer: three.js listens to the same events, and has to come back first.
     */
    constructor({ canvas, prepare = () => {}, reload = () => window.location.reload(), wait = RELOAD_AFTER_MS }) {
        Object.assign(this, { _canvas: canvas, _prepare: prepare, _reload: reload, _wait: wait });
        this.lost = false;
        this._turn = 0;
        this._timer = null;
        this._cover = null;
        this._onLost = event => { event.preventDefault(); this._cover ??= this._build(); this._show(); };
        this._onRestored = () => this._comeBack();
        canvas.addEventListener('webglcontextlost', this._onLost);
        canvas.addEventListener('webglcontextrestored', this._onRestored);
    }

    _build() {
        const make = (tag, name) => Object.assign(document.createElement(tag), { className: name });
        const cover = make('div', 'lost-graphics');
        const ring = make('span', 'lost-graphics-ring');
        this._text = make('p', 'lost-graphics-text');
        this._text.setAttribute('role', 'status');
        this._button = make('button', 'lost-graphics-reload');
        this._button.type = 'button';
        this._button.textContent = 'Volver a cargar';
        this._button.addEventListener('click', () => this._reload());
        cover.append(ring, this._text, this._button);
        this._canvas.after(cover);
        return cover;
    }

    _show() {
        this.lost = true;
        this._turn++;
        this._canvas.style.visibility = 'hidden';
        this._cover.hidden = false;
        this._say(TEXTS.waiting, false);
        clearTimeout(this._timer);
        this._timer = setTimeout(() => this._say(TEXTS.late, true), this._wait);
    }

    _say(text, late) {
        this._text.textContent = text;
        this._button.hidden = !late;
        this._cover.classList.toggle('is-late', late);
    }

    async _comeBack() {
        const turn = this._turn;
        clearTimeout(this._timer);
        this._say(TEXTS.waiting, false);
        try {
            await this._prepare();
        } catch (error) {
            console.warn('[render] The picture comes back without preparing it:', error);
        }
        if (turn !== this._turn) return;   // lost once more meanwhile
        this.lost = false;
        this._canvas.style.visibility = '';
        this._cover.hidden = true;
    }

    dispose() {
        this._turn++;
        clearTimeout(this._timer);
        this._canvas.removeEventListener('webglcontextlost', this._onLost);
        this._canvas.removeEventListener('webglcontextrestored', this._onRestored);
        this._cover?.remove();
    }
}
