// DOM mínimo para probar el widget sin navegador.
export class FakeNode {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.parent = null;
    this.dataset = {};
    this.attrs = {};
    this.listeners = {};
    this.textContent = '';
    this.className = '';
    this.hidden = false;
    this.type = '';
    this.title = '';
    const props = {};
    this.style = { setProperty: (k, v) => { props[k] = v; }, getPropertyValue: (k) => props[k] || '' };
  }
  append(...n) { for (const c of n) { if (typeof c === 'object') c.parent = this; this.children.push(c); } }
  appendChild(n) { this.append(n); return n; }
  replaceChildren(...n) { this.children = []; this.append(...n); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  removeEventListener(t, fn) { this.listeners[t] = (this.listeners[t] || []).filter((f) => f !== fn); }
  closest(sel) {
    // solo «button[data-plot]»
    for (let n = this; n; n = n.parent) if (n.tagName === 'BUTTON' && n.dataset.plot) return n;
    return null;
  }
  click() {
    for (let n = this; n; n = n.parent) for (const fn of n.listeners.click || []) fn({ target: this, currentTarget: n });
  }
  all() { return [this, ...this.children.flatMap((c) => (c.all ? c.all() : []))]; }
  byClass(cls) { return this.all().find((n) => n.className.split(' ').includes(cls)) || null; }
}
globalThis.document = { createElement: (t) => new FakeNode(t) };
