/**
 * The web demo's stand-in for face/js/ktx2_support.js (the demo build swaps it in, see
 * pagina-iris/scripts/build-demo.mjs). Same three exports, two differences, for this page only:
 *
 * - the Basis transcoder lives in the demo's own versioned folder, next to its scripts, not at
 *   /face/vendor/basis/;
 * - every glTF loader also gets three's meshopt decoder: the web copy of IRIS' avatar keeps its
 *   geometry in EXT_meshopt_compression (pagina-iris/demo/tools/build_web_avatar.py).
 *
 * The app's own module is not changed.
 */
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';

// Filled in by the demo build: a folder named after the transcoder's hash (cached for a year),
// relative to this script. (A plain `new URL('…', import.meta.url)` would make the bundler look
// for that folder among the sources.)
const HERE = import.meta.url;
export const BASIS_TRANSCODER_PATH = new URL(__IRIS_DEMO_BASIS__, HERE).href;

let shared = null;

/** The page's KTX2 decoder, once a renderer can pick the GPU format; null before that. */
export function sharedKTX2(renderer) {
    if (!renderer) return null;
    shared ??= new KTX2Loader().setTranscoderPath(BASIS_TRANSCODER_PATH).detectSupport(renderer);
    return shared;
}

/** `gltfLoader`, able to read meshopt geometry, and KTX2 textures when there is a renderer. */
export function useKTX2(gltfLoader, renderer) {
    gltfLoader.setMeshoptDecoder(MeshoptDecoder);
    const ktx2 = sharedKTX2(renderer);
    return ktx2 ? gltfLoader.setKTX2Loader(ktx2) : gltfLoader;
}
