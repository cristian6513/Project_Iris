/**
 * Lector de documentos — abrir archivos del equipo (solo lectura).
 * El SDK de IRIS no da acceso a archivos: se usan las API del navegador de la ventana.
 *  · Abrir: showOpenFilePicker (si existe) o <input type=file>, y arrastrar y soltar.
 *  · Nunca se escribe en el archivo ni se guardan sus bytes: IndexedDB solo guarda
 *    handles (si hay File System Access) para volver a abrir un reciente.
 */
export const EXTENSIONS = ['.docx', '.docm', '.dotx', '.xlsx', '.xlsm', '.xltx', '.pptx', '.pptm', '.ppsx', '.potx',
  '.odt', '.ott', '.ods', '.ots', '.odp', '.otp', '.rtf', '.txt', '.text', '.log', '.md', '.markdown', '.csv', '.tsv',
  '.doc', '.xls', '.ppt'];

const DOC_TYPES = [{
  description: 'Documentos de oficina y texto',
  accept: {
    'application/octet-stream': EXTENSIONS.filter((e) => !['.txt', '.text', '.log', '.md', '.markdown', '.csv', '.tsv'].includes(e)),
    'text/plain': ['.txt', '.text', '.log', '.md', '.markdown', '.csv', '.tsv'],
  },
}];

/** Los selectores nativos fallan en marcos de otro origen: allí se usa el input. */
function topLevelOk() {
  try { return globalThis.top === globalThis || Boolean(globalThis.top?.location?.href); } catch { return false; }
}
export const canPickNative = () => typeof globalThis.showOpenFilePicker === 'function' && topLevelOk();

const isAbort = (e) => e?.name === 'AbortError';

/** Pide un documento. Devuelve { file, handle } o null si la persona cancela. */
export async function pickDoc(input) {
  if (canPickNative()) {
    try {
      const [handle] = await globalThis.showOpenFilePicker({ types: DOC_TYPES, excludeAcceptAllOption: false, multiple: false });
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
      const req = indexedDB.open('lector-documentos', 1);
      req.onupgradeneeded = () => {
        const d = req.result;
        if (!d.objectStoreNames.contains('handles')) d.createObjectStore('handles');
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
