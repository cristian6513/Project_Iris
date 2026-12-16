/**
 * «Usa tu propio avatar»: the visitor's own .vrm, read in the browser and never sent anywhere.
 *
 * The file goes from the file picker (or a drop) to a blob: URL that only this tab can read;
 * three's loader reads it from there. Nothing here calls fetch with the file, posts it or keeps
 * it after the page closes. The check below looks at the name, the size and the first four bytes
 * (every VRM is a binary glTF, which starts with «glTF»).
 */
export const MAX_AVATAR_MB = 150;
export const FULL_APP_FORMATS = 'En la app completa también puedes usar archivos RAR, 7z y PMX (MMD).';

const MB = 1024 * 1024;

export class LocalAvatarError extends Error {}

/** A size in MB, Spanish style («12,4 MB»). */
export function formatMB(bytes) {
    return `${(bytes / MB).toLocaleString('es', { maximumFractionDigits: 1 })} MB`;
}

/** The reason a file cannot be tried as an avatar, or '' when it can. */
export function rejectReason(file, { maxMB = MAX_AVATAR_MB } = {}) {
    if (!file) return 'No llegó ningún archivo. Elige un archivo .vrm.';
    const name = String(file.name || '');
    if (!/\.vrm$/i.test(name)) {
        return `«${name || 'Ese archivo'}» no es un .vrm. La demo solo abre avatares .vrm. ${FULL_APP_FORMATS}`;
    }
    if (!(file.size > 0)) return `«${name}» está vacío.`;
    if (file.size > maxMB * MB) {
        return `«${name}» pesa ${formatMB(file.size)}. En la demo el máximo es ${maxMB} MB.`;
    }
    return '';
}

/**
 * Throws LocalAvatarError unless `file` is a binary glTF (every VRM is one) whose JSON declares
 * VRM data (VRM 1.0 «VRMC_vrm» or VRM 0.x «VRM»). Only the header and the JSON chunk are read.
 */
export async function assertVrmFile(file) {
    const head = new Uint8Array(await file.slice(0, 20).arrayBuffer());
    if (head.length < 4 || String.fromCharCode(...head.subarray(0, 4)) !== 'glTF') {
        throw new LocalAvatarError(`«${file.name}» no parece un VRM: no es un archivo glTF binario.`);
    }
    const view = new DataView(head.buffer, head.byteOffset, head.byteLength);
    const jsonLength = head.length >= 20 ? view.getUint32(12, true) : 0;
    const isJson = head.length >= 20 && view.getUint32(16, true) === 0x4e4f534a;
    let json = null;
    if (isJson && jsonLength > 0 && 20 + jsonLength <= file.size) {
        try {
            json = JSON.parse(new TextDecoder().decode(await file.slice(20, 20 + jsonLength).arrayBuffer()));
        } catch {
            json = null;
        }
    }
    if (!json) throw new LocalAvatarError(`«${file.name}» parece dañado: no pude leer su contenido.`);
    const used = Array.isArray(json.extensionsUsed) ? json.extensionsUsed : [];
    const extensions = json.extensions || {};
    if (!used.includes('VRMC_vrm') && !used.includes('VRM') && !extensions.VRMC_vrm && !extensions.VRM) {
        throw new LocalAvatarError(`«${file.name}» es un modelo 3D, pero no un avatar VRM: le faltan sus datos VRM (esqueleto y expresiones).`);
    }
}

/** What to tell the visitor when the model could not be shown. */
export function loadFailureMessage(file, error) {
    if (error instanceof LocalAvatarError) return error.message;
    const detail = String(error?.message || '');
    if (/humanoid|VRM/i.test(detail)) {
        return `No pude mostrar «${file?.name || 'tu archivo'}»: no tiene un esqueleto VRM que la demo pueda animar.`;
    }
    return `No pude abrir «${file?.name || 'tu archivo'}». Puede estar dañado o pesar demasiado para este equipo.`;
}
