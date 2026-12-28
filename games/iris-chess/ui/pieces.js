/** Geometría procedural de piezas «Iris» (torno, loft, adornos). Original, no Staunton. */

const SEGMENTS = { iris: 36, cristal: 44, neon: 32, facetas: 8 };
const STYLES = ['iris', 'cristal', 'neon', 'facetas'];

/** Escala / detalle por estilo (silueta distinta). */
const STYLE = {
  iris:    { baseR: 1.00, tall: 1.00, waist: 1.00, collar: 1.00, soft: true, segs: 36, tip: 1.00 },
  cristal: { baseR: 0.92, tall: 1.08, waist: 0.88, collar: 1.06, soft: true, segs: 44, tip: 1.10 },
  neon:    { baseR: 0.90, tall: 1.02, waist: 0.78, collar: 1.18, soft: true, segs: 32, tip: 1.05 },
  facetas: { baseR: 1.04, tall: 0.98, waist: 1.05, collar: 0.95, soft: false, segs: 8, tip: 0.95 },
};

function lathe(profile, segments, soft = true) {
  const rings = profile.length;
  const positions = new Float32Array(rings * (segments + 1) * 3);
  const normals = new Float32Array(positions.length);
  const indices = [];
  const ny = new Float32Array(rings);
  const nr = new Float32Array(rings);
  for (let i = 0; i < rings; i++) {
    const i0 = Math.max(0, i - 1), i1 = Math.min(rings - 1, i + 1);
    const dy = profile[i1][0] - profile[i0][0];
    const dr = profile[i1][1] - profile[i0][1];
    let nY = -dr, nR = dy;
    const len = Math.hypot(nY, nR) || 1;
    ny[i] = nY / len;
    nr[i] = nR / len;
    if (profile[i][1] < 1e-4) { ny[i] = i === 0 ? -1 : 1; nr[i] = 0; }
  }
  let p = 0;
  for (let i = 0; i < rings; i++) {
    const [y, r] = profile[i];
    for (let s = 0; s <= segments; s++) {
      const a = (s / segments) * Math.PI * 2;
      const c = Math.cos(a), si = Math.sin(a);
      positions[p] = c * r;
      positions[p + 1] = y;
      positions[p + 2] = si * r;
      if (soft) {
        normals[p] = c * nr[i];
        normals[p + 1] = ny[i];
        normals[p + 2] = si * nr[i];
      } else {
        // Flat per-segment radial (faceted look).
        const mid = ((s + 0.5) / segments) * Math.PI * 2;
        normals[p] = Math.cos(mid);
        normals[p + 1] = 0.08;
        normals[p + 2] = Math.sin(mid);
      }
      p += 3;
    }
  }
  const stride = segments + 1;
  for (let i = 0; i < rings - 1; i++) {
    for (let s = 0; s < segments; s++) {
      const a = i * stride + s, b = a + stride;
      indices.push(a, b, a + 1, a + 1, b, b + 1);
    }
  }
  return { positions, normals, indices: new Uint16Array(indices) };
}

function mergeMeshes(parts) {
  const list = parts.filter(Boolean);
  let vCount = 0, iCount = 0;
  for (const m of list) { vCount += m.positions.length / 3; iCount += m.indices.length; }
  const positions = new Float32Array(vCount * 3);
  const normals = new Float32Array(vCount * 3);
  const indices = vCount > 65535
    ? (() => { throw new Error('mesh > 65535 verts'); })()
    : new Uint16Array(iCount);
  let vo = 0, io = 0, vBase = 0;
  for (const m of list) {
    positions.set(m.positions, vo);
    normals.set(m.normals, vo);
    for (let i = 0; i < m.indices.length; i++) indices[io + i] = m.indices[i] + vBase;
    vo += m.positions.length;
    io += m.indices.length;
    vBase += m.positions.length / 3;
  }
  return { positions, normals, indices };
}

function xform(mesh, { tx = 0, ty = 0, tz = 0, sx = 1, sy = 1, sz = 1, ry = 0 } = {}) {
  const c = Math.cos(ry), s = Math.sin(ry);
  const pos = new Float32Array(mesh.positions.length);
  const nrm = new Float32Array(mesh.normals.length);
  for (let i = 0; i < mesh.positions.length; i += 3) {
    let x = mesh.positions[i] * sx;
    let y = mesh.positions[i + 1] * sy;
    let z = mesh.positions[i + 2] * sz;
    const xr = x * c + z * s;
    const zr = -x * s + z * c;
    pos[i] = xr + tx; pos[i + 1] = y + ty; pos[i + 2] = zr + tz;
    let nx = mesh.normals[i], ny = mesh.normals[i + 1], nz = mesh.normals[i + 2];
    // Approximate normal transform (uniform-ish scale + Y rot).
    nx /= Math.max(sx, 1e-6); ny /= Math.max(sy, 1e-6); nz /= Math.max(sz, 1e-6);
    const nnx = nx * c + nz * s;
    const nnz = -nx * s + nz * c;
    const len = Math.hypot(nnx, ny, nnz) || 1;
    nrm[i] = nnx / len; nrm[i + 1] = ny / len; nrm[i + 2] = nnz / len;
  }
  return { positions: pos, normals: nrm, indices: mesh.indices };
}

function sphere(radius, slices, stacks, soft = true) {
  const positions = [];
  const normals = [];
  const indices = [];
  for (let i = 0; i <= stacks; i++) {
    const v = i / stacks;
    const phi = v * Math.PI;
    const y = Math.cos(phi) * radius;
    const r = Math.sin(phi) * radius;
    for (let j = 0; j <= slices; j++) {
      const u = j / slices;
      const th = u * Math.PI * 2;
      const x = Math.cos(th) * r, z = Math.sin(th) * r;
      positions.push(x, y, z);
      if (soft) {
        const len = Math.hypot(x, y, z) || 1;
        normals.push(x / len, y / len, z / len);
      } else {
        const thm = ((j + 0.5) / slices) * Math.PI * 2;
        const phm = ((i + 0.5) / stacks) * Math.PI;
        normals.push(Math.cos(thm) * Math.sin(phm), Math.cos(phm), Math.sin(thm) * Math.sin(phm));
      }
    }
  }
  const stride = slices + 1;
  for (let i = 0; i < stacks; i++) {
    for (let j = 0; j < slices; j++) {
      const a = i * stride + j, b = a + stride;
      indices.push(a, b, a + 1, a + 1, b, b + 1);
    }
  }
  return { positions: new Float32Array(positions), normals: new Float32Array(normals), indices: new Uint16Array(indices) };
}

function boxMesh(sx, sy, sz) {
  const x = sx / 2, y = sy / 2, z = sz / 2;
  const P = [
    -x, -y, z, x, -y, z, x, y, z, -x, y, z,
    -x, -y, -z, -x, y, -z, x, y, -z, x, -y, -z,
    -x, y, -z, -x, y, z, x, y, z, x, y, -z,
    -x, -y, -z, x, -y, -z, x, -y, z, -x, -y, z,
    x, -y, -z, x, y, -z, x, y, z, x, -y, z,
    -x, -y, -z, -x, -y, z, -x, y, z, -x, y, -z,
  ];
  const N = [
    0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1,
    0, 0, -1, 0, 0, -1, 0, 0, -1, 0, 0, -1,
    0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0,
    0, -1, 0, 0, -1, 0, 0, -1, 0, 0, -1, 0,
    1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0,
    -1, 0, 0, -1, 0, 0, -1, 0, 0, -1, 0, 0,
  ];
  const I = [];
  for (let f = 0; f < 6; f++) {
    const o = f * 4;
    I.push(o, o + 1, o + 2, o, o + 2, o + 3);
  }
  return { positions: new Float32Array(P), normals: new Float32Array(N), indices: new Uint16Array(I) };
}

/** Disco suave para sombra de contacto (y≈0). */
function contactShadow(radius = 0.34, segs = 20) {
  const positions = [0, 0.01, 0];
  const normals = [0, 1, 0];
  for (let s = 0; s <= segs; s++) {
    const a = (s / segs) * Math.PI * 2;
    positions.push(Math.cos(a) * radius, 0.01, Math.sin(a) * radius);
    normals.push(0, 1, 0);
  }
  const indices = [];
  for (let s = 1; s <= segs; s++) indices.push(0, s, s + 1);
  return { positions: new Float32Array(positions), normals: new Float32Array(normals), indices: new Uint16Array(indices) };
}

/** Base compartida: plinto biselado + anillo + cuello. */
function ornateBase(st, hEnd = 0.28) {
  const s = STYLE[st];
  const segs = s.segs;
  const soft = s.soft;
  const B = s.baseR, W = s.waist, C = s.collar;
  const profile = [
    [0.00, 0.30 * B],
    [0.02, 0.33 * B],
    [0.05, 0.34 * B], // plinto
    [0.07, 0.30 * B], // bisel
    [0.09, 0.28 * B],
    [0.11, 0.31 * B * C], // anillo
    [0.13, 0.27 * B],
    [0.16, 0.22 * B * W],
    [0.20, 0.19 * B * W],
    [hEnd, 0.18 * B * W],
    [hEnd + 0.002, 0], // tapa: sin ella se ve el tablero a través de la pieza
  ];
  return lathe(profile, segs, soft);
}

function beadRing(y, r, tube, segs, soft) {
  // Small torus via lathe of a circle offset.
  const ring = [];
  const steps = soft ? 10 : 4;
  for (let i = 0; i <= steps; i++) {
    const a = (i / steps) * Math.PI * 2;
    ring.push([y + Math.sin(a) * tube, r + Math.cos(a) * tube]);
  }
  return lathe(ring, segs, soft);
}

function pawnMesh(st) {
  const s = STYLE[st];
  const segs = s.segs, soft = s.soft;
  const B = s.baseR, W = s.waist, C = s.collar, T = s.tall;
  const base = ornateBase(st, 0.26 * T);
  const stem = lathe([
    [0.26 * T, 0.17 * B * W],
    [0.38 * T, 0.15 * B * W],
    [0.48 * T, 0.16 * B * W],
    [0.52 * T, 0.22 * B * C], // collar
    [0.56 * T, 0.20 * B * C],
    [0.58 * T, 0.14 * B * W],
  ], segs, soft);
  const headR = 0.145 * B * (st === 'cristal' ? 0.92 : st === 'neon' ? 0.88 : 1);
  const head = xform(sphere(headR, segs, Math.max(8, segs >> 1), soft), { ty: 0.58 * T + headR * 0.85 });
  const parts = [base, stem, head];
  if (st === 'cristal' || st === 'iris') {
    parts.push(beadRing(0.52 * T, 0.20 * B * C, 0.018, segs, soft));
  }
  if (st === 'neon') {
    parts.push(beadRing(0.12, 0.29 * B, 0.015, segs, soft));
  }
  return mergeMeshes(parts);
}

function rookMesh(st) {
  const s = STYLE[st];
  const segs = s.segs, soft = s.soft;
  const B = s.baseR, W = s.waist, C = s.collar, T = s.tall;
  const base = ornateBase(st, 0.24 * T);
  const body = lathe([
    [0.24 * T, 0.20 * B * W],
    [0.30 * T, 0.19 * B * W],
    [0.55 * T, 0.20 * B * W],
    [0.60 * T, 0.26 * B * C], // cornisa
    [0.64 * T, 0.27 * B * C],
    [0.66 * T, 0.24 * B],
  ], segs, soft);
  // Crenellations: merlons as boxes around the rim.
  const merlons = [];
  const nMerlon = st === 'facetas' ? 6 : st === 'neon' ? 8 : 8;
  const y0 = 0.66 * T;
  const mh = (st === 'cristal' ? 0.14 : 0.12) * T;
  const mw = st === 'facetas' ? 0.11 : 0.09;
  const md = 0.10;
  const radius = 0.22 * B;
  for (let i = 0; i < nMerlon; i++) {
    const a = (i / nMerlon) * Math.PI * 2;
    merlons.push(xform(boxMesh(mw, mh, md), {
      tx: Math.cos(a) * radius,
      ty: y0 + mh / 2,
      tz: Math.sin(a) * radius,
      ry: -a,
    }));
  }
  // Inner well (slightly lower cylinder cap look via lathe).
  const well = lathe([
    [y0, 0.16 * B],
    [y0 + 0.02, 0.16 * B],
    [y0 + 0.02, 0.10 * B],
    [y0 + 0.04, 0.10 * B],
    [y0 + 0.04, 0],
  ], segs, soft);
  const parts = [base, body, well, ...merlons];
  if (st === 'iris' || st === 'cristal') parts.push(beadRing(0.60 * T, 0.25 * B * C, 0.016, segs, soft));
  return mergeMeshes(parts);
}

function bishopMesh(st) {
  const s = STYLE[st];
  const segs = s.segs, soft = s.soft;
  const B = s.baseR, W = s.waist, C = s.collar, T = s.tall * s.tip;
  const base = ornateBase(st, 0.26 * T);
  const body = lathe([
    [0.26 * T, 0.17 * B * W],
    [0.40 * T, 0.15 * B * W],
    [0.55 * T, 0.17 * B * W],
    [0.62 * T, 0.23 * B * C], // collar
    [0.66 * T, 0.18 * B],
    [0.72 * T, 0.16 * B],
    // Mitre
    [0.82 * T, 0.20 * B],
    [0.92 * T, 0.14 * B],
    [1.00 * T, 0.08 * B],
    [1.05 * T, 0.04 * B],
    [1.08 * T, 0],
  ], segs, soft);
  // Diagonal slit: thin inset box through mitre.
  const slitH = 0.22 * T;
  const slit = xform(boxMesh(0.035, slitH, 0.22 * B), {
    ty: 0.90 * T,
    ry: Math.PI / 4,
  });
  // Finial bead
  const tip = xform(sphere(0.04 * B, Math.max(8, segs >> 1), 6, soft), { ty: 1.08 * T });
  const parts = [base, body, tip];
  // Only subtract visually by overlaying a slightly darker-looking cavity: push slit inward.
  // We merge the slit as a groove indicator (same material — silhouette notch via depth).
  parts.push(xform(slit, { tx: 0.01 }));
  if (st === 'neon') parts.push(beadRing(0.62 * T, 0.21 * B * C, 0.014, segs, soft));
  if (st === 'cristal') parts.push(beadRing(0.82 * T, 0.18 * B, 0.012, segs, soft));
  return mergeMeshes(parts);
}

function queenMesh(st) {
  const s = STYLE[st];
  const segs = s.segs, soft = s.soft;
  const B = s.baseR, W = s.waist, C = s.collar, T = s.tall;
  const base = ornateBase(st, 0.26 * T);
  const body = lathe([
    [0.26 * T, 0.18 * B * W],
    [0.45 * T, 0.16 * B * W],
    [0.60 * T, 0.18 * B * W],
    [0.68 * T, 0.26 * B * C],
    [0.74 * T, 0.22 * B],
    [0.80 * T, 0.24 * B],
    [0.86 * T, 0.18 * B],
    [0.90 * T, 0.20 * B],
    [0.94 * T, 0.14 * B],
  ], segs, soft);
  // Coronet: ring of points / spheres.
  const nPts = st === 'facetas' ? 6 : st === 'neon' ? 8 : 8;
  const crownY = 0.96 * T;
  const crownR = 0.16 * B;
  const jewels = [];
  for (let i = 0; i < nPts; i++) {
    const a = (i / nPts) * Math.PI * 2 + Math.PI / nPts;
    const tx = Math.cos(a) * crownR, tz = Math.sin(a) * crownR;
    if (st === 'facetas') {
      jewels.push(xform(boxMesh(0.05, 0.10 * T, 0.05), { tx, ty: crownY + 0.05 * T, tz, ry: -a }));
    } else if (st === 'cristal') {
      // Pointed spikes
      jewels.push(xform(lathe([
        [0, 0.035], [0.04 * T, 0.028], [0.09 * T, 0.012], [0.12 * T, 0],
      ], Math.max(6, segs >> 2), soft), { tx, ty: crownY, tz }));
    } else {
      jewels.push(xform(sphere(0.045 * B, Math.max(8, segs >> 2), 6, soft), { tx, ty: crownY + 0.04, tz }));
      if (st === 'iris' || st === 'neon') {
        jewels.push(xform(lathe([
          [0, 0.02], [0.05 * T, 0.016], [0.09 * T, 0],
        ], Math.max(6, segs >> 2), soft), { tx: tx * 1.05, ty: crownY + 0.06, tz: tz * 1.05 }));
      }
    }
  }
  const cap = xform(sphere(0.06 * B, Math.max(8, segs >> 1), 6, soft), { ty: crownY + 0.02 });
  return mergeMeshes([base, body, cap, ...jewels]);
}

function kingMesh(st) {
  const s = STYLE[st];
  const segs = s.segs, soft = s.soft;
  const B = s.baseR, W = s.waist, C = s.collar, T = s.tall * 1.02;
  const base = ornateBase(st, 0.26 * T);
  const body = lathe([
    [0.26 * T, 0.18 * B * W],
    [0.48 * T, 0.16 * B * W],
    [0.62 * T, 0.18 * B * W],
    [0.70 * T, 0.26 * B * C],
    [0.76 * T, 0.22 * B],
    [0.84 * T, 0.24 * B],
    [0.92 * T, 0.16 * B],
    [0.98 * T, 0.18 * B],
    [1.02 * T, 0.12 * B],
  ], segs, soft);
  // Crown rim
  const rim = beadRing(1.00 * T, 0.15 * B, 0.02, segs, soft);
  // Cross / IRIS star finial
  const cy = 1.05 * T;
  const thick = st === 'facetas' ? 0.048 : 0.036;
  const crossV = xform(boxMesh(thick, 0.18 * T, thick), { ty: cy + 0.05 * T });
  const crossH = xform(boxMesh(0.13 * T, thick * 0.95, thick), { ty: cy + 0.07 * T });
  let finial;
  if (st === 'neon' || st === 'iris') {
    // IRIS star: diamond seated on the cross (no floating gap).
    finial = xform(boxMesh(0.055, 0.055, 0.055), {
      ty: cy + 0.145 * T, ry: Math.PI / 4, sx: 1, sy: 1.2, sz: 1,
    });
  } else if (st === 'cristal') {
    finial = xform(sphere(0.038, Math.max(8, segs >> 1), 6, soft), { ty: cy + 0.145 * T });
  } else {
    finial = xform(boxMesh(0.055, 0.055, 0.055), { ty: cy + 0.135 * T });
  }
  return mergeMeshes([base, body, rim, crossV, crossH, finial]);
}

/**
 * Caballo: loft de siluetas (z,y) a varios x — cabeza con crin, orejas, hocico y ojo.
 * No es una extrusión plana.
 */
function knightOutlines(st) {
  // Center silhouette (z along nose, y up). Mane ridge + ear + snout + jaw.
  const slim = st === 'cristal' ? 0.94 : st === 'neon' ? 0.90 : 1;
  if (st === 'facetas') {
    return [
      [0.00, 0.00], [0.26, 0.00], [0.28, 0.10], [0.22, 0.28], [0.24, 0.46],
      [0.34, 0.56], [0.52, 0.54], [0.64, 0.52], [0.70, 0.56], [0.62, 0.62],
      [0.46, 0.66], [0.30, 0.70], [0.24, 0.88], [0.14, 0.96], [0.08, 0.82],
      [0.06, 0.70], [-0.08, 0.66], [-0.16, 0.54], [-0.14, 0.34], [-0.08, 0.16],
      [0.00, 0.00],
    ];
  }
  return [
    // chest / pedestal join
    [0.00, 0.00], [0.20, 0.00], [0.26, 0.04], [0.24, 0.10],
    // chest bulge
    [0.20, 0.18], [0.18, 0.30], [0.20, 0.42], [0.24, 0.50],
    // throat → jaw
    [0.30, 0.56], [0.40, 0.58], [0.50, 0.56],
    // snout
    [0.58, 0.54], [0.66, 0.52], [0.72, 0.50], [0.74, 0.54], [0.70, 0.58],
    [0.62, 0.60], [0.54, 0.62],
    // brow / forehead
    [0.44, 0.66], [0.34, 0.70], [0.28, 0.74],
    // ear tip
    [0.26, 0.84], [0.22, 0.96], [0.16, 1.00], [0.12, 0.92], [0.14, 0.80],
    // mane crest
    [0.08, 0.76], [0.00, 0.74], [-0.08, 0.72], [-0.14, 0.68],
    [-0.18, 0.60], [-0.16, 0.50], [-0.20, 0.40], [-0.16, 0.30],
    [-0.10, 0.20], [-0.04, 0.10], [0.00, 0.00],
  ].map(([z, y]) => [z * slim, y * slim]);
}

function loftKnight(st) {
  const s = STYLE[st];
  const soft = s.soft;
  const T = s.tall;
  const B = s.baseR;
  const base = ornateBase(st, 0.28 * T);
  const HEAD_BACK = 0.17; // la cabeza, centrada sobre su peana: el hocico no invade la casilla vecina
  const center = knightOutlines(st);
  const halfThick = st === 'facetas' ? 0.14 : st === 'cristal' ? 0.115 : st === 'neon' ? 0.12 : 0.135;
  const layers = st === 'facetas' ? 3 : 7;
  const slices = [];
  for (let li = 0; li < layers; li++) {
    const t = layers === 1 ? 0 : (li / (layers - 1)) * 2 - 1;
    const x = t * halfThick;
    // taper snout and ears more at the sides; keep mane ridge thicker
    const shrink = 1 - 0.22 * Math.abs(t) - (Math.abs(t) > 0.9 ? 0.06 : 0);
    const yLift = 0.25 * T; // hundido en la peana, sin hueco
    const pts = center.map(([z, y], idx) => {
      // Extra side pinch near snout (high z) for a rounder muzzle.
      const snoutPinch = z > 0.45 ? 1 - 0.12 * Math.abs(t) : 1;
      return {
        x: x * (z > 0.55 ? 0.75 : 1),
        y: y * shrink * snoutPinch * T + yLift + (1 - shrink) * 0.04,
        z: z * shrink * snoutPinch + 0.015 - HEAD_BACK,
      };
    });
    slices.push(pts);
  }

  const positions = [];
  const normals = [];
  const indices = [];
  const n = center.length;

  function pushVert(p, nrm) {
    positions.push(p.x, p.y, p.z);
    normals.push(nrm.x, nrm.y, nrm.z);
    return positions.length / 3 - 1;
  }

  function addCap(slice, outward) {
    let cy = 0, cz = 0;
    for (const p of slice) { cy += p.y; cz += p.z; }
    cy /= n; cz /= n;
    const cx = slice[0].x;
    const start = positions.length / 3;
    pushVert({ x: cx, y: cy, z: cz }, { x: outward, y: 0, z: 0 });
    for (const p of slice) pushVert(p, { x: outward, y: 0, z: 0 });
    for (let i = 1; i <= n; i++) {
      const a = start, b = start + i, c = start + (i % n) + 1;
      if (outward > 0) indices.push(a, b, c);
      else indices.push(a, c, b);
    }
  }
  addCap(slices[0], -1);
  addCap(slices[slices.length - 1], 1);

  for (let si = 0; si < slices.length - 1; si++) {
    const a = slices[si], b = slices[si + 1];
    for (let i = 0; i < n; i++) {
      const i1 = (i + 1) % n;
      const p0 = a[i], p1 = a[i1], p2 = b[i1], p3 = b[i];
      const e1x = p1.x - p0.x, e1y = p1.y - p0.y, e1z = p1.z - p0.z;
      const e2x = p3.x - p0.x, e2y = p3.y - p0.y, e2z = p3.z - p0.z;
      // La silueta va en sentido antihorario: hacia fuera es e2 × e1. Al revés
      // la cara queda sin luz y el caballo parece un cartón plano.
      let nx = e1z * e2y - e1y * e2z;
      let ny = e1x * e2z - e1z * e2x;
      let nz = e1y * e2x - e1x * e2y;
      const len = Math.hypot(nx, ny, nz) || 1;
      nx /= len; ny /= len; nz /= len;
      const v0 = pushVert(p0, { x: nx, y: ny, z: nz });
      const v1 = pushVert(p1, { x: nx, y: ny, z: nz });
      const v2 = pushVert(p2, { x: nx, y: ny, z: nz });
      const v3 = pushVert(p3, { x: nx, y: ny, z: nz });
      indices.push(v0, v2, v1, v0, v3, v2);
    }
  }

  const body = {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    indices: new Uint16Array(indices),
  };

  const parts = [base, body];
  // Mane ridge bead (extra definition along poll).
  if (st !== 'facetas') {
    const mane = lathe([
      [0, 0.018], [0.08 * T, 0.022], [0.20 * T, 0.018], [0.32 * T, 0.012], [0.40 * T, 0],
    ], Math.max(8, s.segs >> 2), soft);
    parts.push(xform(mane, {
      tx: 0, ty: 0.28 * T + 0.42 * T, tz: -0.06 - HEAD_BACK,
      sx: 0.55, sy: 1, sz: 0.55, ry: 0,
    }));
  }
  // Ears as separate cones for clear silhouette.
  const earSegs = Math.max(6, s.segs >> 2);
  const ear = lathe([[0, 0.032], [0.05, 0.026], [0.11, 0.012], [0.15, 0]], earSegs, soft);
  const earY = 0.28 * T + 0.82 * T;
  parts.push(xform(ear, { tx: halfThick * 0.5, ty: earY, tz: 0.16 - HEAD_BACK, ry: -0.35, sx: 0.75, sy: 1.05, sz: 0.7 }));
  parts.push(xform(ear, { tx: -halfThick * 0.5, ty: earY, tz: 0.16 - HEAD_BACK, ry: 0.35, sx: 0.75, sy: 1.05, sz: 0.7 }));
  // Eyes
  const eye = sphere(st === 'facetas' ? 0.028 : 0.024, 8, 6, soft);
  parts.push(xform(eye, { tx: halfThick * 0.78, ty: 0.28 * T + 0.58 * T, tz: 0.40 - HEAD_BACK }));
  parts.push(xform(eye, { tx: -halfThick * 0.78, ty: 0.28 * T + 0.58 * T, tz: 0.40 - HEAD_BACK }));
  // Nostril bumps on snout
  if (st !== 'facetas') {
    const nos = sphere(0.014, 6, 4, soft);
    parts.push(xform(nos, { tx: 0.03, ty: 0.28 * T + 0.50 * T, tz: 0.68 - HEAD_BACK }));
    parts.push(xform(nos, { tx: -0.03, ty: 0.28 * T + 0.50 * T, tz: 0.68 - HEAD_BACK }));
  }
  return mergeMeshes(parts);
}

export function meshFor(kind, style = 'iris') {
  const st = STYLE[style] ? style : 'iris';
  switch (kind) {
    case 'P': return pawnMesh(st);
    case 'R': return rookMesh(st);
    case 'N': return loftKnight(st);
    case 'B': return bishopMesh(st);
    case 'Q': return queenMesh(st);
    case 'K': return kingMesh(st);
    default: return pawnMesh(st);
  }
}

export function shadowDisc(style = 'iris') {
  const r = 0.32 * (STYLE[style]?.baseR || 1);
  return contactShadow(r, STYLE[style]?.soft === false ? 8 : 20);
}

export { STYLES, SEGMENTS, STYLE };
