#!/usr/bin/env node
/*
 * Checks the web copy of IRIS' avatar with three.js' own meshopt decoder.
 *
 *   node pagina-iris/demo/tools/verify_web_avatar.mjs [ruta/a/iris-web.vrm] [ruta/al/original.vrm]
 *
 * - every EXT_meshopt_compression view decodes to exactly the bytes build_web_avatar.py
 *   expected (iris-web.json → verify);
 * - every texture is KTX2 and every image the materials use is present;
 * - the VRMC_vrm meta (name, authors, licence, credit) equals the original's (iris.vrm unless
 *   another is given, as for scripts/compress_avatar.py);
 * - expressions, spring bones and MToon materials keep their counts and references.
 * Exit code 1 on any difference. The decoder comes from companion/node_modules (three 0.170).
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const webPath = resolve(process.argv[2] || join(ROOT, 'pagina-iris', 'demo', 'assets', 'iris-web.vrm'));
const reportPath = webPath.replace(/\.vrm$/, '.json');
const originalPath = resolve(process.argv[3] || join(ROOT, 'face', 'animations', 'iris.vrm'));
const decoderPath = join(ROOT, 'companion', 'node_modules', 'three', 'examples', 'jsm', 'libs', 'meshopt_decoder.module.js');

function readGlb(path) {
    const data = readFileSync(path);
    if (data.toString('latin1', 0, 4) !== 'glTF') throw new Error(`${path} no es un GLB`);
    let offset = 12;
    const chunks = {};
    while (offset < data.length) {
        const length = data.readUInt32LE(offset);
        const type = data.toString('latin1', offset + 4, offset + 8);
        chunks[type] = data.subarray(offset + 8, offset + 8 + length);
        offset += 8 + length;
    }
    return { json: JSON.parse(chunks.JSON.toString('utf8')), bin: chunks['BIN\0'] };
}

const problems = [];
const fail = (message) => problems.push(message);

if (!existsSync(decoderPath)) {
    console.error(`Falta ${decoderPath}. Instala las dependencias de companion (npm ci en companion/).`);
    process.exit(2);
}
const { MeshoptDecoder } = await import(pathToFileURL(decoderPath).href);
await MeshoptDecoder.ready;

const web = readGlb(webPath);
const original = readGlb(originalPath);
const report = JSON.parse(readFileSync(reportPath, 'utf8'));
const sha = (bytes) => createHash('sha256').update(bytes).digest('hex');

if (report.output?.sha256 !== sha(readFileSync(webPath))) fail(`${reportPath} no corresponde a ${webPath}`);
if (report.source?.sha256 !== sha(readFileSync(originalPath))) {
    fail(`${originalPath} no es el original de esta copia: vuelve a hacerla`);
}

// 1) meshopt views, decoded by three.js.
const expected = new Map(report.verify.map((item) => [item.view, item]));
let decodedViews = 0;
web.json.bufferViews.forEach((view, index) => {
    const ext = view.extensions?.EXT_meshopt_compression;
    if (!ext) return;
    const item = expected.get(index);
    if (!item) return fail(`vista ${index}: comprimida pero sin hash esperado`);
    const source = new Uint8Array(web.bin.buffer, web.bin.byteOffset + ext.byteOffset, ext.byteLength);
    const target = new Uint8Array(ext.count * ext.byteStride);
    try {
        MeshoptDecoder.decodeGltfBuffer(target, ext.count, ext.byteStride, source, ext.mode, ext.filter || 'NONE');
    } catch (error) {
        return fail(`vista ${index}: el decodificador de three.js falló (${error.message})`);
    }
    if (sha(target) !== item.sha256) fail(`vista ${index} (${ext.mode}/${ext.filter || 'NONE'}): bytes distintos de los esperados`);
    if (target.length !== view.byteLength) fail(`vista ${index}: byteLength ${view.byteLength} ≠ ${target.length}`);
    decodedViews++;
});
if (decodedViews !== report.verify.length) fail(`se esperaban ${report.verify.length} vistas comprimidas y hay ${decodedViews}`);

// 2) Required extensions and KTX2 pictures.
const required = new Set(web.json.extensionsRequired || []);
for (const name of ['EXT_meshopt_compression', 'KHR_texture_basisu']) {
    if (!required.has(name)) fail(`falta ${name} en extensionsRequired`);
}
web.json.textures.forEach((texture, index) => {
    const source = texture.extensions?.KHR_texture_basisu?.source;
    if (source === undefined) return fail(`textura ${index} sin KHR_texture_basisu`);
    const image = web.json.images[source];
    const view = web.json.bufferViews[image.bufferView];
    const head = web.bin.subarray(view.byteOffset, view.byteOffset + 12);
    const magic = Buffer.from([0xab, 0x4b, 0x54, 0x58, 0x20, 0x32, 0x30, 0xbb, 0x0d, 0x0a, 0x1a, 0x0a]);
    if (image.mimeType !== 'image/ktx2' || !head.equals(magic)) fail(`imagen ${source} no es KTX2`);
});

// 3) VRM data the demo relies on.
const vrmOf = (gltf) => gltf.extensions?.VRMC_vrm || {};
const springOf = (gltf) => gltf.extensions?.VRMC_springBone || {};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
if (!same(vrmOf(web.json).meta, vrmOf(original.json).meta)) fail('VRMC_vrm.meta cambió (licencia, autores o créditos)');
for (const key of ['humanoid', 'expressions', 'lookAt', 'firstPerson']) {
    if (!same(vrmOf(web.json)[key], vrmOf(original.json)[key])) fail(`VRMC_vrm.${key} cambió`);
}
if (!same(springOf(web.json), springOf(original.json))) fail('VRMC_springBone cambió');
if (!same(web.json.nodes, original.json.nodes)) fail('los nodos cambiaron');
if (!same(web.json.materials, original.json.materials)) fail('los materiales (MToon) cambiaron');
if (web.json.meshes.length !== original.json.meshes.length) fail('cambió el número de mallas');
web.json.meshes.forEach((mesh, m) => {
    const before = original.json.meshes[m];
    if (!same(mesh.extras, before.extras)) fail(`malla ${m}: nombres de morph targets distintos`);
    mesh.primitives.forEach((prim, p) => {
        const old = before.primitives[p];
        if ((prim.targets || []).length !== (old.targets || []).length) fail(`malla ${m}/${p}: número de morph targets distinto`);
        if (!same(Object.keys(prim.attributes).sort(), Object.keys(old.attributes).sort())) fail(`malla ${m}/${p}: atributos distintos`);
        const count = (gltf, primitive) => gltf.accessors[primitive.attributes.POSITION].count;
        if (count(web.json, prim) !== count(original.json, old)) fail(`malla ${m}/${p}: número de vértices distinto`);
        if (web.json.accessors[prim.indices].count !== original.json.accessors[old.indices].count) fail(`malla ${m}/${p}: número de triángulos distinto`);
    });
});

const meta = vrmOf(web.json).meta || {};
console.log(`${webPath}`);
console.log(`  ${decodedViews} vistas meshopt decodificadas por three.js, ${web.json.textures.length} texturas KTX2`);
console.log(`  VRM: «${meta.name}» de ${(meta.authors || []).join(', ')}, licencia ${meta.licenseUrl}, crédito ${meta.creditNotation}`);
if (problems.length) {
    console.error(`\n${problems.length} problema(s):\n  - ${problems.join('\n  - ')}`);
    process.exitCode = 1;
} else {
    console.log('  Todo coincide.');
}
