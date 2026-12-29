/**
 * Avatars as they are downloaded: a VRM, or an MMD (PMX) avatar in a ZIP, RAR or 7z.
 *
 * The browser reads ZIPs itself (pmx_avatar.js). It cannot read RAR or 7z, so Core
 * converts those into the same kind of ZIP, or hands back the VRM inside
 * (/api/avatar/convert, core/avatar_archives.py). What a file is comes from its
 * first bytes, never only from its name: testers' downloads include RARs renamed
 * .zip. Several models in one archive are offered as a simple list.
 *
 * `prepareAvatarUpload` is shared by Quick Configuration (avatar_intent.js) and the
 * page's drag and drop (app.js); both then save the result through /api/avatar/upload.
 * Importable in Node: the dialog and the PMX reader load only when needed.
 */
const MiB = 1024 * 1024;
export const AVATAR_ARCHIVE_LIMIT = 128 * MiB;
export const ARCHIVE_EXTENSIONS = new Set(['zip', 'rar', '7z']);
export const PREPARING_MESSAGE = 'Preparando tu avatar…';
export const SPLIT_MESSAGE = 'Este avatar viene dividido en varias partes (.part1.rar, .part2.rar… o .7z.001, .7z.002…). '
    + 'IRIS necesita un solo archivo: descomprime las partes juntas con 7-Zip o WinRAR, comprime la carpeta que sale '
    + 'como ZIP y elige ese ZIP.';

const SIGNATURES = [
    ['zip', [0x50, 0x4b, 0x03, 0x04]],
    ['zip', [0x50, 0x4b, 0x05, 0x06]],
    ['rar', [0x52, 0x61, 0x72, 0x21, 0x1a, 0x07]],
    ['7z', [0x37, 0x7a, 0xbc, 0xaf, 0x27, 0x1c]],
];
const SPLIT_NAME = /(\.part\d+\.rar|\.r\d{2}|\.(7z|zip|rar)\.\d{3}|\.z\d{2})$/i;

export const extensionOf = name => String(name || '').split('.').at(-1).toLowerCase();

/** One volume of a multi-part archive: .part1.rar, .r00, .7z.001, .zip.001, .z01. */
export function isSplitArchiveName(name) {
    return SPLIT_NAME.test(String(name || ''));
}

/** 'zip', 'rar', '7z' or null, by the first bytes. */
export async function sniffArchive(file) {
    if (typeof file?.slice !== 'function') return null;
    const head = new Uint8Array(await file.slice(0, 8).arrayBuffer());
    const match = SIGNATURES.find(([, bytes]) => bytes.every((byte, i) => head[i] === byte));
    return match ? match[0] : null;
}

/**
 * How to import `file`: 'vrm' (sent as is), 'zip' (read here) or 'archive' (converted
 * by Core). A name ending in zip, rar or 7z is checked by content; unknown bytes keep
 * the name's path so its reader says what is wrong.
 */
export async function avatarSourceKind(file) {
    const ext = extensionOf(file?.name);
    if (isSplitArchiveName(file?.name)) return 'archive';
    if (!ARCHIVE_EXTENSIONS.has(ext)) return 'vrm';
    const kind = await sniffArchive(file);
    if (kind === 'zip') return 'zip';
    if (kind === 'rar' || kind === '7z') return 'archive';
    return ext === 'zip' ? 'zip' : 'archive';
}

function header(response, name) {
    const value = response.headers?.get?.(name) || '';
    try { return decodeURIComponent(value); } catch { return ''; }
}

async function chooseModel(models, signal) {
    const { irisForm } = await import('./iris_dialog.js?v=10');
    const answer = await irisForm({
        title: 'Elige un modelo',
        message: 'El archivo trae varios modelos. IRIS guardará el que elijas con sus texturas.',
        confirmLabel: 'Usar este modelo',
        signal,
        fields: [{ name: 'model', label: 'Modelo', required: true, placeholder: 'Selecciona un modelo',
            choices: models.map(model => ({ value: String(model.id), label: String(model.label || model.id) })) }],
    });
    return answer?.model ?? null;
}

/**
 * Core's conversion of a RAR or 7z: `{ file, kind: 'pmx' | 'vrm', label }`, or null when the
 * person closed the list of models or a later action took over.
 */
export async function convertAvatarArchive(file, {
    signal, onStatus, fetchImpl = (...args) => fetch(...args), FormDataImpl = globalThis.FormData,
    FileImpl = globalThis.File, choose = chooseModel,
} = {}) {
    if (isSplitArchiveName(file.name)) throw new Error(SPLIT_MESSAGE);
    if (file.size > AVATAR_ARCHIVE_LIMIT) throw new Error('El archivo pesa más de 128 MiB, lo máximo que IRIS puede preparar.');
    let model = null;
    for (;;) {
        if (signal?.aborted) return null;
        onStatus?.(PREPARING_MESSAGE);
        const form = new FormDataImpl();
        form.append('file', file, file.name);
        if (model !== null) form.append('model', model);
        let response;
        try {
            response = await fetchImpl('/api/avatar/convert', { method: 'POST', body: form, signal });
        } catch (error) {
            if (signal?.aborted) return null;
            throw new Error('No pude conectar con IRIS para preparar el avatar. Comprueba la conexión y vuelve a intentarlo.', { cause: error });
        }
        const type = response.headers?.get?.('content-type') || '';
        if (!response.ok || type.includes('application/json')) {
            const data = await response.json().catch(() => ({}));
            if (response.ok && data.status === 'choose' && model === null && Array.isArray(data.models) && data.models.length) {
                onStatus?.('');
                model = await choose(data.models, signal);
                if (model === null || signal?.aborted) return null;
                continue;
            }
            throw new Error(data.detail || 'IRIS no pudo preparar el avatar.');
        }
        const kind = response.headers.get('x-iris-avatar-kind') === 'vrm' ? 'vrm' : 'pmx';
        const fallback = file.name.replace(/\.(rar|7z|zip)$/i, '') + (kind === 'vrm' ? '.vrm' : '.zip');
        const name = header(response, 'x-iris-avatar-name') || fallback;
        const blob = await response.blob();
        if (signal?.aborted) return null;
        return {
            file: new FileImpl([blob], name, { type: kind === 'vrm' ? 'model/gltf-binary' : 'application/zip' }),
            kind,
            label: header(response, 'x-iris-avatar-label'),
        };
    }
}

/**
 * Everything before /api/avatar/upload: `{ file, label, pmx }` ready to send, or null when
 * cancelled. VRMs pass through; ZIPs go through preparePmxUpload (variants, UTF-8 names,
 * a test load); RAR and 7z are converted by Core first.
 */
export async function prepareAvatarUpload(file, {
    signal, onStatus, fetchImpl, FileImpl = globalThis.File,
    loadPmx = () => import('./pmx_avatar.js?v=19'),
    convert = convertAvatarArchive,
} = {}) {
    let source = await avatarSourceKind(file);
    let label = '';
    if (source === 'archive') {
        const converted = await convert(file, { signal, onStatus, fetchImpl, FileImpl });
        if (!converted) return null;
        ({ file, label } = converted);
        source = converted.kind === 'vrm' ? 'vrm' : 'zip';
    }
    if (source !== 'zip') return { file, label: label || file.name, pmx: false };
    // A ZIP sent with another name (a .rar that was really a ZIP) is saved as the ZIP it is.
    if (extensionOf(file.name) !== 'zip') {
        file = new FileImpl([file], file.name.replace(/\.[^.]*$/, '') + '.zip', { type: 'application/zip' });
    }
    onStatus?.('Revisando avatar…');
    const { preparePmxUpload } = await loadPmx();
    const prepared = await preparePmxUpload(file, signal);
    if (!prepared) return null;
    return { file: prepared.file, label: prepared.label || label, pmx: true };
}
