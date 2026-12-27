/**
 * Lector PDF — abrir y guardar archivos del equipo.
 * El SDK de IRIS no da acceso a archivos: se usan las API del navegador de la ventana.
 *  · Abrir: showOpenFilePicker (si existe) o <input type=file>, y arrastrar y soltar.
 *  · Guardar: showSaveFilePicker (se pide ANTES de generar el PDF, para no perder
 *    el gesto) o, si no existe, una descarga con <a download>.
 *  · Sobrescribir el original solo con un FileSystemFileHandle con permiso de escritura.
 * Los bytes de los PDF nunca se guardan: IndexedDB solo guarda handles (si hay
 * File System Access) y borradores de anotaciones.
 */
const PDF_TYPES = [{ description: 'Documento PDF', accept: { 'application/pdf': ['.pdf'] } }];

/** Los selectores nativos fallan en marcos de otro origen: allí se usa el input/descarga. */
function topLevelOk() {
  try { return globalThis.top === globalThis || Boolean(globalThis.top?.location?.href); } catch { return false; }
}
export const canPickNative = () => typeof globalThis.showOpenFilePicker === 'function' && topLevelOk();
export const canSaveNative = () => typeof globalThis.showSaveFilePicker === 'function' && topLevelOk();

const isAbort = (e) => e?.name === 'AbortError';

/** Pide un PDF. Devuelve { file, handle } o null si la persona cancela. */
export async function pickPdf(input) {
  if (canPickNative()) {
    try {
      const [handle] = await globalThis.showOpenFilePicker({ types: PDF_TYPES, multiple: false });
      return { file: await handle.getFile(), handle };
    } catch (e) {
      if (isAbort(e)) return null;
      // SecurityError u otro: probamos con el input clásico
    }
  }
  return pickWithInput(input);
}

function pickWithInput(input) {
  return new Promise((resolve) => {
    const el = input;
    let done = false;
    const finish = (v) => {
      if (done) return;
      done = true;
      el.removeEventListener('change', onChange);
      el.removeEventListener('cancel', onCancel);
      resolve(v);
    };
    const onChange = () => { const f = el.files?.[0]; el.value = ''; finish(f ? { file: f, handle: null } : null); };
    const onCancel = () => finish(null);
    el.addEventListener('change', onChange);
    el.addEventListener('cancel', onCancel);
    el.click();
  });
}

/**
 * Guarda una copia. make() genera los bytes (async). El diálogo se abre antes.
 * Devuelve { how: 'picker'|'download', name, handle? } o null si se cancela.
 */
export async function saveCopy(suggestedName, make) {
  if (canSaveNative()) {
    let handle = null;
    try {
      handle = await globalThis.showSaveFilePicker({ suggestedName, types: PDF_TYPES });
    } catch (e) {
      if (isAbort(e)) return null;
      handle = null; // sin permiso: descarga
    }
    if (handle) {
      const bytes = await make();
      await writeHandle(handle, bytes);
      return { how: 'picker', name: handle.name || suggestedName, handle, size: bytes.length };
    }
  }
  const bytes = await make();
  download(suggestedName, bytes);
  return { how: 'download', name: suggestedName, size: bytes.length };
}

async function writeHandle(handle, bytes) {
  const w = await handle.createWritable();
  try {
    await w.write(bytes);
    await w.close();
  } catch (e) {
    try { await w.abort(); } catch { /* nada */ }
    throw e;
  }
}

/** ¿Se puede sobrescribir el original? (handle de showOpenFilePicker con createWritable). */
export const canOverwrite = (handle) => Boolean(handle && typeof handle.createWritable === 'function');

/** Pide permiso de escritura (dentro del gesto) y escribe. Devuelve false si no hay permiso. */
export async function overwrite(handle, make) {
  if (!canOverwrite(handle)) return false;
  try {
    const opts = { mode: 'readwrite' };
    let p = (await handle.queryPermission?.(opts)) || 'prompt';
    if (p !== 'granted') p = (await handle.requestPermission?.(opts)) || 'denied';
    if (p !== 'granted') return false;
  } catch { return false; }
  await writeHandle(handle, await make());
  return true;
}

export function download(name, bytes, type = 'application/pdf') {
  const blob = bytes instanceof Blob ? bytes : new Blob([bytes], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.rel = 'noopener';
  a.style.display = 'none';
  document.body.append(a);
  a.click();
  a.remove();
  const t = setTimeout(() => { pendingUrls.delete(url); URL.revokeObjectURL(url); }, 60000);
  pendingUrls.set(url, t);
}

const pendingUrls = new Map();

/** Al cerrar la app: libera ya las URL de descargas (la descarga ya empezó). */
export function releaseDownloads() {
  for (const [url, t] of pendingUrls) { clearTimeout(t); URL.revokeObjectURL(url); }
  pendingUrls.clear();
}

/** Huella del documento: SHA-256 de tamaño + primeros y últimos 64 KB (32 hex). */
export async function fingerprint(bytes) {
  const W = 65536;
  const head = bytes.subarray(0, Math.min(W, bytes.length));
  const tail = bytes.length > W ? bytes.subarray(Math.max(W, bytes.length - W)) : new Uint8Array(0);
  const size = new TextEncoder().encode(String(bytes.length) + ':');
  const all = new Uint8Array(size.length + head.length + tail.length);
  all.set(size, 0); all.set(head, size.length); all.set(tail, size.length + head.length);
  if (globalThis.crypto?.subtle) {
    try {
      const d = new Uint8Array(await crypto.subtle.digest('SHA-256', all));
      return [...d.slice(0, 16)].map((b) => b.toString(16).padStart(2, '0')).join('');
    } catch { /* sin contexto seguro */ }
  }
  let h1 = 0x811c9dc5, h2 = 0x01000193 ^ all.length; // FNV-1a doble
  for (let i = 0; i < all.length; i++) {
    h1 = Math.imul(h1 ^ all[i], 16777619) >>> 0;
    h2 = Math.imul(h2 ^ all[all.length - 1 - i], 2246822519) >>> 0;
  }
  return (h1.toString(16).padStart(8, '0') + h2.toString(16).padStart(8, '0')).repeat(2);
}

// ------------------------------------------------------------ IndexedDB
let dbP = null;
function db() {
  if (dbP) return dbP;
  dbP = new Promise((resolve) => {
    try {
      if (!globalThis.indexedDB) return resolve(null);
      const req = indexedDB.open('lector-pdf', 1);
      req.onupgradeneeded = () => {
        const d = req.result;
        if (!d.objectStoreNames.contains('handles')) d.createObjectStore('handles');
        if (!d.objectStoreNames.contains('drafts')) d.createObjectStore('drafts');
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch { resolve(null); }
  });
  return dbP;
}

async function tx(store, mode, fn) {
  const d = await db();
  if (!d) return undefined;
  return new Promise((resolve) => {
    try {
      const t = d.transaction(store, mode);
      const req = fn(t.objectStore(store));
      t.oncomplete = () => resolve(req?.result);
      t.onerror = () => resolve(undefined);
      t.onabort = () => resolve(undefined);
    } catch { resolve(undefined); }
  });
}

export const idbGet = (store, key) => tx(store, 'readonly', (s) => s.get(key));
export const idbSet = (store, key, value) => tx(store, 'readwrite', (s) => s.put(value, key));
export const idbDel = (store, key) => tx(store, 'readwrite', (s) => (key == null ? s.clear() : s.delete(key)));

/** Vuelve a abrir un reciente desde su handle guardado (solo con File System Access). */
export async function reopenHandle(doc) {
  const handle = await idbGet('handles', doc);
  if (!handle || typeof handle.getFile !== 'function') return null;
  try {
    const opts = { mode: 'read' };
    let p = (await handle.queryPermission?.(opts)) || 'granted';
    if (p !== 'granted') p = (await handle.requestPermission?.(opts)) || 'denied';
    if (p !== 'granted') return null;
    return { file: await handle.getFile(), handle };
  } catch { return null; }
}

/** JSON-only drafts; permissions/handles and original PDFs never enter the copy. */
export function validateDrafts(value) {
  if (value == null) return [];
  if (value.schema !== 'iris.pdf-drafts/v1' || !Array.isArray(value.drafts) || value.drafts.length > 128) throw new Error('Anotaciones de la copia no válidas.');
  const seen = new Set();
  const number = (n) => typeof n === 'number' && Number.isFinite(n) && Math.abs(n) <= 1e7;
  const points = (list, length) => Array.isArray(list) && list.length <= 20000 && (length ? list.length === length : list.length >= 4 && list.length % 2 === 0) && list.every(number);
  for (const pair of value.drafts) {
    if (!Array.isArray(pair) || pair.length !== 2 || typeof pair[0] !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(pair[0]) || seen.has(pair[0])) throw new Error('Identificador de anotaciones no válido.');
    seen.add(pair[0]);
    const d = pair[1];
    if (!d || typeof d !== 'object' || !d.annots || Array.isArray(d.annots) || !d.form || Array.isArray(d.form)) throw new Error('Borrador incompleto.');
    let total = 0;
    for (const [key, list] of Object.entries(d.annots)) {
      if (!/^0:\d{1,7}$/.test(key) || !Array.isArray(list) || (total += list.length) > 10000) throw new Error('Páginas o anotaciones fuera de límite.');
      for (const a of list) {
        if (!a || !['hl', 'ul', 'ink', 'sig', 'txt', 'note'].includes(a.t) || typeof a.id !== 'string' || a.id.length > 100) throw new Error('Anotación no válida.');
        if (a.color != null && !/^#[a-f0-9]{3,8}$/i.test(a.color)) throw new Error('Color de anotación no válido.');
        if (a.t === 'hl' || a.t === 'ul') {
          if (!Array.isArray(a.rects) || a.rects.length > 5000 || !a.rects.every((r) => points(r, 4))) throw new Error('Resaltado no válido.');
        } else if (a.t === 'ink' || a.t === 'sig') {
          if (!Array.isArray(a.paths) || a.paths.length > 5000 || !a.paths.every((r) => points(r)) || (a.w != null && !number(a.w))) throw new Error('Trazo no válido.');
        } else {
          if (!number(a.x) || !number(a.y) || typeof a.text !== 'string' || a.text.length > 20000 || (a.t === 'txt' && (!number(a.size) || a.size <= 0 || (a.rot != null && !number(a.rot))))) throw new Error('Texto o nota no válidos.');
        }
      }
    }
    if (Object.entries(d.form).length > 10000 || !Object.entries(d.form).every(([key, v]) => key.length < 1000 &&
      (typeof v === 'boolean' || typeof v === 'string' && v.length <= 20000 || Array.isArray(v) && v.length < 1000 && v.every((x) => typeof x === 'string' && x.length <= 20000)))) throw new Error('Formulario no válido.');
  }
  return value.drafts;
}

async function draftsTransaction(mode, action) {
  const database = await db();
  if (!database) throw new Error('No se pudieron abrir las anotaciones guardadas. No se modificó la copia.');
  return new Promise((resolve, reject) => {
    const t = database.transaction('drafts', mode);
    const store = t.objectStore('drafts');
    let result;
    try { result = action(store); } catch (e) { t.abort(); reject(e); return; }
    t.oncomplete = () => resolve(typeof result === 'function' ? result() : result);
    t.onerror = t.onabort = () => reject(new Error('No se pudieron guardar o leer las anotaciones.'));
  });
}
export async function exportDrafts() {
  const drafts = await draftsTransaction('readonly', (store) => {
    const keys = store.getAllKeys(), values = store.getAll();
    return () => keys.result.map((key, i) => [key, values.result[i]]);
  });
  const result = { schema: 'iris.pdf-drafts/v1', drafts };
  validateDrafts(result); return result;
}
async function replaceDrafts(entries) {
  return draftsTransaction('readwrite', (store) => {
    store.clear(); for (const [key, value] of entries) store.put(value, key);
  });
}
export async function restoreDrafts(value) {
  const entries = validateDrafts(value);
  const old = await exportDrafts();
  await replaceDrafts(entries);
  return () => replaceDrafts(old.drafts);
}
export async function writeDraft(key, value) {
  validateDrafts({ schema: 'iris.pdf-drafts/v1', drafts: [[key, value]] });
  return draftsTransaction('readwrite', (store) => store.put(value, key));
}
