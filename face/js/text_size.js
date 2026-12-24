/**
 * «Tamaño del texto»: one preference of the profile for the chat, the apps, Companion and the
 * setup wizard, which all read it from their own `/api/…config`.
 *
 * Most sizes are written in px, so the page is not restyled: css/text_size.css (and wizard.css)
 * enlarge the boxes that hold text with `zoom`, and only while the root carries `data-text-size`.
 * With «Normal» there is no attribute and nothing changes.
 */

export const TEXT_SIZES = Object.freeze({
    normal: Object.freeze({ label: 'Normal', scale: 1 }),
    large: Object.freeze({ label: 'Grande', scale: 1.2 }),
    xlarge: Object.freeze({ label: 'Muy grande', scale: 1.4 }),
});

/** Sent on `window` when the size changes, so every control on the page shows the same one. */
export const TEXT_SIZE_EVENT = 'IRIS:text-size';

export const textSizeOf = (value) => (Object.hasOwn(TEXT_SIZES, value ?? '') ? value : 'normal');

/** The size this page shows now, and how much larger it is than «Normal». */
export const currentTextSize = (root = document.documentElement) => textSizeOf(root?.dataset?.textSize);
export const currentTextScale = (root = document.documentElement) => TEXT_SIZES[currentTextSize(root)].scale;

export function applyTextSize(value, { root = document.documentElement, target = globalThis.window } = {}) {
    const size = textSizeOf(value);
    if (size === currentTextSize(root)) return size;
    if (size === 'normal') {
        delete root.dataset.textSize;
        root.style.removeProperty('--iris-text-scale');
    } else {
        root.dataset.textSize = size;
        root.style.setProperty('--iris-text-scale', String(TEXT_SIZES[size].scale));
    }
    target?.dispatchEvent?.(new CustomEvent(TEXT_SIZE_EVENT, { detail: { size } }));
    return size;
}

/** The refusal, with the server's sentence in `reason` when it sent one. */
export async function notSaved(response) {
    const { detail, message } = await response.json().catch(() => ({})) || {};
    const reason = [detail, message].find((text) => typeof text === 'string') || '';
    return Object.assign(new Error('not saved'), { reason });
}

/** Core's endpoint; the wizard has its own. Resolves to the size that was really saved. */
export async function saveTextSize(size, fetchImpl = globalThis.fetch) {
    const response = await fetchImpl('/api/text-size', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text_size: size }),
    });
    if (!response.ok) throw await notSaved(response);
    return textSizeOf((await response.json()).text_size);
}

let controls = 0;

/** The three options. The choice shows at once; if it cannot be saved, the last saved one comes back. */
export class TextSizeControl {
    constructor(host, { save = saveTextSize, doc = document, target = globalThis.window } = {}) {
        this.save = save;
        this.root = doc.documentElement;
        this.target = target;
        this.saved = currentTextSize(this.root);
        this.pending = null;
        const name = `text-size-${++controls}`;
        const field = doc.createElement('fieldset');
        field.className = 'text-size-control';
        const legend = doc.createElement('legend');
        legend.textContent = 'Tamaño del texto';
        const options = doc.createElement('div');
        options.className = 'text-size-options';
        this.inputs = Object.entries(TEXT_SIZES).map(([value, { label }]) => {
            const option = doc.createElement('label');
            const input = doc.createElement('input');
            input.type = 'radio';
            input.name = name;
            input.value = value;
            const text = doc.createElement('span');
            text.textContent = label;
            option.append(input, text);
            options.append(option);
            input.addEventListener('change', () => { void this.choose(value); });
            return input;
        });
        this.status = doc.createElement('small');
        this.status.setAttribute('role', 'status');
        field.append(legend, options, this.status);
        host.append(field);
        this.show(this.saved);
        target?.addEventListener?.(TEXT_SIZE_EVENT, (event) => {
            if (this.pending === null) this.saved = event.detail.size;
            this.show(event.detail.size);
        });
    }

    show(size) {
        for (const input of this.inputs) input.checked = input.value === size;
    }

    /** The arrow keys go through the options fast: only the last one is saved. */
    async choose(size) {
        const busy = this.pending !== null;
        this.pending = size;
        applyTextSize(size, { root: this.root, target: this.target });
        if (busy) return;
        try {
            while (this.pending !== this.saved) this.saved = await this.save(this.pending);
            this.status.textContent = `Guardado: ${TEXT_SIZES[this.saved].label}.`;
        } catch (error) {
            this.status.textContent = `${error?.reason || 'No pude guardar el tamaño del texto.'} Sigue en ${TEXT_SIZES[this.saved].label}; vuelve a intentarlo.`;
        }
        this.pending = null;
        applyTextSize(this.saved, { root: this.root, target: this.target });
        this.show(this.saved);
    }
}
