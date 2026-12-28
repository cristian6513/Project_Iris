/** Just enough DOM for the accessibility tests: a tree, attributes, focus and events that capture and bubble. */
const matches = (node, selector) => selector.split(',').some((part) => {
    const steps = part.trim().split(/\s+/);
    const one = (el, step) => {
        const not = [...step.matchAll(/:not\(([^)]+)\)/g)].map((m) => m[1]);
        const base = step.replace(/:not\([^)]+\)/g, '');
        if (not.some((inner) => one(el, inner))) return false;
        return (base.match(/^[a-z][a-z0-9]*|[.#][\w-]+|\[[^\]]+\]|:[a-z-]+/gi) || []).every((token) => {
            if (token[0] === '.') return el.classList.contains(token.slice(1));
            if (token[0] === '#') return el.id === token.slice(1);
            if (token[0] === '[') {
                const [, name, , value] = token.match(/^\[([\w-]+)(="?([^"\]]*)"?)?\]$/);
                return value === undefined ? el.hasAttribute(name) : el.getAttribute(name) === value;
            }
            if (token === ':disabled') return !!el.disabled;
            if (token === ':checked') return !!el.checked;
            if (token[0] === ':') return false;
            return el.tagName === token.toUpperCase();
        });
    };
    if (!one(node, steps.at(-1))) return false;
    let up = node.parentElement;
    for (const step of steps.slice(0, -1).reverse()) {
        while (up && !one(up, step)) up = up.parentElement;
        if (!up) return false;
        up = up.parentElement;
    }
    return true;
});

class Target {
    listeners = [];
    addEventListener(type, run, options) { this.listeners.push({ type, run, capture: options === true || !!options?.capture }); }
    removeEventListener(type, run) { this.listeners = this.listeners.filter((l) => l.type !== type || l.run !== run); }
    dispatchEvent(event) {
        event.target ??= this;
        event.stopPropagation = () => { event.stopped = true; };
        event.preventDefault = () => { event.defaultPrevented = true; };
        const path = [];
        for (let node = event.target; node; node = node.parentElement ?? (node === node.ownerDocument ? null : node.ownerDocument)) path.push(node);
        const run = (node, capture) => { for (const l of [...node.listeners]) if (l.type === event.type && l.capture === capture) l.run.call(node, event); };
        for (const node of [...path].reverse()) { if (event.stopped) return event; run(node, true); }
        for (const node of path) { if (event.stopped) return event; run(node, false); if (event.bubbles === false) return event; }
        return event;
    }
}

export class El extends Target {
    constructor(doc, tag) {
        super();
        Object.assign(this, { ownerDocument: doc, tagName: tag.toUpperCase(), childNodes: [], attributes: new Map(), parentElement: null, shown: true, checked: false });
        const names = () => (this.getAttribute('class') || '').split(/\s+/).filter(Boolean);
        this.classList = {
            contains: (name) => names().includes(name),
            add: (...add) => this.setAttribute('class', [...new Set([...names(), ...add])].join(' ')),
            remove: (...drop) => this.setAttribute('class', names().filter((name) => !drop.includes(name)).join(' ')),
            toggle: (name, force = !names().includes(name)) => { this.classList[force ? 'add' : 'remove'](name); return force; },
        };
        const props = new Map();
        this.style = { cssText: '', setProperty: (k, v) => props.set(k, v), removeProperty: (k) => props.delete(k), getPropertyValue: (k) => props.get(k) ?? '' };
        this.dataset = new Proxy({}, {
            get: (_, key) => this.getAttribute(`data-${String(key).replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`) ?? undefined,
            set: (_, key, value) => { this.setAttribute(`data-${key.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`, value); return true; },
            deleteProperty: (_, key) => { this.removeAttribute(`data-${key.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`); return true; },
        });
    }
    nodeType = 1;
    get id() { return this.getAttribute('id') || ''; } set id(v) { this.setAttribute('id', v); }
    get className() { return this.getAttribute('class') || ''; } set className(v) { this.setAttribute('class', v); }
    get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
    get isConnected() { for (let n = this; n; n = n.parentElement) if (n === this.ownerDocument.body || n === this.ownerDocument.documentElement) return true; return false; }
    get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
    set textContent(value) { this.childNodes = value === '' ? [] : [{ nodeType: 3, textContent: String(value), remove() {} }]; }
    getAttribute(name) { return this.attributes.get(name) ?? null; }
    setAttribute(name, value) { this.attributes.set(name, String(value)); }
    removeAttribute(name) { this.attributes.delete(name); }
    hasAttribute(name) { return this.attributes.has(name); }
    adopt(node) {
        if (typeof node === 'string') return { nodeType: 3, textContent: node, remove: () => {} };
        node.remove?.(); node.parentElement = this; return node;
    }
    append(...nodes) { this.childNodes.push(...nodes.map((n) => this.adopt(n))); for (const n of this.childNodes) if (n.nodeType === 3) n.remove = () => { this.childNodes = this.childNodes.filter((x) => x !== n); }; }
    appendChild(node) { this.append(node); return node; }
    insertBefore(node, before) { const added = this.adopt(node); this.childNodes.splice(this.childNodes.indexOf(before), 0, added); return node; }
    prepend(node) { this.childNodes.unshift(this.adopt(node)); }
    replaceChildren(...nodes) { this.childNodes = []; this.append(...nodes); }
    remove() { if (this.parentElement) this.parentElement.childNodes = this.parentElement.childNodes.filter((n) => n !== this); this.parentElement = null; }
    contains(node) { for (let n = node; n; n = n.parentElement) if (n === this) return true; return false; }
    closest(selector) { for (let n = this; n; n = n.parentElement) if (matches(n, selector)) return n; return null; }
    matches(selector) { return matches(this, selector); }
    querySelectorAll(selector) { const out = []; const walk = (n) => { for (const c of n.children) { if (matches(c, selector)) out.push(c); walk(c); } }; walk(this); return out; }
    querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
    getClientRects() { return this.shown ? [this.getBoundingClientRect()] : []; }
    getBoundingClientRect() { return this.box ?? { left: 100, right: 118, top: 300, bottom: 318, width: 18, height: 18 }; }
    focus() { this.ownerDocument.activeElement = this; this.dispatchEvent({ type: 'focusin' }); }
    /** A key as the browser does it: a button that handles nothing is clicked by Enter and Space. */
    press(key, extra = {}) {
        const event = this.dispatchEvent({ type: 'keydown', key, ...extra });
        if (!event.defaultPrevented && this.tagName === 'BUTTON' && ['Enter', ' '].includes(key)) this.click();
        return event;
    }
    click() { return this.dispatchEvent({ type: 'click' }); }
}

export function miniDocument() {
    const doc = new Target();
    doc.ownerDocument = doc;
    doc.createElement = (tag) => new El(doc, tag);
    doc.documentElement = doc.createElement('html');
    doc.body = doc.createElement('body');
    doc.documentElement.append(doc.body);
    doc.activeElement = doc.body;
    doc.querySelectorAll = (selector) => doc.documentElement.querySelectorAll(selector);
    doc.querySelector = (selector) => doc.documentElement.querySelector(selector);
    doc.getElementById = (id) => doc.querySelector(`#${id}`);
    /** el('button.primary#save', { type: 'button' }, 'Guardar', child…) */
    doc.el = (spec, attributes = {}, ...children) => {
        const node = doc.createElement(spec.match(/^[a-z0-9]+/i)[0]);
        for (const token of spec.match(/[.#][\w-]+/g) || []) if (token[0] === '#') node.id = token.slice(1); else node.classList.add(token.slice(1));
        for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
        node.append(...children);
        return node;
    };
    return doc;
}
