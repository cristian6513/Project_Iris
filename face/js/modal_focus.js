/**
 * Keyboard and screen reader behaviour of the Memoria and Habilidades dialogs (index.html):
 * focus goes in when they open, Tab stays inside, and it returns to where it was when they close.
 */
const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), '
    + 'textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])';

export function modalFocus(modal, { doc = document } = {}) {
    let returnTo = null;
    const inside = () => [...modal.querySelectorAll(FOCUSABLE)].filter((node) => node.getClientRects().length);

    modal.addEventListener('keydown', (event) => {
        if (event.key !== 'Tab') return;
        const nodes = inside();
        if (!nodes.length) return;
        const edge = event.shiftKey ? nodes[0] : nodes[nodes.length - 1];
        if (doc.activeElement !== edge && nodes.includes(doc.activeElement)) return;
        event.preventDefault();
        (event.shiftKey ? nodes[nodes.length - 1] : nodes[0]).focus();
    });

    return {
        opened() {
            returnTo = doc.activeElement;
            inside()[0]?.focus();
        },
        closed() {
            if (returnTo?.isConnected) returnTo.focus();
            returnTo = null;
        },
    };
}
