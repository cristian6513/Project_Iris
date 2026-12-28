"""EXT_meshopt_compression encoders (and reference decoders) in plain Python + numpy.

Byte-compatible with meshoptimizer's decoder (the copy three.js ships in
examples/jsm/libs/meshopt_decoder.module.js, meshoptimizer 0.18):

* vertex codec, version 0 (glTF mode ATTRIBUTES);
* index sequence codec, version 1 (glTF mode INDICES);
* the exponential filter (glTF filter EXPONENTIAL), shared exponent per vector.

The format is the one documented in the EXT_meshopt_compression specification and in
meshoptimizer's vertexcodec.cpp / indexcodec.cpp / vertexfilter.cpp. The decoders here are
straight ports used to prove every stream round-trips before it is written; the build script
also checks the result with three.js' own decoder (verify_web_avatar.mjs).
"""
from __future__ import annotations

import numpy as np

VERTEX_HEADER = 0xA0  # vertex codec, version 0
SEQUENCE_HEADER = 0xD1  # index sequence codec, version 1
BYTE_GROUP = 16
BLOCK_BYTES = 8192
BLOCK_MAX = 256
TAIL_MIN = 32


def vertex_block_size(stride: int) -> int:
    size = (BLOCK_BYTES // stride) & ~(BYTE_GROUP - 1)
    return min(size, BLOCK_MAX)


def _zigzag8(delta: np.ndarray) -> np.ndarray:
    d = delta.astype(np.int16)
    d = np.where(d > 127, d - 256, d)  # as signed 8-bit
    return (((d << 1) ^ (d >> 7)) & 0xFF).astype(np.uint8)


def _unzigzag8(v: int) -> int:
    return (-(v & 1) ^ (v >> 1)) & 0xFF


def encode_vertex_buffer(data: bytes, count: int, stride: int) -> bytes:
    """meshopt_encodeVertexBuffer (version 0)."""
    assert stride > 0 and stride <= 256 and stride % 4 == 0, stride
    raw = np.frombuffer(data, dtype=np.uint8)
    assert raw.size == count * stride, (raw.size, count, stride)
    verts = raw.reshape(count, stride) if count else raw.reshape(0, stride)
    out = bytearray([VERTEX_HEADER])
    block = vertex_block_size(stride)
    last = verts[0].copy() if count else np.zeros(stride, np.uint8)
    first = last.copy()
    offset = 0
    while offset < count:
        n = min(block, count - offset)
        chunk = verts[offset:offset + n]
        aligned = (n + BYTE_GROUP - 1) & ~(BYTE_GROUP - 1)
        prev = np.vstack([last[None, :], chunk[:-1]])
        deltas = _zigzag8((chunk.astype(np.int16) - prev.astype(np.int16)) & 0xFF)  # (n, stride)
        padded = np.zeros((aligned, stride), np.uint8)
        padded[:n] = deltas
        streams = padded.T  # (stride, aligned)
        groups = streams.reshape(stride, aligned // BYTE_GROUP, BYTE_GROUP)
        # Size of each encoding per group; pick the smallest (0 bits only when all zero).
        zero = ~groups.any(axis=2)
        size2 = 4 + (groups >= 3).sum(axis=2)
        size4 = 8 + (groups >= 15).sum(axis=2)
        mode = np.where(zero, 0, np.where(size2 <= np.minimum(size4, 16), 1, np.where(size4 <= 16, 2, 3)))
        g_count = aligned // BYTE_GROUP
        header_size = (g_count + 3) // 4
        group_list = groups.tolist()
        mode_list = mode.tolist()
        for k in range(stride):
            modes = mode_list[k]
            header = bytearray(header_size)
            for g, m in enumerate(modes):
                header[g // 4] |= m << ((g % 4) * 2)
            out += header
            for g, m in enumerate(modes):
                if m == 0:
                    continue
                values = group_list[k][g]
                if m == 3:
                    out += bytes(values)
                    continue
                bits = 2 if m == 1 else 4
                sentinel = (1 << bits) - 1
                per = 8 // bits
                for i in range(0, BYTE_GROUP, per):
                    byte = 0
                    for v in values[i:i + per]:
                        byte = (byte << bits) | (sentinel if v >= sentinel else v)
                    out.append(byte)
                out += bytes(v for v in values if v >= sentinel)
        last = chunk[-1].copy()
        offset += n
    tail = max(stride, TAIL_MIN)
    out += bytes(tail - stride)
    out += first.tobytes()
    return bytes(out)


def decode_vertex_buffer(buf: bytes, count: int, stride: int) -> bytes:
    """meshopt_decodeVertexBuffer, version 0 (reference port, for verification)."""
    assert buf[0] & 0xF0 == 0xA0 and buf[0] & 0x0F == 0, 'bad vertex header'
    end = len(buf)
    last = list(buf[end - stride:end])
    block = vertex_block_size(stride)
    out = bytearray(count * stride)
    pos = 1
    offset = 0
    while offset < count:
        n = min(block, count - offset)
        aligned = (n + BYTE_GROUP - 1) & ~(BYTE_GROUP - 1)
        for k in range(stride):
            g_count = aligned // BYTE_GROUP
            header_size = (g_count + 3) // 4
            header = buf[pos:pos + header_size]
            pos += header_size
            values = []
            for g in range(g_count):
                m = (header[g // 4] >> ((g % 4) * 2)) & 3
                if m == 0:
                    values += [0] * BYTE_GROUP
                elif m == 3:
                    values += list(buf[pos:pos + BYTE_GROUP])
                    pos += BYTE_GROUP
                else:
                    bits = 2 if m == 1 else 4
                    sentinel = (1 << bits) - 1
                    fixed = BYTE_GROUP * bits // 8
                    var = pos + fixed
                    for i in range(fixed):
                        byte = buf[pos + i]
                        for _ in range(8 // bits):
                            enc = byte >> (8 - bits)
                            byte = (byte << bits) & 0xFF
                            if enc == sentinel:
                                values.append(buf[var])
                                var += 1
                            else:
                                values.append(enc)
                    pos = var
            p = last[k]
            for i in range(n):
                p = (_unzigzag8(values[i]) + p) & 0xFF
                out[(offset + i) * stride + k] = p
            last[k] = p
        offset += n
    tail = max(stride, TAIL_MIN)
    assert end - pos == tail, ('tail mismatch', end - pos, tail)
    return bytes(out)


def _vbyte(value: int, out: bytearray) -> None:
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)


def encode_index_sequence(indices: np.ndarray) -> bytes:
    """meshopt_encodeIndexSequence (version 1)."""
    out = bytearray([SEQUENCE_HEADER])
    last = [0, 0]
    current = 0
    for index in indices.astype(np.int64).tolist():
        cd = index - last[current]
        if abs(cd) >= 30:
            current ^= 1
        d = (index - last[current]) & 0xFFFFFFFF
        v = ((d << 1) ^ (0xFFFFFFFF if d & 0x80000000 else 0)) & 0xFFFFFFFF
        _vbyte(((v << 1) | current) & 0xFFFFFFFF, out)
        last[current] = index
    out += bytes(4)
    return bytes(out)


def decode_index_sequence(buf: bytes, count: int) -> list[int]:
    assert buf[0] & 0xF0 == 0xD0 and buf[0] & 0x0F <= 1, 'bad sequence header'
    pos = 1
    last = [0, 0]
    out = []
    for _ in range(count):
        v = 0
        shift = 0
        while True:
            byte = buf[pos]
            pos += 1
            v |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                break
        current = v & 1
        v >>= 1
        d = ((v >> 1) ^ (0xFFFFFFFF if v & 1 else 0)) & 0xFFFFFFFF
        index = (last[current] + d) & 0xFFFFFFFF
        last[current] = index
        out.append(index)
    assert len(buf) - pos == 4, 'sequence tail mismatch'
    return out


INDEX_HEADER = 0xE1  # triangle index codec, version 1
# Any table works (the stream carries it); entry 0 must be 0x00 and no nibble may be 15.
CODEAUX_TABLE = bytes([0x00, 0x76, 0x87, 0x56, 0x67, 0x78, 0xA9, 0x86, 0x65, 0x89, 0x68, 0x98, 0x01, 0x69, 0x00, 0x00])
_ORDER = ((0, 1, 2), (1, 2, 0), (2, 0, 1))


def _zz32(index: int, last: int, out: bytearray) -> None:
    d = (index - last) & 0xFFFFFFFF
    _vbyte(((d << 1) ^ (0xFFFFFFFF if d & 0x80000000 else 0)) & 0xFFFFFFFF, out)


def encode_index_buffer(indices: np.ndarray):
    """meshopt_encodeIndexBuffer (version 1). Returns (stream, triangles as the decoder writes
    them): each triangle keeps its winding but may start at another corner."""
    idx = [int(v) for v in np.asarray(indices).reshape(-1).tolist()]
    assert len(idx) % 3 == 0
    code = bytearray()
    data = bytearray()
    out = []
    edges = [[0xFFFFFFFF, 0xFFFFFFFF] for _ in range(16)]
    verts = [0xFFFFFFFF] * 16
    eo = vo = 0
    nxt = last = 0
    fecmax = 13
    table = list(CODEAUX_TABLE)

    def edge_find(a, b, c):
        for i in range(16):
            e0, e1 = edges[(eo - 1 - i) & 15]
            if e0 == a and e1 == b:
                return (i << 2) | 0
            if e0 == b and e1 == c:
                return (i << 2) | 1
            if e0 == c and e1 == a:
                return (i << 2) | 2
        return -1

    def vert_find(v):
        for i in range(16):
            if verts[(vo - 1 - i) & 15] == v:
                return i
        return -1

    for t in range(0, len(idx), 3):
        tri = idx[t:t + 3]
        fer = edge_find(*tri)
        if fer >= 0 and (fer >> 2) < 15:
            order = _ORDER[fer & 3]
            a, b, c = tri[order[0]], tri[order[1]], tri[order[2]]
            fe = fer >> 2
            fc = vert_find(c)
            if 1 <= fc < fecmax:
                fec = fc
            elif c == nxt:
                fec = 0
                nxt += 1
            else:
                fec = 15
            if fec == 15:
                if c + 1 == last:
                    fec, last = 13, c
                elif c == last + 1:
                    fec, last = 14, c
            code.append((fe << 4) | fec)
            if fec == 15:
                _zz32(c, last, data)
                last = c
            if fec == 0 or fec >= fecmax:
                verts[vo] = c
                vo = (vo + 1) & 15
            edges[eo] = [c, b]
            eo = (eo + 1) & 15
            edges[eo] = [a, c]
            eo = (eo + 1) & 15
        else:
            rotation = 1 if tri[1] == nxt else (2 if tri[2] == nxt else 0)
            order = _ORDER[rotation]
            a, b, c = tri[order[0]], tri[order[1]], tri[order[2]]
            reset = False
            if a == 0 and b == 1 and c == 2 and nxt > 0:
                reset = True
                nxt = 0
                verts = [0xFFFFFFFF] * 16
            fb = vert_find(b)
            fc = vert_find(c)
            if a == nxt:
                fea = 0
                nxt += 1
            else:
                fea = 15
            if 0 <= fb < 14:
                feb = fb + 1
            elif b == nxt:
                feb = 0
                nxt += 1
            else:
                feb = 15
            if 0 <= fc < 14:
                fec = fc + 1
            elif c == nxt:
                fec = 0
                nxt += 1
            else:
                fec = 15
            codeaux = (feb << 4) | fec
            aux_index = table.index(codeaux) if codeaux in table[:14] else -1
            if fea == 0 and 0 <= aux_index < 14 and not reset:
                code.append(0xF0 | aux_index)
            else:
                code.append(0xF0 | 14 | (1 if fea == 15 else 0))
                data.append(codeaux)
            if fea == 15:
                _zz32(a, last, data)
                last = a
            if feb == 15:
                _zz32(b, last, data)
                last = b
            if fec == 15:
                _zz32(c, last, data)
                last = c
            if fea in (0, 15):
                verts[vo] = a
                vo = (vo + 1) & 15
            if feb in (0, 15):
                verts[vo] = b
                vo = (vo + 1) & 15
            if fec in (0, 15):
                verts[vo] = c
                vo = (vo + 1) & 15
            edges[eo] = [b, a]
            eo = (eo + 1) & 15
            edges[eo] = [c, b]
            eo = (eo + 1) & 15
            edges[eo] = [a, c]
            eo = (eo + 1) & 15
        out.extend((a, b, c))
    stream = bytes([INDEX_HEADER]) + bytes(code) + bytes(data) + CODEAUX_TABLE
    return stream, out


def decode_index_buffer(buf: bytes, count: int) -> list[int]:
    """meshopt_decodeIndexBuffer, version 1 (reference port, for verification)."""
    assert buf[0] & 0xF0 == 0xE0 and buf[0] & 0x0F <= 1, 'bad index header'
    fecmax = 13 if buf[0] & 0x0F >= 1 else 15
    end = len(buf) - 16
    table = buf[end:]
    code = 1
    data = 1 + count // 3
    edges = [[0, 0] for _ in range(16)]
    verts = [0] * 16
    eo = vo = 0
    nxt = last = 0
    out = []

    def vbyte():
        nonlocal data
        v = 0
        shift = 0
        while True:
            byte = buf[data]
            data += 1
            v |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return v

    def dindex():
        v = vbyte()
        d = ((v >> 1) ^ (0xFFFFFFFF if v & 1 else 0)) & 0xFFFFFFFF
        return (last + d) & 0xFFFFFFFF

    def push_v(v, cond=True):
        nonlocal vo
        verts[vo] = v
        if cond:
            vo = (vo + 1) & 15

    def push_e(a, b):
        nonlocal eo
        edges[eo] = [a, b]
        eo = (eo + 1) & 15

    for _ in range(count // 3):
        codetri = buf[code]
        code += 1
        if codetri < 0xF0:
            fe = codetri >> 4
            a, b = edges[(eo - 1 - fe) & 15]
            fec = codetri & 15
            if fec < fecmax:
                c = nxt if fec == 0 else verts[(vo - 1 - fec) & 15]
                if fec == 0:
                    nxt += 1
                out.extend((a, b, c))
                push_v(c, fec == 0)
            else:
                c = (last + (-1 if fec == 13 else 1)) & 0xFFFFFFFF if fec != 15 else dindex()
                last = c
                out.extend((a, b, c))
                push_v(c)
            push_e(c, b)
            push_e(a, c)
        else:
            if codetri < 0xFE:
                codeaux = table[codetri & 15]
                feb, fec = codeaux >> 4, codeaux & 15
                a = nxt
                nxt += 1
                b = nxt if feb == 0 else verts[(vo - feb) & 15]
                if feb == 0:
                    nxt += 1
                c = nxt if fec == 0 else verts[(vo - fec) & 15]
                if fec == 0:
                    nxt += 1
                out.extend((a, b, c))
                push_v(a)
                push_v(b, feb == 0)
                push_v(c, fec == 0)
            else:
                codeaux = buf[data]
                data += 1
                fea = 0 if codetri == 0xFE else 15
                feb, fec = codeaux >> 4, codeaux & 15
                if codeaux == 0:
                    nxt = 0
                a = 0
                if fea == 0:
                    a = nxt
                    nxt += 1
                if feb == 0:
                    b = nxt
                    nxt += 1
                else:
                    b = verts[(vo - feb) & 15]
                if fec == 0:
                    c = nxt
                    nxt += 1
                else:
                    c = verts[(vo - fec) & 15]
                if fea == 15:
                    a = last = dindex()
                if feb == 15:
                    b = last = dindex()
                if fec == 15:
                    c = last = dindex()
                out.extend((a, b, c))
                push_v(a)
                push_v(b, feb in (0, 15))
                push_v(c, fec in (0, 15))
            push_e(b, a)
            push_e(c, b)
            push_e(a, c)
    assert data == end, ('index stream size mismatch', data, end)
    return out


def encode_filter_exp(values: np.ndarray, bits: int) -> np.ndarray:
    """meshopt_encodeFilterExp (0.18: one exponent shared by each vector). Returns uint32 (count, n)."""
    assert 1 <= bits <= 24
    v = np.asarray(values, dtype=np.float32).astype(np.float64)
    _, e = np.frexp(v)
    e = np.where(v == 0, -100, e)
    exp = e.max(axis=1, keepdims=True) - (bits - 1)
    exp = np.maximum(exp, -100 - (bits - 1))
    m = np.trunc(np.ldexp(v, -exp) + np.where(v >= 0, 0.5, -0.5)).astype(np.int64)
    packed = (m & 0xFFFFFF) | ((exp.astype(np.int64) & 0xFF) << 24)
    return packed.astype(np.uint32)


def decode_filter_exp(packed: np.ndarray) -> np.ndarray:
    p = packed.astype(np.uint32).astype(np.int64)
    e = (p >> 24).astype(np.int64)
    e = np.where(e >= 128, e - 256, e)
    m = p & 0xFFFFFF
    m = np.where(m >= 1 << 23, m - (1 << 24), m)
    return (m.astype(np.float64) * np.ldexp(1.0, e)).astype(np.float32)
