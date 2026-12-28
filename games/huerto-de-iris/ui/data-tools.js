const MAX_BYTES = 8 * 1024 * 1024;
const STEP = 4096;
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
const b64 = (bytes) => btoa(String.fromCharCode(...bytes));
const bytes64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

export function validateEnvelope(value, app) {
  if (!value || value.schema !== 'iris.app-backup/v1' || value.app !== app || !value.files || Array.isArray(value.files)) {
    throw new Error('Esta copia no pertenece a esta app.');
  }
  return value;
}

export function createDataTools({ context, app, beforeBackup, beforeRestore, afterRestore, exportBrowser, restoreBrowser }) {
  let dead = false, busy = false;
  const downloads = new Map();
  const details = el('details', '', 'iris-data-tools');
  const summary = el('summary', 'Copias y datos');
  const panel = el('div', '', 'iris-data-panel');
  const status = el('p', 'Las copias se guardan en tu PC. No se envían a Iris.', 'iris-data-status');
  status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
  const hint = el('p', app.startsWith('lector-')
    ? 'Guarda progreso, ajustes y material de lectura. Los archivos originales se vuelven a abrir. Una copia puede contener texto privado.'
    : 'Guarda tu progreso y tus preferencias. Al restaurar, se reemplazarán los datos actuales.');
  const file = el('input'); file.type = 'file'; file.accept = '.json,application/json'; file.hidden = true; file.dataset.backupFile = 'true';
  const backup = el('button', 'Guardar copia'); backup.type = 'button';
  const restore = el('button', 'Restaurar copia'); restore.type = 'button';
  const actions = el('div', '', 'iris-data-actions'); actions.append(backup, restore);
  const extras = el('div', '', 'iris-data-extras');
  panel.append(hint, actions, status, extras, file); details.append(summary, panel);
  function alignPanel() {
    if (dead || !details.open) return;
    const root = details.closest('.hi-root,.ac-root,.lp-root,.ld-root');
    if (!root) return;
    const box = details.getBoundingClientRect(), bounds = root.getBoundingClientRect();
    const width = Math.min(340, bounds.width - 24);
    panel.style.width = `${Math.max(180, width)}px`;
    const left = Math.max(bounds.left + 8, Math.min(box.right - width, bounds.right - width - 8));
    panel.style.right = 'auto'; panel.style.left = `${left - box.left}px`;
  }
  details.addEventListener('toggle', alignPanel);
  const resize = typeof ResizeObserver === 'function' ? new ResizeObserver(alignPanel) : null;
  queueMicrotask(() => { if (!dead) resize?.observe(details.closest('.hi-root,.ac-root,.lp-root,.ld-root') || details); });
  const api = async (command, data = {}) => {
    if (dead) throw new Error('La ventana se cerró.');
    const r = await context.call('gestionar_datos', { command, data });
    if (!r || r.ok === false) throw new Error(r?.message || 'No se pudo completar.');
    if (dead && command !== 'restore') throw new Error('La ventana se cerró.');
    return r;
  };
  const check = () => { if (dead) throw new Error('La ventana se cerró.'); };
  const say = (s) => { if (!dead) status.textContent = s; };
  async function upload(value) {
    const bytes = new TextEncoder().encode(JSON.stringify(value));
    if (!bytes.length || bytes.length > MAX_BYTES) throw new Error('Elige un JSON de hasta 8 MiB.');
    const { token } = await api('begin', { size: bytes.length });
    try {
      for (let i = 0; i < bytes.length; i += STEP) {
        await api('append', { token, offset: i, chunk: b64(bytes.slice(i, i + STEP)) });
        say(`Preparando archivo… ${Math.round(100 * Math.min(i + STEP, bytes.length) / bytes.length)} %`);
      }
      return token;
    } catch (e) { void context.call('gestionar_datos', { command: 'discard', data: { token } }).catch(() => {}); throw e; }
  }
  function download(value, name) {
    check();
    const url = URL.createObjectURL(new Blob([JSON.stringify(value)], { type: 'application/json;charset=utf-8' }));
    const a = el('a'); a.href = url; a.download = name; a.hidden = true; details.append(a); a.click(); a.remove();
    const timer = setTimeout(() => { URL.revokeObjectURL(url); downloads.delete(url); }, 30000);
    downloads.set(url, timer);
  }
  function lockOthers() {
    const locked = [];
    let child = details;
    while (child?.parentElement && !child.parentElement.matches('[data-app-id]')) {
      for (const n of child.parentElement.children) if (n !== child) { locked.push([n, n.inert]); n.inert = true; }
      if (child.parentElement.matches('.hi-root,.ac-root,.lp-root,.ld-root')) break;
      child = child.parentElement;
    }
    return () => { for (const [n, value] of locked) n.inert = value; };
  }
  async function run(fn) {
    if (busy || dead) return;
    busy = true; panel.setAttribute('aria-busy', 'true'); backup.disabled = restore.disabled = true;
    const unlock = lockOthers();
    try { await fn(); } catch (e) { say(e.message || 'No se pudo completar.'); }
    finally { unlock(); busy = false; panel.removeAttribute('aria-busy'); backup.disabled = restore.disabled = false; }
  }
  async function confirm(message) {
    const opts = { title: 'Restaurar copia', message, confirmLabel: 'Restaurar', cancelLabel: 'Cancelar', tone: 'danger' };
    return context.confirm ? Boolean(await context.confirm(opts)) : Boolean(globalThis.confirm?.(message));
  }
  backup.addEventListener('click', () => run(async () => {
    say('Preparando copia…'); await beforeBackup?.(); check();
    const browser = await exportBrowser?.(); check();
    const { token, size } = await api('snapshot');
    try {
      const parts = [];
      for (let offset = 0; offset < size; offset += STEP) parts.push(bytes64((await api('read', { token, offset })).chunk));
      const bytes = new Uint8Array(size); let offset = 0;
      for (const part of parts) { bytes.set(part, offset); offset += part.length; }
      const value = validateEnvelope(JSON.parse(new TextDecoder().decode(bytes)), app);
      if (browser) value.browser = browser;
      if (new TextEncoder().encode(JSON.stringify(value)).length > MAX_BYTES) throw new Error('La copia supera 8 MiB. Guarda los PDF anotados como archivo antes de copiar.');
      download(value, `${app}-copia-${new Date().toISOString().slice(0, 10)}.json`);
      say('Copia lista. Guárdala en un lugar seguro.');
    } finally { void context.call('gestionar_datos', { command: 'discard', data: { token } }).catch(() => {}); }
  }));
  restore.addEventListener('click', () => { file.value = ''; file.click(); });
  file.addEventListener('change', () => run(async () => {
    const chosen = file.files?.[0]; if (!chosen) return;
    if (chosen.size > MAX_BYTES) throw new Error('Elige un JSON de hasta 8 MiB.');
    const value = validateEnvelope(JSON.parse(await chosen.text()), app); check();
    const token = await upload(value);
    try {
      const preview = await api('preview', { token });
      if (!(await confirm(`Se reemplazarán los datos de esta app con la copia elegida (${preview.count} archivos). Guarda una copia actual si quieres conservarlos. ¿Continuar?`))) { say('Restauración cancelada. Tus datos siguen igual.'); return; }
      check(); await beforeRestore?.(); check();
      const rollback = await restoreBrowser?.(value.browser);
      try { check(); await api('restore', { token }); }
      catch (e) { await rollback?.(); throw e; }
      if (!dead) await afterRestore?.(); say('Copia restaurada. Ya puedes continuar.');
    } finally { void context.call('gestionar_datos', { command: 'discard', data: { token } }).catch(() => {}); }
  }));
  details.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !busy) { details.open = false; summary.focus(); e.stopPropagation(); } });
  return { element: details, extras, api, upload, download, run, say,
    dispose() { dead = true; resize?.disconnect(); for (const [url, timer] of downloads) { clearTimeout(timer); URL.revokeObjectURL(url); } downloads.clear(); details.remove(); },
  };
}
