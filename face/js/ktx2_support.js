/**
 * What the page needs to read compressed models: KTX2 textures (KHR_texture_basisu) for GLB and
 * VRM loaders and the room's own pictures, and meshopt geometry (EXT_meshopt_compression) for the
 * loaders. An ordinary model uses neither and loads as always.
 *
 * One KTX2 decoder serves them all, and nothing without KTX2 ever starts it. Its transcoder ships
 * in every build at /face/vendor/basis/ (scripts/basis_assets.mjs). The meshopt decoder is part of
 * three and travels inside the page's own script.
 */
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';

export const BASIS_TRANSCODER_PATH = '/face/vendor/basis/';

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
