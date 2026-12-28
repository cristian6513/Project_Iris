"""Web copies of glTF/VRM files: KTX2 textures and EXT_meshopt_compression geometry.

The JSON keeps every node, mesh, material, skin, texture and extension index as it was, so
VRM data (VRMC_vrm meta and licence, humanoid, expressions, spring bones, MToon) keeps
pointing at the same things. Only these change:

* images become KTX2 (KHR_texture_basisu, no PNG fallback), resized to a cap;
* vertex data is packed smaller without changing what the shaders read:
  - POSITION, NORMAL and morph target deltas stay FLOAT, rounded through meshopt's
    exponential filter (a 24-bit mantissa per component, one exponent per vector);
  - TEXCOORD_n becomes unsigned short normalized when it lies in [0, 1] (core glTF);
  - WEIGHTS_n becomes unsigned short normalized, each vertex still summing to 1 (core glTF);
  - indices use 16 bits when a primitive has fewer than 65 536 vertices;
* every vertex and index buffer view is meshopt-compressed (EXT_meshopt_compression, with a
  fallback buffer that carries no data, so the extension is required);
* buffer views nothing references are dropped.

Everything decoded is checked against the expected bytes before the file is written
(meshopt_codec's reference decoders); verify_web_avatar.mjs repeats the check with three.js'
own decoder.
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

import meshopt_codec as mc

COMPONENT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}
COLOR_SLOTS = {'baseColorTexture', 'emissiveTexture', 'shadeMultiplyTexture', 'matcapTexture',
               'rimMultiplyTexture'}
DATA_SLOTS = {'normalTexture', 'metallicRoughnessTexture', 'occlusionTexture', 'shadingShiftTexture',
              'outlineWidthMultiplyTexture', 'uvAnimationMaskTexture'}


class WebCopyError(Exception):
    pass


# ── GLB container ─────────────────────────────────────────────────────────

def read_glb(path: Path):
    data = path.read_bytes()
    magic, version, length = struct.unpack_from('<4sII', data, 0)
    if magic != b'glTF' or version != 2:
        raise WebCopyError(f'{path} is not a glTF 2.0 binary file')
    chunks, pos = {}, 12
    while pos < length:
        size, kind = struct.unpack_from('<I4s', data, pos)
        chunks[kind] = data[pos + 8:pos + 8 + size]
        pos += 8 + size
    gltf = json.loads(chunks[b'JSON'])
    binary = chunks.get(b'BIN\x00', b'')
    if len(gltf.get('buffers', [])) != 1 or 'uri' in gltf['buffers'][0]:
        raise WebCopyError('expected a single embedded buffer')
    return data, gltf, binary


def write_glb(gltf: dict, blob: bytes) -> bytes:
    js = json.dumps(gltf, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    js += b' ' * (-len(js) % 4)
    blob = bytes(blob) + b'\0' * (-len(blob) % 4)
    body = struct.pack('<I4s', len(js), b'JSON') + js + struct.pack('<I4s', len(blob), b'BIN\x00') + blob
    return struct.pack('<4sII', b'glTF', 2, 12 + len(body)) + body


def view_bytes(gltf: dict, binary: bytes, index: int) -> bytes:
    view = gltf['bufferViews'][index]
    start = view.get('byteOffset', 0)
    return binary[start:start + view['byteLength']]


def accessor_array(gltf: dict, binary: bytes, index: int) -> np.ndarray:
    """Dense values of an accessor (sparse substitution applied), shape (count, width)."""
    acc = gltf['accessors'][index]
    dtype = np.dtype(COMPONENT[acc['componentType']]).newbyteorder('<')
    width = WIDTH[acc['type']]
    count = acc['count']
    if 'bufferView' in acc:
        view = gltf['bufferViews'][acc['bufferView']]
        raw = view_bytes(gltf, binary, acc['bufferView'])
        stride = view.get('byteStride') or dtype.itemsize * width
        offset = acc.get('byteOffset', 0)
        item = dtype.itemsize * width
        if stride == item:
            out = np.frombuffer(raw[offset:offset + count * item], dtype).reshape(count, width).copy()
        else:  # interleaved: strided rows (none in IRIS' files, kept for other models)
            rows = np.frombuffer(raw, np.uint8)
            out = np.empty((count, width), dtype)
            for i in range(count):
                out[i] = np.frombuffer(rows[offset + i * stride: offset + i * stride + item].tobytes(), dtype)
    else:
        out = np.zeros((count, width), dtype)
    if 'sparse' in acc:
        sp = acc['sparse']
        idx_t = np.dtype(COMPONENT[sp['indices']['componentType']]).newbyteorder('<')
        idx_raw = view_bytes(gltf, binary, sp['indices']['bufferView'])
        idx = np.frombuffer(idx_raw, idx_t, sp['count'], sp['indices'].get('byteOffset', 0))
        val_raw = view_bytes(gltf, binary, sp['values']['bufferView'])
        val = np.frombuffer(val_raw, dtype, sp['count'] * width, sp['values'].get('byteOffset', 0)).reshape(-1, width)
        out[idx.astype(np.int64)] = val
    return out


# ── geometry ─────────────────────────────────────────────────────────────

class Geometry:
    """Plans and encodes each buffer view. `views[i]` ends as one of:
    ('meshopt', decoded_bytes, encoded_bytes, extension) or ('raw', bytes) or None (dropped).

    Vertex data is first read into arrays (`dense` per accessor, `sparse` per sparse
    accessor), so a primitive's vertices can be renumbered in the order its triangles first
    use them (better compression, same mesh) before anything is encoded.
    """

    def __init__(self, gltf: dict, binary: bytes, settings: dict):
        self.gltf = gltf
        self.binary = binary
        self.settings = settings
        self.views: list = [None] * len(gltf.get('bufferViews', []))
        self.report = []
        self.reordered = 0
        self.dense = {}
        self.sparse = {}
        for i, acc in enumerate(gltf.get('accessors', [])):
            if 'bufferView' in acc:
                bare = {k: v for k, v in acc.items() if k != 'sparse'}
                self.dense[i] = accessor_array({'accessors': [bare], 'bufferViews': gltf['bufferViews']}, binary, 0)
            if 'sparse' in acc:
                sp = acc['sparse']
                idx_t = np.dtype(COMPONENT[sp['indices']['componentType']]).newbyteorder('<')
                idx = np.frombuffer(view_bytes(gltf, binary, sp['indices']['bufferView']), idx_t, sp['count'],
                                    sp['indices'].get('byteOffset', 0)).astype(np.int64)
                dtype = np.dtype(COMPONENT[acc['componentType']]).newbyteorder('<')
                width = WIDTH[acc['type']]
                vals = np.frombuffer(view_bytes(gltf, binary, sp['values']['bufferView']), dtype, sp['count'] * width,
                                     sp['values'].get('byteOffset', 0)).reshape(-1, width).copy()
                self.sparse[i] = (idx, vals)

    # ── roles and reordering ──

    def _role_map(self):
        roles = {}

        def add(acc_index, role):
            roles.setdefault(acc_index, set()).add(role)
        for mesh in self.gltf.get('meshes', []):
            for prim in mesh['primitives']:
                for semantic, acc in prim['attributes'].items():
                    add(acc, semantic.split('_')[0] if '_' in semantic else semantic)
                if 'indices' in prim:
                    add(prim['indices'], ('INDICES', prim['attributes']['POSITION']))
                for target in prim.get('targets', []):
                    for semantic, acc in target.items():
                        add(acc, 'MORPH_' + semantic)
        return roles

    def reorder_vertices(self):
        """Renumber each triangle primitive's vertices by first use (meshopt's vertex fetch
        order). Every attribute and morph target of the primitive follows the same mapping, so
        the mesh, its skin and its expressions are unchanged. Skipped for a primitive that
        shares an accessor with another one."""
        uses = {}
        for mesh in self.gltf.get('meshes', []):
            for prim in mesh['primitives']:
                for acc in _primitive_accessors(prim):
                    uses[acc] = uses.get(acc, 0) + 1
        for mesh in self.gltf.get('meshes', []):
            for prim in mesh['primitives']:
                if prim.get('mode', 4) != 4 or 'indices' not in prim:
                    continue
                accs = _primitive_accessors(prim)
                if any(uses[a] != 1 for a in accs) or prim['indices'] not in self.dense:
                    continue
                count = self.gltf['accessors'][prim['attributes']['POSITION']]['count']
                indices = self.dense[prim['indices']].reshape(-1).astype(np.int64)
                _, first = np.unique(indices, return_index=True)
                used = indices[np.sort(first)]
                order = np.concatenate([used, np.setdiff1d(np.arange(count), used, assume_unique=True)])
                remap = np.empty(count, np.int64)
                remap[order] = np.arange(count)
                self.dense[prim['indices']] = remap[indices].reshape(-1, 1)
                vertex_accs = list(prim['attributes'].values()) + [a for t in prim.get('targets', []) for a in t.values()]
                for acc in vertex_accs:
                    if acc in self.dense:
                        self.dense[acc] = self.dense[acc][order]
                    if acc in self.sparse:
                        idx, vals = self.sparse[acc]
                        new_idx = remap[idx]
                        sort = np.argsort(new_idx, kind='stable')
                        self.sparse[acc] = (new_idx[sort], vals[sort])
                self.reordered += 1

    # ── planning ──

    def trim_morph_normals(self, keep_targets: set, threshold: float):
        """Morph NORMAL deltas cost about as much as the position deltas, so only the targets
        named in `keep_targets` (in mesh.extras.targetNames) keep theirs: the ones that close
        her eyes, whose eyelids turn to face the light. Without them MToon shades the closed
        lids as if they still faced down and they look blotchy.

        * Other targets get an accessor with no data, which glTF reads as zeros. Removing
          NORMAL instead would not do: three.js then uses the base normals as those targets'
          deltas, which waters down the kept ones while she talks.
        * Kept targets drop deltas shorter than `threshold` (a sparse accessor loses those
          entries; a dense one stores zeros there).

        Returns {'kept', 'zeroed', 'pruned'}: kept targets, emptied ones, deltas removed."""
        gltf = self.gltf
        counts = {'kept': 0, 'zeroed': 0, 'pruned': 0}
        for mesh in gltf.get('meshes', []):
            names = mesh.get('extras', {}).get('targetNames', [])
            for prim in mesh['primitives']:
                for t, target in enumerate(prim.get('targets', [])):
                    if 'NORMAL' not in target:
                        continue
                    index = target['NORMAL']
                    acc = gltf['accessors'][index]
                    keep = t < len(names) and names[t] in keep_targets
                    if keep and 'bufferView' in acc and 'sparse' in acc:
                        counts['kept'] += 1  # a sparse patch over data: kept as it is
                        continue
                    if keep and 'bufferView' in acc:
                        values = self.dense[index].copy()
                        small = np.linalg.norm(values.astype(np.float64), axis=1) < threshold
                        counts['pruned'] += int(np.count_nonzero(np.any(values[small] != 0, axis=1)))
                        values[small] = 0
                        self.dense[index] = values
                        counts['kept'] += 1
                        continue
                    if keep and 'sparse' in acc:
                        idx, vals = self.sparse[index]
                        big = np.linalg.norm(vals.astype(np.float64), axis=1) >= threshold
                        if big.any():
                            counts['pruned'] += int(len(idx) - np.count_nonzero(big))
                            self.sparse[index] = (idx[big], vals[big])
                            acc['sparse']['count'] = int(np.count_nonzero(big))
                            counts['kept'] += 1
                            continue
                    # A new accessor for each target, so no primitive shares one (see
                    # reorder_vertices); the old one is dropped with its views in assemble().
                    target['NORMAL'] = len(gltf['accessors'])
                    gltf['accessors'].append({'componentType': 5126, 'count': acc['count'], 'type': 'VEC3'})
                    counts['zeroed'] += 1
        return counts

    def referenced_accessors(self):
        refs = set()
        for mesh in self.gltf.get('meshes', []):
            for prim in mesh['primitives']:
                refs.update(_primitive_accessors(prim))
        for skin in self.gltf.get('skins', []):
            if 'inverseBindMatrices' in skin:
                refs.add(skin['inverseBindMatrices'])
        for anim in self.gltf.get('animations', []):
            for sampler in anim.get('samplers', []):
                refs.update((sampler['input'], sampler['output']))
        return refs

    def plan(self):
        gltf = self.gltf
        roles = self._role_map()
        referenced = self.referenced_accessors()
        view_users = {}
        for i, acc in enumerate(gltf['accessors']):
            if i not in referenced:
                continue  # dropped with its views in assemble()
            if 'bufferView' in acc:
                view_users.setdefault(acc['bufferView'], []).append(('acc', i))
            if 'sparse' in acc:
                view_users.setdefault(acc['sparse']['indices']['bufferView'], []).append(('sparse_idx', i))
                view_users.setdefault(acc['sparse']['values']['bufferView'], []).append(('sparse_val', i))
        for i, img in enumerate(gltf.get('images', [])):
            if 'bufferView' in img:
                view_users.setdefault(img['bufferView'], []).append(('img', i))
        for view_index, users in view_users.items():
            kind, index = users[0]
            if len(users) != 1 or kind == 'img':
                # Shared views and pictures stay as they are (textures replace their own later).
                self.views[view_index] = ('raw', view_bytes(gltf, self.binary, view_index))
                continue
            acc = gltf['accessors'][index]
            role = roles.get(index, set())
            if kind == 'acc':
                self._plan_accessor(view_index, index, acc, role)
            elif kind == 'sparse_idx':
                self._plan_sparse_indices(view_index, index, acc)
            else:
                self._plan_sparse_values(view_index, index, acc, role)

    def _own(self, view_index, acc):
        """The accessor starts at byte 0 of its view and is tightly packed."""
        view = self.gltf['bufferViews'][view_index]
        if acc.get('byteOffset', 0) != 0:
            return False
        item = np.dtype(COMPONENT[acc['componentType']]).itemsize * WIDTH[acc['type']]
        return (view.get('byteStride') or item) == item

    def _encode_attr(self, view_index, data: np.ndarray, stride: int, count: int, filter_name='NONE',
                     decoded: bytes | None = None, label=''):
        raw = np.ascontiguousarray(data).tobytes()
        assert len(raw) == count * stride, (label, len(raw), count, stride)
        encoded = mc.encode_vertex_buffer(raw, count, stride)
        if mc.decode_vertex_buffer(encoded, count, stride) != raw:
            raise WebCopyError(f'vertex codec round trip failed for view {view_index} ({label})')
        decoded = decoded if decoded is not None else raw
        ext = {'byteStride': stride, 'count': count, 'mode': 'ATTRIBUTES'}
        if filter_name != 'NONE':
            ext['filter'] = filter_name
        self.views[view_index] = ('meshopt', decoded, encoded, ext)
        self.report.append({'view': view_index, 'role': label, 'mode': 'ATTRIBUTES', 'filter': filter_name,
                            'stride': stride, 'count': count, 'raw': len(decoded), 'encoded': len(encoded)})

    def _encode_triangles(self, view_index, values: np.ndarray, index_size: int):
        encoded, triangles = mc.encode_index_buffer(values)
        if mc.decode_index_buffer(encoded, len(values)) != triangles:
            raise WebCopyError(f'triangle codec round trip failed for view {view_index}')
        before = values.reshape(-1, 3)
        after = np.asarray(triangles, np.int64).reshape(-1, 3)
        same = (after == before).all(1) | (after == before[:, [1, 2, 0]]).all(1) | (after == before[:, [2, 0, 1]]).all(1)
        if not same.all():
            raise WebCopyError(f'triangle codec changed a triangle in view {view_index}')
        decoded = after.astype('<u2' if index_size == 2 else '<u4').tobytes()
        ext = {'byteStride': index_size, 'count': int(len(values)), 'mode': 'TRIANGLES'}
        self.views[view_index] = ('meshopt', decoded, encoded, ext)
        self.report.append({'view': view_index, 'role': 'indices', 'mode': 'TRIANGLES', 'filter': 'NONE',
                            'stride': index_size, 'count': int(len(values)), 'raw': len(decoded), 'encoded': len(encoded)})

    def _encode_sequence(self, view_index, values: np.ndarray, index_size: int, label):
        decoded = values.astype('<u2' if index_size == 2 else '<u4').tobytes()
        encoded = mc.encode_index_sequence(values)
        if mc.decode_index_sequence(encoded, len(values)) != values.astype(np.int64).tolist():
            raise WebCopyError(f'index sequence round trip failed for view {view_index}')
        ext = {'byteStride': index_size, 'count': int(len(values)), 'mode': 'INDICES'}
        self.views[view_index] = ('meshopt', decoded, encoded, ext)
        self.report.append({'view': view_index, 'role': label, 'mode': 'INDICES', 'filter': 'NONE',
                            'stride': index_size, 'count': int(len(values)), 'raw': len(decoded), 'encoded': len(encoded)})

    @staticmethod
    def _exp(values: np.ndarray, bits: int):
        packed = mc.encode_filter_exp(values, bits)
        return packed, mc.decode_filter_exp(packed)

    def _plan_accessor(self, view_index, acc_index, acc, roles):
        gltf = self.gltf
        if len(roles) != 1 or not self._own(view_index, acc) or acc_index not in self.dense:
            self.views[view_index] = ('raw', view_bytes(gltf, self.binary, view_index))
            return
        role = next(iter(roles))
        values = self.dense[acc_index]
        count = acc['count']
        ctype = acc['componentType']
        view = gltf['bufferViews'][view_index]
        s = self.settings
        if isinstance(role, tuple) and role[0] == 'INDICES':
            vertex_count = gltf['accessors'][role[1]]['count']
            flat = values.reshape(-1).astype(np.int64)
            size = 2 if vertex_count <= 65535 else 4  # 8-bit indices widen: the codec needs 2 or 4 bytes
            acc['componentType'] = 5123 if size == 2 else 5125
            view.pop('byteStride', None)
            mode = next((p.get('mode', 4) for m in gltf['meshes'] for p in m['primitives'] if p.get('indices') == acc_index), 4)
            if mode == 4 and len(flat) % 3 == 0:
                self._encode_triangles(view_index, flat, size)
            else:
                self._encode_sequence(view_index, flat, size, 'indices')
            return
        view.pop('byteStride', None)
        bits_for = {'POSITION': s['position_bits'], 'NORMAL': s['normal_bits'],
                    'MORPH_POSITION': s['morph_position_bits'], 'MORPH_NORMAL': s['morph_normal_bits']}
        if role in bits_for and ctype == 5126 and acc['type'] == 'VEC3':
            packed, decoded = self._exp(values, bits_for[role])
            self._set_minmax(acc, decoded)
            self._encode_attr(view_index, packed, 12, count, 'EXPONENTIAL', decoded.astype('<f4').tobytes(), role.lower())
            return
        if role == 'TEXCOORD' and ctype == 5126 and acc['type'] == 'VEC2':
            if values.size and values.min() >= 0.0 and values.max() <= 1.0:
                # Unsigned short normalized (core glTF), on a grid of `texcoord_grid_bits`.
                step = 1 << (16 - s['texcoord_grid_bits'])
                levels = 65535 // step
                q = (np.round(values.astype(np.float64) * levels) * step).astype('<u2')
                acc['componentType'] = 5123
                acc['normalized'] = True
                acc.pop('min', None)
                acc.pop('max', None)
                self._encode_attr(view_index, q, 4, count, label='texcoord_u16')
            else:
                packed, decoded = self._exp(values, s['texcoord_bits'])
                self._encode_attr(view_index, packed, 8, count, 'EXPONENTIAL', decoded.astype('<f4').tobytes(), 'texcoord_exp')
            return
        if role == 'WEIGHTS' and ctype == 5126 and acc['type'] == 'VEC4':
            q = _quantize_weights(values)
            acc['componentType'] = 5123
            acc['normalized'] = True
            acc.pop('min', None)
            acc.pop('max', None)
            self._encode_attr(view_index, q, 8, count, label='weights_u16')
            return
        item = np.dtype(COMPONENT[ctype]).itemsize * WIDTH[acc['type']]
        if item % 4 == 0 and role in ('JOINTS', 'COLOR', 'TEXCOORD', 'WEIGHTS', 'POSITION', 'NORMAL', 'TANGENT'):
            self._encode_attr(view_index, values.astype(values.dtype.newbyteorder('<')), item, count, label=role.lower())
            return
        self.views[view_index] = ('raw', view_bytes(gltf, self.binary, view_index))

    def _plan_sparse_indices(self, view_index, acc_index, acc):
        sp = acc['sparse']
        idx, _ = self.sparse[acc_index]
        if sp['indices'].get('byteOffset', 0):
            raise WebCopyError('sparse indices with a byteOffset are not supported')
        size = 2 if (idx.size == 0 or int(idx.max()) <= 65535) else 4
        sp['indices']['componentType'] = 5123 if size == 2 else 5125
        self._encode_sequence(view_index, idx, size, 'sparse_indices')

    def _plan_sparse_values(self, view_index, acc_index, acc, roles):
        sp = acc['sparse']
        idx, vals = self.sparse[acc_index]
        role = next(iter(roles)) if len(roles) == 1 else None
        if sp['values'].get('byteOffset', 0):
            raise WebCopyError('sparse values with a byteOffset are not supported')
        if acc['componentType'] != 5126 or acc['type'] != 'VEC3' \
                or role not in ('MORPH_POSITION', 'MORPH_NORMAL', 'POSITION', 'NORMAL'):
            item = vals.dtype.itemsize * vals.shape[1]
            raw = vals.astype(vals.dtype.newbyteorder('<')).tobytes()
            if item % 4:
                self.views[view_index] = ('raw', raw)
            else:
                self._encode_attr(view_index, vals, item, sp['count'], label='sparse_other')
            return
        bits = self.settings['morph_position_bits'] if role.endswith('POSITION') else self.settings['morph_normal_bits']
        packed, decoded = self._exp(vals, bits)
        if 'min' in acc or role.endswith('POSITION'):
            # min/max describe the dense result: the base (zeros without a base view) with the
            # rounded sparse values written over it.
            base = self.dense.get(acc_index)
            base = np.zeros((acc['count'], 3), np.float32) if base is None else base.astype(np.float32).copy()
            base[idx] = decoded
            self._set_minmax(acc, base)
        self._encode_attr(view_index, packed, 12, sp['count'], 'EXPONENTIAL', decoded.astype('<f4').tobytes(),
                          'sparse_' + role.lower())

    @staticmethod
    def _set_minmax(acc, decoded: np.ndarray):
        if decoded.size == 0:
            return
        acc['min'] = [float(x) for x in decoded.min(axis=0)]
        acc['max'] = [float(x) for x in decoded.max(axis=0)]

    def assemble(self):
        """New BIN chunk (buffer 0) and the meshopt fallback buffer (buffer 1)."""
        gltf = self.gltf
        blob = bytearray()
        fallback_size = 0
        verify = []
        keep = []
        for i, entry in enumerate(self.views):
            if entry is None:
                keep.append(None)
                continue
            view = gltf['bufferViews'][i]
            if entry[0] == 'raw':
                blob += b'\0' * (-len(blob) % 16)
                view['buffer'] = 0
                view['byteOffset'] = len(blob)
                view['byteLength'] = len(entry[1])
                blob += entry[1]
            else:
                _, decoded, encoded, ext = entry
                blob += b'\0' * (-len(blob) % 4)
                ext = {'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(encoded), **ext}
                blob += encoded
                fallback_size += -fallback_size % 16
                view['buffer'] = 1
                view['byteOffset'] = fallback_size
                view['byteLength'] = len(decoded)
                fallback_size += len(decoded)
                view.setdefault('extensions', {})['EXT_meshopt_compression'] = ext
                verify.append({'view': i, 'mode': ext['mode'], 'filter': ext.get('filter', 'NONE'),
                               'count': ext['count'], 'stride': ext['byteStride'],
                               'sha256': hashlib.sha256(decoded).hexdigest()})
            keep.append(i)
        # Drop accessors nothing uses (morph normals left out), then views nothing uses, and
        # renumber the references.
        referenced = self.referenced_accessors()
        acc_remap = {}
        accessors = []
        for old, acc in enumerate(gltf['accessors']):
            if old in referenced:
                acc_remap[old] = len(accessors)
                accessors.append(acc)
        gltf['accessors'] = accessors
        for mesh in gltf.get('meshes', []):
            for prim in mesh['primitives']:
                prim['attributes'] = {k: acc_remap[v] for k, v in prim['attributes'].items()}
                if 'indices' in prim:
                    prim['indices'] = acc_remap[prim['indices']]
                if 'targets' in prim:
                    prim['targets'] = [{k: acc_remap[v] for k, v in t.items()} for t in prim['targets']]
        for skin in gltf.get('skins', []):
            if 'inverseBindMatrices' in skin:
                skin['inverseBindMatrices'] = acc_remap[skin['inverseBindMatrices']]
        for anim in gltf.get('animations', []):
            for sampler in anim.get('samplers', []):
                sampler['input'] = acc_remap[sampler['input']]
                sampler['output'] = acc_remap[sampler['output']]
        remap = {}
        views = []
        for old, entry in enumerate(keep):
            if entry is None:
                continue
            remap[old] = len(views)
            views.append(gltf['bufferViews'][old])
        gltf['bufferViews'] = views
        for acc in gltf['accessors']:
            if 'bufferView' in acc:
                acc['bufferView'] = remap[acc['bufferView']]
            if 'sparse' in acc:
                acc['sparse']['indices']['bufferView'] = remap[acc['sparse']['indices']['bufferView']]
                acc['sparse']['values']['bufferView'] = remap[acc['sparse']['values']['bufferView']]
        for img in gltf.get('images', []):
            if 'bufferView' in img:
                img['bufferView'] = remap[img['bufferView']]
        for item in verify:
            item['view'] = remap[item['view']]
        blob += b'\0' * (-len(blob) % 4)
        gltf['buffers'] = [{'byteLength': len(blob)}]
        if fallback_size:
            fallback_size += -fallback_size % 4
            gltf['buffers'].append({'byteLength': fallback_size, 'extensions': {'EXT_meshopt_compression': {'fallback': True}}})
            _require(gltf, 'EXT_meshopt_compression')
        return bytes(blob), verify


def _primitive_accessors(prim: dict) -> list:
    accs = list(prim['attributes'].values()) + [a for t in prim.get('targets', []) for a in t.values()]
    if 'indices' in prim:
        accs.append(prim['indices'])
    return accs


def _quantize_weights(values: np.ndarray) -> np.ndarray:
    w = np.clip(values.astype(np.float64), 0, None)
    sums = w.sum(axis=1, keepdims=True)
    sums[sums == 0] = 1
    w = w / sums
    q = np.round(w * 65535).astype(np.int64)
    # Give the rounding error to each vertex's largest weight, so the sum stays exactly 65535.
    error = 65535 - q.sum(axis=1)
    largest = q.argmax(axis=1)
    q[np.arange(len(q)), largest] += error
    zero_rows = values.sum(axis=1) == 0
    q[zero_rows] = 0
    return q.astype('<u2')


def _require(gltf: dict, name: str):
    for key in ('extensionsUsed', 'extensionsRequired'):
        names = gltf.setdefault(key, [])
        if name not in names:
            names.append(name)


# ── textures ─────────────────────────────────────────────────────────────

def texture_slots(gltf: dict) -> dict:
    """image index → set of material slot names that read it."""
    usage = {}

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, dict) and 'index' in value and key.endswith('Texture'):
                    tex = gltf['textures'][value['index']]
                    source = tex.get('source', (tex.get('extensions') or {}).get('KHR_texture_basisu', {}).get('source'))
                    usage.setdefault(source, set()).add(key)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(gltf.get('materials', []))
    return usage


def encode_ktx2(png_path: Path, out_path: Path, *, codec: str, linear: bool, alpha: bool, ktx: str,
                etc1s_quality: int = 255, uastc_rdo: float = 1.0, origin: str | None = None):
    """`origin='bottom-left'` stores the picture flipped (KTXorientation «ru»), for textures that
    three.js would load from a PNG with flipY (the room's); glTF textures keep the default."""
    fmt = ('R8G8B8A8' if alpha else 'R8G8B8') + ('_UNORM' if linear else '_SRGB')
    cmd = [ktx, 'create', '--format', fmt, '--assign-tf', 'linear' if linear else 'srgb',
           '--generate-mipmap', '--threads', '1']
    if origin:
        cmd += ['--convert-texcoord-origin', origin]
    if codec == 'etc1s':
        cmd += ['--encode', 'basis-lz', '--clevel', '4', '--qlevel', str(etc1s_quality)]
    else:
        cmd += ['--encode', 'uastc', '--uastc-quality', '2']
        if uastc_rdo > 0:
            cmd += ['--uastc-rdo', '--uastc-rdo-l', str(uastc_rdo), '--uastc-rdo-m']
        cmd += ['--zstd', '18']
    cmd += [str(png_path), str(out_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise WebCopyError(f'ktx create failed for {png_path.name}: {result.stderr.strip() or result.stdout.strip()}')
    return out_path.read_bytes()


def encode_picture(pic, work: Path, name: str, **options) -> bytes:
    """KTX2 bytes for a Pillow picture. Encodings are kept in WORK/cache by the PNG's hash and
    the options, so a rebuild with the same --keep-work folder skips unchanged pictures."""
    png = work / f'{name}.png'
    pic.save(png, optimize=False)
    key = hashlib.sha256(png.read_bytes() + json.dumps(options, sort_keys=True).encode()
                         + tool_version(options['ktx']).encode()).hexdigest()[:24]
    cache = work / 'cache'
    cache.mkdir(exist_ok=True)
    hit = cache / f'{key}.ktx2'
    if hit.exists():
        return hit.read_bytes()
    data = encode_ktx2(png, work / f'{name}.ktx2', **options)
    hit.write_bytes(data)
    return data


def prepare_image(raw: bytes, max_side: int, keep_alpha: bool | None = None):
    pic = Image.open(io.BytesIO(raw))
    has_alpha = pic.mode in ('RGBA', 'LA') or (pic.mode == 'P' and 'transparency' in pic.info)
    pic = pic.convert('RGBA' if has_alpha else 'RGB')
    if has_alpha and keep_alpha is not False:
        # An alpha channel that is fully opaque costs a second ETC1S slice for nothing.
        if np.asarray(pic)[..., 3].min() == 255:
            pic = pic.convert('RGB')
            has_alpha = False
    longest = max(pic.size)
    if longest > max_side:
        scale = max_side / longest
        size = (max(4, round(pic.width * scale / 4) * 4), max(4, round(pic.height * scale / 4) * 4))
        pic = pic.resize(size, Image.LANCZOS)
    return pic, has_alpha


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


_VERSIONS = {}


def tool_version(ktx: str) -> str:
    if ktx in _VERSIONS:
        return _VERSIONS[ktx]
    try:
        _VERSIONS[ktx] = subprocess.run([ktx, '--version'], capture_output=True, text=True).stdout.strip()
    except OSError:
        _VERSIONS[ktx] = ''
    return _VERSIONS[ktx]
