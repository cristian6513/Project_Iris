/** IRIS' own VRM: a factory asset beside her animations (scripts/release_assets.json). */
export const IRIS_AVATAR_FILE = 'iris.vrm';
// Bump with every new factory model (its hash changes in release_assets.json), so no
// browser cache keeps showing the previous one. 11: MToon conversion of Ligera v10.
// 12: jacket and panties on the skin's weights, the skin sealed under them removed.
// 13: head colliders fitted to her hair, one per hair group (the fringe no longer opens), and the
// fringe swings in her head's space (it no longer slides into her forehead when she moves fast).
// 14: her irises 5 mm further back. 15: her face has its own painted texture and a new mouth
// (teeth, tongue, inside), with lips that close at rest. 16: new brows that slide along her
// forehead, so anger and sadness no longer cut them. 17: wider weight blends at her knuckles, so
// her skin no longer tears when she closes her hands.
export const IRIS_AVATAR_REVISION = '17';
export const IRIS_AVATAR_URL = `/face/animations/${IRIS_AVATAR_FILE}?v=${IRIS_AVATAR_REVISION}`;

export function isPmxArchive(resource) {
    return typeof resource === 'string' && /\.zip$/i.test(resource.split(/[?#]/, 1)[0]);
}

/** The VRM to show: the person's own when they chose one, else IRIS'. */
export function avatarUrl(config = {}, irisUrl = IRIS_AVATAR_URL, override = '') {
    return String(override || config.avatar_vrm_path || '').trim() || irisUrl;
}
