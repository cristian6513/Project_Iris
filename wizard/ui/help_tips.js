/**
 * The wizard's «?» help, as real buttons.
 *
 * index.html writes each tip as `<span class="help-tip">?<div class="tip-content">…</div></span>`,
 * which only a mouse can open. Here the «?» becomes a <button>: Tab reaches it, Enter and Space
 * open and close it, Escape closes it, and a screen reader hears its name, whether it is open and,
 * when it opens, its text. The texts themselves are left as they are written.
 */

const GAP = 10;    // between the «?» and its tip (wizard.css)
const MARGIN = 8;  // between an open tip and the window's edge

let spoken = null; // one hidden live region for every tip

function say(doc, text) {
    if (!spoken?.isConnected) {
        spoken = doc.createElement('div');
        spoken.id = 'help-tip-live';
        spoken.className = 'help-tip-live';
        spoken.setAttribute('role', 'status');
        doc.body.append(spoken);
    }
    spoken.textContent = text;
}

/**
 * Keeps the whole tip in sight: above its «?», or below when there is more room there, scrolling
 * inside itself if neither is enough, and moved sideways at the edges.
 */
function place(host, view) {
    const content = host.querySelector('.tip-content');
    host.classList.remove('tip-below', 'tip-scroll');
    content.style.removeProperty('--tip-shift');
    content.style.removeProperty('--tip-height');
    const box = content.getBoundingClientRect();
    if (!box.width) return;
    // Measured in screen pixels, written in the tip's own («Tamaño del texto» enlarges them).
    const zoom = content.currentCSSZoom || 1;
    const anchor = host.getBoundingClientRect();
    // The voice step keeps «Guardar» stuck to the bottom, over whatever is behind.
    const bar = host.closest('.wizard-step')?.querySelector('.voice-save-row')?.getBoundingClientRect();
    const floor = bar?.height ? bar.top : view.innerHeight;
    const above = anchor.top - GAP - MARGIN;
    const below = Math.min(floor, view.innerHeight) - anchor.bottom - GAP - MARGIN;
    const room = Math.max(above, below);
    if (box.height > above && below > above) host.classList.add('tip-below');
    if (box.height > room) {
        host.classList.add('tip-scroll');
        content.style.setProperty('--tip-height', `${Math.max(120, Math.floor(room)) / zoom}px`);
    }
    const over = Math.max(0, box.right + MARGIN - view.innerWidth) || Math.min(0, box.left - MARGIN);
    if (over) content.style.setProperty('--tip-shift', `${-over / zoom}px`);
}

export function setupHelpTips(doc = document, view = window) {
    const hosts = [...doc.querySelectorAll('.help-tip')].filter((host) => !host.querySelector('.help-tip-button'));
    const parts = new Map();

    const set = (host, open) => {
        const { button, content } = parts.get(host);
        if (host.classList.contains('active') === open) return;
        host.classList.toggle('active', open);
        button.setAttribute('aria-expanded', String(open));
        if (open) {
            for (const other of parts.keys()) if (other !== host) set(other, false);
            place(host, view);
        }
        say(doc, open ? content.innerText || content.textContent : '');
    };

    hosts.forEach((host, index) => {
        const content = host.querySelector('.tip-content');
        if (!content) return;
        // The mouse handler of the plain markup: the button does its work now.
        host.removeAttribute('onclick');
        host.onclick = null;
        for (const node of [...host.childNodes]) if (node.nodeType === 3) node.remove();
        content.id ||= `help-tip-${index}`;
        const button = doc.createElement('button');
        button.type = 'button';
        button.id = `${content.id}-button`;
        button.className = 'help-tip-button';
        button.textContent = '?';
        button.setAttribute('aria-label', 'Ayuda:');
        button.setAttribute('aria-expanded', 'false');
        button.setAttribute('aria-controls', content.id);
        // Named by the tip's own title, so a rewritten title needs nothing here.
        const title = content.querySelector('.tip-title');
        if (title) {
            title.id ||= `${content.id}-title`;
            button.setAttribute('aria-labelledby', `${button.id} ${title.id}`);
        }
        host.prepend(button);
        parts.set(host, { button, content });

        // Some tips live inside an option card: asking for help must not choose that option.
        host.addEventListener('click', (event) => {
            event.stopPropagation();
            if (!event.target.closest('a[href]')) event.preventDefault();
            if (button.contains(event.target)) set(host, !host.classList.contains('active'));
        });
        host.addEventListener('mouseenter', () => { host.classList.remove('tip-dismissed'); place(host, view); });
    });

    if (!parts.size) return parts;
    doc.addEventListener('click', () => { for (const host of parts.keys()) set(host, false); });
    // Tab away and it closes: an open tip covers what comes next.
    doc.addEventListener('focusin', (event) => {
        for (const host of parts.keys()) if (!host.contains(event.target)) set(host, false);
    });
    // Capture: an open tip takes this Escape before a dialog around it does.
    doc.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape') return;
        for (const [host, { button }] of parts) {
            const open = host.classList.contains('active');
            const hovered = host.matches(':hover') && !host.classList.contains('tip-dismissed');
            if (!open && !hovered) continue;
            event.preventDefault();
            event.stopPropagation();
            if (hovered) host.classList.add('tip-dismissed');
            if (open) { set(host, false); button.focus(); }
        }
    }, true);
    return parts;
}

if (typeof document !== 'undefined') setupHelpTips();
