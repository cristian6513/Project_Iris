/**
 * The person's own photos in Theme Studio, and how dark Inicio shows its background (2026-12-26).
 *
 * Core keeps a background of up to 3.2 MB and a profile photo of up to 2.2 MB. A 1080p game
 * screenshot in PNG often weighs more, so a bigger photo is reduced here, before it is sent.
 */
export const PHOTO_ACCEPT = 'image/png,image/jpeg,image/gif,image/webp,image/avif,image/bmp';
const STORED = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp']);
const LIMITS = { backgroundUrl: { bytes: 3_200_000, side: 3840 }, profileUrl: { bytes: 2_200_000, side: 1024 } };
export const SOURCE_MAX_BYTES = 80_000_000;
const megas = (bytes) => `${(bytes / 1_000_000).toLocaleString('es', { maximumFractionDigits: 1 })} MB`;

async function drawWebp(image, width, height, quality) {
    const canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext('2d');
    context.imageSmoothingQuality = 'high';
    context.drawImage(image, 0, 0, width, height);
    return new Promise((resolve) => canvas.toBlob(resolve, 'image/webp', quality));
}

/** The file to send: the same one when Core can keep it, or a smaller copy. Throws in plain words. */
export async function prepareThemeImage(file, field, { decode = (blob) => createImageBitmap(blob), draw = drawWebp } = {}) {
    const { bytes, side } = LIMITS[field];
    if (!file.size) throw new Error('Ese archivo está vacío. Elige otra imagen.');
    if (file.size > SOURCE_MAX_BYTES) throw new Error(`Esa imagen pesa más de ${megas(SOURCE_MAX_BYTES)}. Elige otra más ligera.`);
    // A photo that is only in the cloud (OneDrive) is listed by Windows but cannot always be read.
    try { await file.slice(0, 64).arrayBuffer(); } catch {
        throw new Error('Windows no pudo abrir ese archivo. Si está en OneDrive, ábrelo primero para que se descargue y vuelve a elegirlo.');
    }
    let image;
    try { image = await decode(file); } catch {
        throw new Error('No pude abrir esa imagen: puede estar dañada o ser de un tipo que IRIS no lee. Prueba con PNG, JPG, GIF o WebP.');
    }
    try {
        const longest = Math.max(image.width, image.height);
        if (STORED.has(file.type) && file.size <= bytes && longest <= side) return file;
        if (file.type === 'image/gif') {
            if (file.size <= bytes) return file;
            throw new Error(`Ese GIF pesa ${megas(file.size)} y reducirlo le quitaría el movimiento. Elige uno de hasta ${megas(bytes)}.`);
        }
        let scale = Math.min(1, side / longest);
        for (const quality of [0.92, 0.86, 0.8, 0.72, 0.65, 0.6]) {
            const copy = await draw(image, Math.max(1, Math.round(image.width * scale)), Math.max(1, Math.round(image.height * scale)), quality);
            if (copy && copy.size <= bytes) return new File([copy], 'fondo.webp', { type: 'image/webp' });
            if (quality < 0.8) scale *= 0.75;
        }
        throw new Error('No pude reducir esa imagen lo suficiente. Elige otra más ligera.');
    } finally { image.close?.(); }
}

/**
 * Brightness of the background in Inicio for «Oscurecer fondo» (0–95).
 * The included backgrounds were painted dark for 80 %, so 80 shows them as they are and less makes
 * them brighter. A photo of the person is shown as it is at 0 and only gets darker.
 */
export function homeBackgroundLight(dim, own) {
    const value = Math.min(95, Math.max(0, Number(dim) || 0)) / 100;
    const most = own ? 0.68 : 1;
    if (value > 0.8) return Number((most - (value - 0.8) * (own ? 2.2 : 3)).toFixed(3));
    return Number((own ? 1 - value * 0.4 : 1 + (0.8 - value) * 0.6).toFixed(3));
}
