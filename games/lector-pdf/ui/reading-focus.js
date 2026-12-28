/** A reading control scoped to one app root. No global shortcuts or timers. */
export function createReadingFocus(root, { prefix, target, onEnter = () => {} } = {}) {
  let active = false;
  let disposed = false;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `${prefix}-reading-focus`;
  button.setAttribute('aria-pressed', 'false');
  button.setAttribute('aria-keyshortcuts', 'F Escape');
  function update() {
    root.dataset.focus = String(active);
    button.setAttribute('aria-pressed', String(active));
    button.textContent = active ? 'Mostrar controles' : 'Lectura sin distracciones';
    button.title = active ? 'Mostrar controles (Escape)' : 'Lectura sin distracciones (F)';
  }
  function set(value) {
    if (disposed || (value && root.dataset.hasdoc !== 'true')) return;
    if (active === Boolean(value)) return;
    active = Boolean(value);
    if (active) onEnter();
    update();
    if (active) target?.focus({ preventScroll: true });
    else button.focus({ preventScroll: true });
  }
  function onKey(event) {
    if (event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === 'Escape' && active) {
      event.preventDefault(); event.stopPropagation(); set(false); return;
    }
    if (event.target?.closest?.('input, textarea, select, [contenteditable]')) return;
    if (event.key.toLowerCase() === 'f' && root.dataset.hasdoc === 'true') {
      event.preventDefault(); event.stopPropagation(); set(!active);
    }
  }
  function click() { set(!active); }
  button.addEventListener('click', click);
  root.addEventListener('keydown', onKey, true);
  root.append(button);
  update();
  return { set, button, dispose() {
    disposed = true;
    root.removeEventListener('keydown', onKey, true);
    button.removeEventListener('click', click);
    button.remove();
  } };
}
