/**
 * Phones get the lighter quality preset of face/js/graphics_quality.js («Ahorro»): pixel ratio
 * 1, no multisampling and no bloom. Shadows are off in every preset. Desktops get «Equilibrado».
 */
export function isPhone({ matchMedia = globalThis.matchMedia?.bind(globalThis), width = globalThis.innerWidth,
    height = globalThis.innerHeight } = {}) {
    const coarse = Boolean(matchMedia?.('(pointer: coarse)')?.matches);
    return coarse || Math.min(width, height) < 600;
}

export function qualityFor({ phone }) {
    return phone ? 'saving' : 'balanced';
}

/**
 * The most screen pixels per CSS pixel the demo draws on a phone. «Ahorro» alone draws at 0.75
 * (made for weak PCs); on a phone's dense screen that left Iris blurry and jagged. 0 = the
 * preset's own ratio (desktops).
 */
export const PHONE_PIXEL_RATIO = 1.5;

export function maxPixelRatioFor({ phone }) {
    return phone ? PHONE_PIXEL_RATIO : 0;
}

/**
 * How much more the «Mimos» close-up shows on a screen of this shape (width / height). The app
 * frames six eye distances top to bottom, made for a wide window; on a tall phone that leaves the
 * top of her head, where the visitor strokes her, under the banner. 1 on wide screens, up to 1.5.
 */
export function closeUpWiden(aspect) {
    if (!(aspect > 0) || aspect >= 0.9) return 1;
    return Math.min(1.5, 1 + (0.9 - aspect) * (0.5 / 0.35));
}
