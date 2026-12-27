/** Tablero 3D WebGL: piezas procedurales, materiales del tema IRIS, órbita y picking. */
import {
  vec3, add, sub, scale, normalize, mat4, multiply, translate, scaleMat,
  rotateY, lookAt, perspective, invert, transformPoint,
} from './math.js';
import { meshFor, shadowDisc } from './pieces.js';

const VS = `attribute vec3 aPos; attribute vec3 aNrm;
uniform mat4 uMVP; uniform mat4 uModel; uniform mat3 uNMat;
varying vec3 vN; varying vec3 vW;
void main(){
  vec4 w = uModel * vec4(aPos,1.0);
  vW = w.xyz; vN = normalize(uNMat * aNrm);
  gl_Position = uMVP * vec4(aPos,1.0);
}`;
const FS = `precision mediump float;
varying vec3 vN; varying vec3 vW;
uniform vec3 uColor; uniform vec3 uEmissive; uniform vec3 uLight; uniform vec3 uRim;
uniform vec3 uEye;
uniform float uGloss; uniform float uOpacity; uniform float uFresnel; uniform float uFlat;
void main(){
  vec3 n = normalize(vN);
  if (uFlat > 0.5) {
    // Facetas: iluminación difusa dura, sin specular suave.
    vec3 l = normalize(uLight - vW);
    float diff = max(dot(n,l), 0.0);
    float bands = floor(diff * 3.0 + 0.15) / 3.0;
    vec3 col = uColor * (0.32 + bands * 0.75) + uEmissive;
    gl_FragColor = vec4(col, uOpacity);
    return;
  }
  vec3 l = normalize(uLight - vW);
  vec3 rL = normalize(uRim - vW);
  vec3 e = normalize(uEye - vW);
  float diff = max(dot(n,l), 0.0);
  float rimDiff = max(dot(n,rL), 0.0);
  float amb = 0.22;
  vec3 h = normalize(l+e);
  float spec = pow(max(dot(n,h),0.0), uGloss);
  float fres = pow(1.0 - max(dot(n,e), 0.0), 3.0);
  vec3 col = uColor * (amb + diff*0.78 + rimDiff*0.22)
           + vec3(1.0) * spec * 0.42
           + uEmissive
           + uEmissive * fres * uFresnel
           + vec3(0.85, 0.92, 1.0) * fres * (0.12 + uFresnel * 0.25);
  gl_FragColor = vec4(col, uOpacity);
}`;

function compile(gl, type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
    const log = gl.getShaderInfoLog(s);
    gl.deleteShader(s);
    throw new Error(log);
  }
  return s;
}
function program(gl) {
  const p = gl.createProgram();
  const vs = compile(gl, gl.VERTEX_SHADER, VS);
  const fs = compile(gl, gl.FRAGMENT_SHADER, FS);
  gl.attachShader(p, vs);
  gl.attachShader(p, fs);
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
    const log = gl.getProgramInfoLog(p);
    gl.deleteProgram(p); gl.deleteShader(vs); gl.deleteShader(fs);
    throw new Error(log);
  }
  return { prog: p, shaders: [vs, fs] };
}
function freeMesh(gl, vao) {
  if (!vao) return;
  gl.deleteBuffer(vao.pos); gl.deleteBuffer(vao.nrm); gl.deleteBuffer(vao.idx);
  vao.pos = vao.nrm = vao.idx = null;
  vao.count = 0;
}
function uploadMesh(gl, mesh) {
  const vao = { pos: gl.createBuffer(), nrm: gl.createBuffer(), idx: gl.createBuffer(), count: mesh.indices.length };
  gl.bindBuffer(gl.ARRAY_BUFFER, vao.pos); gl.bufferData(gl.ARRAY_BUFFER, mesh.positions, gl.STATIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, vao.nrm); gl.bufferData(gl.ARRAY_BUFFER, mesh.normals, gl.STATIC_DRAW);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, vao.idx); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, mesh.indices, gl.STATIC_DRAW);
  return vao;
}
function boxMesh(sx, sy, sz) {
  const x = sx/2, y = sy/2, z = sz/2;
  const P = [
    -x,-y,z, x,-y,z, x,y,z, -x,y,z, // front
    -x,-y,-z, -x,y,-z, x,y,-z, x,-y,-z,
    -x,y,-z, -x,y,z, x,y,z, x,y,-z,
    -x,-y,-z, x,-y,-z, x,-y,z, -x,-y,z,
    x,-y,-z, x,y,-z, x,y,z, x,-y,z,
    -x,-y,-z, -x,-y,z, -x,y,z, -x,y,-z,
  ];
  const N = [
    0,0,1,0,0,1,0,0,1,0,0,1, 0,0,-1,0,0,-1,0,0,-1,0,0,-1,
    0,1,0,0,1,0,0,1,0,0,1,0, 0,-1,0,0,-1,0,0,-1,0,0,-1,0,
    1,0,0,1,0,0,1,0,0,1,0,0, -1,0,0,-1,0,0,-1,0,0,-1,0,0,
  ];
  const I = [];
  for (let f = 0; f < 6; f++) {
    const o = f * 4;
    I.push(o, o+1, o+2, o, o+2, o+3);
  }
  return { positions: new Float32Array(P), normals: new Float32Array(N), indices: new Uint16Array(I) };
}

function hexToRgb(hex) {
  return parseCssColorA(hex)?.slice(0, 3) || [0.2, 0.7, 0.9];
}
/**
 * Color CSS → [r, g, b, a] en 0..1, o null si no se entiende. Admite #rgb,
 * #rgba, #rrggbb, #rrggbbaa, rgb()/rgba() con comas o espacios (y «/ alfa»),
 * porcentajes, hsl()/hsla() y color(srgb …). Los tokens de IRIS pueden venir
 * en cualquiera de estas formas (p. ej. un panel de cristal
 * «rgba(255,255,255,.06)»).
 */
function parseCssColorA(str) {
  if (typeof str !== 'string') return null;
  str = str.trim().toLowerCase();
  if (!str) return null;
  const hex = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(str);
  if (hex) {
    let h = hex[1];
    if (h.length <= 4) h = [...h].map((c) => c + c).join('');
    const n = (i) => parseInt(h.slice(i, i + 2), 16) / 255;
    return [n(0), n(2), n(4), h.length === 8 ? n(6) : 1];
  }
  const fn = /^(rgba?|hsla?|color)\(\s*([^)]*)\)$/.exec(str);
  if (!fn) return null;
  let body = fn[2];
  let space = '';
  if (fn[1] === 'color') {
    const m = /^(srgb|srgb-linear|display-p3)\s+(.*)$/.exec(body);
    if (!m) return null;
    space = m[1]; body = m[2];
  }
  const parts = body.split(/\s*[,/]\s*|\s+/).filter(Boolean);
  if (parts.length < 3) return null;
  const num = (t, scale) => {
    const v = parseFloat(t);
    if (!Number.isFinite(v)) return NaN;
    return t.endsWith('%') ? v / 100 : v / scale;
  };
  let alpha = parts.length > 3 ? num(parts[3], 1) : 1;
  let rgb;
  if (fn[1].startsWith('rgb')) {
    rgb = parts.slice(0, 3).map((t) => num(t, 255));
  } else if (fn[1].startsWith('hsl')) {
    const hdeg = parseFloat(parts[0]);
    const sat = num(parts[1], 100), li = num(parts[2], 100);
    if (![hdeg, sat, li].every(Number.isFinite)) return null;
    const k = (n) => (n + hdeg / 30) % 12;
    const a = sat * Math.min(li, 1 - li);
    rgb = [0, 8, 4].map((n) => li - a * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1)));
  } else {
    rgb = parts.slice(0, 3).map((t) => num(t, 1));
    if (space === 'srgb-linear') rgb = rgb.map((v) => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055));
  }
  if (![...rgb, alpha].every(Number.isFinite)) return null;
  const cl = (v) => Math.min(1, Math.max(0, v));
  return [cl(rgb[0]), cl(rgb[1]), cl(rgb[2]), cl(alpha)];
}
function parseCssColor(str, fallback = [0.2, 0.7, 0.9]) {
  const c = parseCssColorA(str);
  if (c) return c.slice(0, 3);
  return Array.isArray(fallback) ? fallback.slice() : fallback;
}
function luminance(c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; }

const FILES = 'abcdefgh';

export function createBoard3D(canvas, opts = {}) {
  const gl = canvas.getContext('webgl', { antialias: true, alpha: false, depth: true, powerPreference: 'high-performance' });
  if (!gl) throw new Error('WebGL no disponible');
  const { prog, shaders } = program(gl);
  const locs = {
    aPos: gl.getAttribLocation(prog, 'aPos'),
    aNrm: gl.getAttribLocation(prog, 'aNrm'),
    uMVP: gl.getUniformLocation(prog, 'uMVP'),
    uModel: gl.getUniformLocation(prog, 'uModel'),
    uNMat: gl.getUniformLocation(prog, 'uNMat'),
    uColor: gl.getUniformLocation(prog, 'uColor'),
    uEmissive: gl.getUniformLocation(prog, 'uEmissive'),
    uLight: gl.getUniformLocation(prog, 'uLight'),
    uRim: gl.getUniformLocation(prog, 'uRim'),
    uEye: gl.getUniformLocation(prog, 'uEye'),
    uGloss: gl.getUniformLocation(prog, 'uGloss'),
    uOpacity: gl.getUniformLocation(prog, 'uOpacity'),
    uFresnel: gl.getUniformLocation(prog, 'uFresnel'),
    uFlat: gl.getUniformLocation(prog, 'uFlat'),
  };

  let stylePieces = opts.stylePieces || 'iris';
  let styleBoard = opts.styleBoard || 'tema';
  // Dibujo bajo demanda: un solo requestAnimationFrame pendiente como mucho,
  // y ninguno mientras la ventana está oculta (paused) o tras dispose().
  let dirty = true;
  let paused = false;
  function markDirty() {
    dirty = true;
    schedule();
  }
  let theme = { accent: [0.18, 0.90, 1], accent2: [1, 0.25, 0.82], dark: true, panel: [0.08, 0.10, 0.14], text: [0.9, 0.92, 0.95] };
  let meshes = {};
  let squareMesh = uploadMesh(gl, boxMesh(0.98, 0.08, 0.98));
  let frameMesh = uploadMesh(gl, boxMesh(8.6, 0.18, 8.6));
  let pieces = []; // {kind,color,file,rank, meshKey}
  let selected = null; // 'e2'
  let highlights = new Set();
  let lastMove = null; // {from,to}
  let checkSquare = null; // casilla del rey en jaque
  let cursor = null; // casilla elegida con el teclado
  let fen = '';
  // Jugada que se está deslizando: la pieza de `to` sale de `from` (0.4.0).
  let slide = null; // { from: {file,rank}, to: {file,rank}, start, knight }
  const SLIDE_MS = 260;
  // Cámara: FOV vertical fijo; distancia base = AABB del tablero+marco+piezas
  // proyectado al frustum (FOV × aspect × yaw/pitch), con margen pequeño.
  // zoom es multiplicador del usuario (rueda).
  const FOVY = Math.PI / 4.2; // ~43°
  const FIT_MARGIN = 1.03; // margen extra tras encajar el AABB
  const BOUND_HX = 4.45;   // medio-lado del marco (~8.6/2) + holgura
  const BOUND_HZ = 4.45;
  const BOUND_Y0 = -0.25;
  const BOUND_Y1 = 1.40;   // rey + peana
  // 0.4.0: de frente al lado de quien juega (antes en diagonal, a 45°: el tablero quedaba
  // como un rombo pequeño) y más alto; «Vista desde arriba» casi cenital.
  const PITCH_DEFAULT = 0.86;
  // El caballo mira al rival en tres cuartos: de frente solo se le ve el canto.
  const KNIGHT_TURN = -Math.PI * 0.62;
  const PITCH_TOP = 1.5;
  const PITCH_MIN = 0.28;
  let facingBlack = false;
  let topView = false;
  let yaw = 0, pitch = PITCH_DEFAULT, zoom = 1;
  // Coordenadas a–h y 1–8: etiquetas HTML sobre el lienzo, colocadas al dibujar.
  const overlay = opts.overlay || null;
  const labels = [];
  if (overlay) {
    for (let i = 0; i < 16; i++) {
      const span = document.createElement('span');
      span.className = 'ic-coord';
      span.textContent = i < 8 ? FILES[i] : String(i - 7);
      overlay.append(span);
      labels.push(span);
    }
  }
  let dragging = false, lastX = 0, lastY = 0, moved = false;
  let raf = 0, disposed = false;
  let onSquare = opts.onSquare || (() => {});

  function aspectNow() {
    return Math.max(canvas.width, 1) / Math.max(canvas.height, 1);
  }
  function boardCorners() {
    const out = [];
    for (const x of [-BOUND_HX, BOUND_HX]) {
      for (const y of [BOUND_Y0, BOUND_Y1]) {
        for (const z of [-BOUND_HZ, BOUND_HZ]) out.push(vec3(x, y, z));
      }
    }
    return out;
  }
  function cornersFitAt(distance, aspect) {
    const eye = vec3(
      Math.sin(yaw) * Math.cos(pitch) * distance,
      Math.sin(pitch) * distance,
      Math.cos(yaw) * Math.cos(pitch) * distance,
    );
    const view = lookAt(eye, vec3(0, 0.35, 0), vec3(0, 1, 0));
    const proj = perspective(FOVY, aspect, 0.1, 200);
    const vp = multiply(proj, view);
    for (const p of boardCorners()) {
      const ndc = transformPoint(vp, p);
      if (Math.abs(ndc[0]) > 1 || Math.abs(ndc[1]) > 1 || ndc[2] < -1 || ndc[2] > 1) return false;
    }
    return true;
  }
  function fitDistance(aspect) {
    const a = Math.max(aspect, 0.05);
    // Búsqueda binaria: mínima distancia que encaja el AABB en el frustum.
    let lo = 6, hi = 90;
    if (!cornersFitAt(hi, a)) return hi * FIT_MARGIN;
    for (let i = 0; i < 28; i++) {
      const mid = (lo + hi) * 0.5;
      if (cornersFitAt(mid, a)) hi = mid;
      else lo = mid;
    }
    return hi * FIT_MARGIN;
  }
  function distanceNow() {
    return fitDistance(aspectNow()) * zoom;
  }

  let shadowMesh = null;
  function freeMeshes() {
    for (const k of Object.keys(meshes)) freeMesh(gl, meshes[k]);
    meshes = {};
    freeMesh(gl, shadowMesh);
    shadowMesh = null;
  }
  function rebuildMeshes() {
    freeMeshes();
    for (const k of 'PRNBQK') meshes[k] = uploadMesh(gl, meshFor(k, stylePieces));
    shadowMesh = uploadMesh(gl, shadowDisc(stylePieces));
  }
  rebuildMeshes();

  function setTheme(t) {
    const next = { ...theme, ...t };
    if (typeof next.accent === 'string') next.accent = parseCssColor(next.accent);
    if (typeof next.accent2 === 'string') next.accent2 = parseCssColor(next.accent2);
    const changed = JSON.stringify(next) !== JSON.stringify(theme);
    theme = next;
    if (changed) markDirty();
  }
  function setStyles(piecesStyle, boardStyle) {
    if (piecesStyle && piecesStyle !== stylePieces) {
      stylePieces = piecesStyle;
      rebuildMeshes();
      markDirty();
    }
    if (boardStyle && boardStyle !== styleBoard) {
      styleBoard = boardStyle;
      markDirty();
    }
  }

  function squareOf(name) {
    return name && /^[a-h][1-8]$/.test(name) ? { file: FILES.indexOf(name[0]), rank: +name[1] - 1 } : null;
  }

  function setPosition(fenStr, sel, legalTos, last, check = null) {
    markDirty();
    const before = fen;
    const prevLast = lastMove;
    fen = fenStr || fen;
    selected = sel || null;
    highlights = new Set(legalTos || []);
    lastMove = last || null;
    checkSquare = check || null;
    // Una jugada nueva se desliza desde su casilla de salida (no al abrir ni al deshacer).
    const fresh = lastMove && before && fen !== before
      && !(prevLast && prevLast.from === lastMove.from && prevLast.to === lastMove.to);
    const from = fresh ? squareOf(lastMove.from) : null;
    const to = fresh ? squareOf(lastMove.to) : null;
    slide = from && to ? { from, to, start: performance.now(), knight: false } : null;
    pieces = [];
    const board = (fen.split(/\s+/)[0] || '').split('/');
    for (let r = 0; r < 8; r++) {
      let f = 0;
      const row = board[r] || '';
      for (const ch of row) {
        if (/\d/.test(ch)) { f += +ch; continue; }
        pieces.push({
          kind: ch.toUpperCase(),
          white: ch === ch.toUpperCase(),
          file: f,
          rank: 7 - r,
        });
        f += 1;
      }
    }
    if (slide) {
      const moving = pieces.find((p) => p.file === slide.to.file && p.rank === slide.to.rank);
      if (!moving) slide = null;
      else slide.knight = moving.kind === 'N';
    }
  }

  /** Dónde va la pieza ahora: deslizándose si es la de la última jugada. */
  function pieceSpot(p, now) {
    const { x, z } = squareToWorld(p.file, p.rank);
    if (!slide || p.file !== slide.to.file || p.rank !== slide.to.rank) return { x, y: 0, z };
    const t = Math.min(1, (now - slide.start) / SLIDE_MS);
    const k = t * t * (3 - 2 * t);
    const a = squareToWorld(slide.from.file, slide.from.rank);
    // El caballo salta; las demás piezas se levantan apenas al deslizarse.
    const lift = Math.sin(Math.PI * k) * (slide.knight ? 0.9 : 0.18);
    return { x: a.x + (x - a.x) * k, y: lift, z: a.z + (z - a.z) * k };
  }

  function squareToWorld(file, rank) {
    return { x: file - 3.5, z: 3.5 - rank };
  }
  function worldToSquare(x, z) {
    const file = Math.round(x + 3.5);
    const rank = Math.round(3.5 - z);
    if (file < 0 || file > 7 || rank < 0 || rank > 7) return null;
    return FILES[file] + (rank + 1);
  }

  function camera() {
    const distance = distanceNow();
    const eye = vec3(
      Math.sin(yaw) * Math.cos(pitch) * distance,
      Math.sin(pitch) * distance,
      Math.cos(yaw) * Math.cos(pitch) * distance,
    );
    return { eye, view: lookAt(eye, vec3(0, 0.35, 0), vec3(0, 1, 0)), distance };
  }

  function boardColors() {
    const a = theme.accent, a2 = theme.accent2;
    if (styleBoard === 'madera') {
      return theme.dark
        ? { light: [0.72, 0.55, 0.38], dark: [0.42, 0.28, 0.18], frame: [0.25, 0.16, 0.10] }
        : { light: [0.90, 0.78, 0.58], dark: [0.55, 0.38, 0.22], frame: [0.40, 0.26, 0.14] };
    }
    if (styleBoard === 'noche') {
      return { light: [0.18, 0.22, 0.32], dark: [0.08, 0.09, 0.14], frame: [0.05, 0.05, 0.08] };
    }
    // tema: casillas teñidas con el acento IRIS (mezcla dominante del accent).
    const light = theme.dark
      ? [
          a[0] * 0.62 + 0.28,
          a[1] * 0.62 + 0.28,
          a[2] * 0.62 + 0.30,
        ]
      : [
          0.72 + a[0] * 0.26,
          0.72 + a[1] * 0.24,
          0.74 + a[2] * 0.22,
        ];
    const dark = theme.dark
      ? [
          a[0] * 0.28 + 0.06,
          a[1] * 0.28 + 0.07,
          a[2] * 0.32 + 0.09,
        ]
      : [
          0.28 + a[0] * 0.22,
          0.26 + a[1] * 0.18,
          0.30 + a[2] * 0.20,
        ];
    return {
      light, dark,
      frame: theme.dark
        ? [0.05 + a[0] * 0.04, 0.055 + a[1] * 0.04, 0.07 + a[2] * 0.05]
        : [0.50 + a[0] * 0.08, 0.50 + a[1] * 0.06, 0.52 + a[2] * 0.06],
    };
  }

  function pieceMaterial(white) {
    const a = theme.accent, a2 = theme.accent2;
    if (stylePieces === 'cristal') {
      return white
        ? { color: [0.78 + a[0]*0.15, 0.86 + a[1]*0.10, 0.94 + a[2]*0.06], emissive: scale(a, 0.12), gloss: 64, opacity: 0.78, fresnel: 1.6, flat: 0 }
        : { color: [0.12 + a2[0]*0.10, 0.14 + a2[1]*0.08, 0.22 + a2[2]*0.10], emissive: scale(a2, 0.16), gloss: 64, opacity: 0.82, fresnel: 1.8, flat: 0 };
    }
    if (stylePieces === 'neon') {
      return white
        ? { color: [0.06, 0.07, 0.09], emissive: scale(a, 0.85), gloss: 40, opacity: 1, fresnel: 2.4, flat: 0 }
        : { color: [0.04, 0.04, 0.05], emissive: scale(a2, 0.85), gloss: 40, opacity: 1, fresnel: 2.4, flat: 0 };
    }
    if (stylePieces === 'facetas') {
      return white
        ? { color: [0.90 + a[0]*0.06, 0.90 + a[1]*0.05, 0.92 + a[2]*0.04], emissive: scale(a, 0.03), gloss: 8, opacity: 1, fresnel: 0.1, flat: 1 }
        : { color: [0.16 + a2[0]*0.08, 0.15 + a2[1]*0.06, 0.18 + a2[2]*0.08], emissive: scale(a2, 0.04), gloss: 8, opacity: 1, fresnel: 0.1, flat: 1 };
    }
    // iris: perlado / acento-2
    return white
      ? { color: [0.80 + a[0]*0.14, 0.84 + a[1]*0.10, 0.88 + a[2]*0.08], emissive: scale(a, 0.07), gloss: 36, opacity: 1, fresnel: 0.55, flat: 0 }
      : { color: [0.09 + a2[0]*0.14, 0.09 + a2[1]*0.10, 0.12 + a2[2]*0.12], emissive: scale(a2, 0.10), gloss: 36, opacity: 1, fresnel: 0.55, flat: 0 };
  }

  function drawMesh(vao, model, color, emissive, gloss, opacity, viewProj, eye, fresnel = 0.4, flat = 0) {
    const mvp = multiply(viewProj, model);
    gl.uniformMatrix4fv(locs.uMVP, false, mvp);
    gl.uniformMatrix4fv(locs.uModel, false, model);
    const nmat = new Float32Array([
      model[0], model[1], model[2],
      model[4], model[5], model[6],
      model[8], model[9], model[10],
    ]);
    gl.uniformMatrix3fv(locs.uNMat, false, nmat);
    gl.uniform3fv(locs.uColor, color);
    gl.uniform3fv(locs.uEmissive, emissive);
    gl.uniform3fv(locs.uLight, new Float32Array([5.5, 11, 4.5]));
    gl.uniform3fv(locs.uRim, new Float32Array([-6, 4, -3]));
    gl.uniform3fv(locs.uEye, eye);
    gl.uniform1f(locs.uGloss, gloss);
    gl.uniform1f(locs.uOpacity, opacity);
    gl.uniform1f(locs.uFresnel, fresnel);
    gl.uniform1f(locs.uFlat, flat);

    gl.bindBuffer(gl.ARRAY_BUFFER, vao.pos);
    gl.enableVertexAttribArray(locs.aPos);
    gl.vertexAttribPointer(locs.aPos, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, vao.nrm);
    gl.enableVertexAttribArray(locs.aNrm);
    gl.vertexAttribPointer(locs.aNrm, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, vao.idx);
    gl.drawElements(gl.TRIANGLES, vao.count, gl.UNSIGNED_SHORT, 0);
  }

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
    const w = Math.max(canvas.clientWidth, 1), h = Math.max(canvas.clientHeight, 1);
    const tw = Math.max(1, (w * dpr) | 0), th = Math.max(1, (h * dpr) | 0);
    if (canvas.width !== tw || canvas.height !== th) {
      canvas.width = tw; canvas.height = th;
    }
    gl.viewport(0, 0, canvas.width, canvas.height);
  }

  function render() {
    if (disposed) return;
    resize();
    const bg = theme.dark ? theme.panel : [0.92, 0.94, 0.97];
    gl.clearColor(bg[0], bg[1], bg[2], 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(prog);

    const { eye, view } = camera();
    const proj = perspective(FOVY, canvas.width / Math.max(canvas.height, 1), 0.1, 200);
    const viewProj = multiply(proj, view);
    const colors = boardColors();

    // Marco
    drawMesh(frameMesh, translate(mat4(), 0, -0.12, 0), colors.frame, [0, 0, 0], 16, 1, viewProj, eye);

    // Casillas
    for (let rank = 0; rank < 8; rank++) {
      for (let file = 0; file < 8; file++) {
        const light = (file + rank) % 2 === 1;
        let col = light ? colors.light : colors.dark;
        const sq = FILES[file] + (rank + 1);
        let em = [0, 0, 0];
        if (checkSquare === sq) { col = [0.55, 0.08, 0.14]; em = [0.75, 0.10, 0.18]; }
        else if (cursor === sq) { col = theme.accent2; em = scale(theme.accent2, 0.35); }
        else if (selected === sq) { em = scale(theme.accent, 0.45); }
        else if (highlights.has(sq)) { em = scale(theme.accent2, 0.30); }
        else if (lastMove && (lastMove.from === sq || lastMove.to === sq)) { em = scale(theme.accent, 0.18); }
        const { x, z } = squareToWorld(file, rank);
        const model = translate(mat4(), x, 0, z);
        drawMesh(squareMesh, model, col, em, 12, 1, viewProj, eye);
      }
    }

    // Sombras de contacto (antes de las piezas; sin write de profundidad).
    const now = performance.now();
    gl.depthMask(false);
    for (const p of pieces) {
      const { x, z } = pieceSpot(p, now);
      const model = translate(mat4(), x, 0.02, z);
      if (shadowMesh) {
        drawMesh(shadowMesh, model, [0, 0, 0], [0, 0, 0], 4, 0.28, viewProj, eye, 0, 0);
      }
    }
    gl.depthMask(true);

    // Piezas (cristal: traslúcidas al final del lote opaco)
    const opaque = [];
    const glass = [];
    for (const p of pieces) (stylePieces === 'cristal' ? glass : opaque).push(p);
    const drawPiece = (p) => {
      const { x, y, z } = pieceSpot(p, now);
      const mat = pieceMaterial(p.white);
      let model = translate(mat4(), x, 0.04 + y, z);
      const turn = (p.white ? 0 : Math.PI) + (p.kind === 'N' ? KNIGHT_TURN : 0);
      if (turn) model = rotateY(model, turn);
      const mesh = meshes[p.kind];
      if (mesh) drawMesh(mesh, model, mat.color, mat.emissive, mat.gloss, mat.opacity, viewProj, eye, mat.fresnel ?? 0.4, mat.flat ?? 0);
    };
    for (const p of opaque) drawPiece(p);
    for (const p of glass) drawPiece(p);
    placeLabels(viewProj, eye);
    if (slide && now - slide.start >= SLIDE_MS) slide = null;
  }

  /** a–h a lo largo del borde más cercano y 1–8 por el izquierdo, como los ve quien mira. */
  function placeLabels(viewProj, eye) {
    if (!labels.length) return;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    const near = eye[2] >= 0 ? 4.12 : -4.12;   // borde de las letras, del lado de la cámara
    const left = eye[2] >= 0 ? -4.12 : 4.12;   // borde de los números, a su izquierda
    labels.forEach((span, i) => {
      const p = i < 8 ? vec3(i - 3.5, 0.02, near) : vec3(left, 0.02, 3.5 - (i - 8));
      const ndc = transformPoint(viewProj, p);
      const show = ndc[2] > -1 && ndc[2] < 1 && Math.abs(ndc[0]) <= 1.05 && Math.abs(ndc[1]) <= 1.05;
      span.hidden = !show;
      if (show) span.style.transform = `translate(${((ndc[0] + 1) / 2 * w).toFixed(1)}px, ${((1 - ndc[1]) / 2 * h).toFixed(1)}px) translate(-50%, -50%)`;
    });
  }

  function frame() {
    raf = 0;
    if (disposed || paused) return;
    if (dirty) {
      dirty = false;
      if (!gl.isContextLost()) render();
      // La pieza que se desliza pide el siguiente cuadro hasta llegar (solo con la ventana visible).
      if (slide) markDirty();
    }
  }
  function schedule() {
    if (raf || disposed || paused) return;
    raf = requestAnimationFrame(frame);
  }

  function pick(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const ndcX = ((clientX - rect.left) / rect.width) * 2 - 1;
    const ndcY = -(((clientY - rect.top) / rect.height) * 2 - 1);
    const { eye, view } = camera();
    const proj = perspective(FOVY, canvas.width / Math.max(canvas.height, 1), 0.1, 200);
    const inv = invert(multiply(proj, view));
    const near = transformPoint(inv, vec3(ndcX, ndcY, -1));
    const far = transformPoint(inv, vec3(ndcX, ndcY, 1));
    const dir = normalize(sub(far, near));
    // Intersección con plano y=0
    if (Math.abs(dir[1]) < 1e-6) return null;
    const t = -near[1] / dir[1];
    if (t < 0) return null;
    const hit = add(near, scale(dir, t));
    return worldToSquare(hit[0], hit[2]);
  }

  function onPointerDown(e) {
    dragging = true; moved = false; lastX = e.clientX; lastY = e.clientY;
    canvas.setPointerCapture?.(e.pointerId);
  }
  function onPointerMove(e) {
    if (!dragging) return;
    const dx = e.clientX - lastX, dy = e.clientY - lastY;
    if (Math.hypot(dx, dy) > 3) moved = true;
    yaw -= dx * 0.01;
    pitch = Math.max(PITCH_MIN, Math.min(PITCH_TOP, pitch + dy * 0.01));
    topView = false;
    lastX = e.clientX; lastY = e.clientY;
    markDirty();
  }
  function onPointerUp(e) {
    if (!dragging) return;
    dragging = false;
    if (!moved) {
      const sq = pick(e.clientX, e.clientY);
      if (sq) onSquare(sq);
    }
  }
  function onPointerCancel() { dragging = false; }
  function onWheel(e) {
    if (getComputedStyle(canvas).getPropertyValue('--ic-wheel').trim() === 'scroll') return;
    e.preventDefault();
    zoom = Math.max(0.48, Math.min(1.85, zoom + Math.sign(e.deltaY) * 0.06));
    markDirty();
  }
  function onContextLost(e) { e.preventDefault(); }
  const listeners = [
    ['pointerdown', onPointerDown, undefined],
    ['pointermove', onPointerMove, undefined],
    ['pointerup', onPointerUp, undefined],
    ['pointercancel', onPointerCancel, undefined],
    ['wheel', onWheel, { passive: false }],
    ['webglcontextlost', onContextLost, undefined],
  ];
  for (const [type, fn, o] of listeners) canvas.addEventListener(type, fn, o);

  // Cambios de tamaño de la ventana de IRIS → un redibujado.
  let ro = null;
  if (typeof ResizeObserver === 'function') {
    ro = new ResizeObserver(() => markDirty());
    ro.observe(canvas);
  }

  schedule();

  return {
    setTheme, setStyles, setPosition,
    resetCamera(forBlack = false) {
      facingBlack = !!forBlack;
      yaw = facingBlack ? Math.PI : 0;
      pitch = topView ? PITCH_TOP : PITCH_DEFAULT;
      zoom = 1;
      markDirty();
    },
    /** Casi cenital, de frente a quien juega; otra vez, la vista normal. */
    setTopView(on) {
      topView = !!on;
      yaw = facingBlack ? Math.PI : 0;
      pitch = topView ? PITCH_TOP : PITCH_DEFAULT;
      markDirty();
      return topView;
    },
    isTopView() { return topView; },
    /** Casilla elegida con el teclado, o null para no marcar ninguna. */
    setCursor(sq) { if (cursor !== sq) { cursor = sq; markDirty(); } },
    setOrbit({ yaw: y, pitch: p, zoom: z } = {}) {
      if (y != null) yaw = y;
      if (p != null) pitch = Math.max(PITCH_MIN, Math.min(PITCH_TOP, p));
      if (z != null) zoom = Math.max(0.48, Math.min(1.85, z));
      markDirty();
    },
    capture() { return canvas.toDataURL('image/png'); },
    /** Ventana oculta/minimizada: no se pide ningún frame. */
    setPaused(v) {
      paused = !!v;
      if (paused) {
        if (raf) cancelAnimationFrame(raf);
        raf = 0;
      } else {
        markDirty();
      }
    },
    /** Estado interno para las pruebas de ciclo de vida. */
    debugInfo() {
      return {
        disposed, paused, rafPending: raf !== 0, observing: !!ro,
        contextLost: gl.isContextLost(),
        meshes: Object.keys(meshes).length + (shadowMesh ? 1 : 0) + (squareMesh ? 1 : 0) + (frameMesh ? 1 : 0),
      };
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      if (ro) { ro.disconnect(); ro = null; }
      for (const [type, fn, o] of listeners) canvas.removeEventListener(type, fn, o);
      for (const span of labels) span.remove();
      labels.length = 0;
      slide = null;
      onSquare = () => {};
      if (!gl.isContextLost()) {
        freeMeshes();
        freeMesh(gl, squareMesh);
        freeMesh(gl, frameMesh);
        gl.useProgram(null);
        for (const sh of shaders) { gl.detachShader(prog, sh); gl.deleteShader(sh); }
        gl.deleteProgram(prog);
      }
      squareMesh = null;
      frameMesh = null;
      // Este proyecto no usa texturas ni framebuffers; se libera el contexto entero.
      gl.getExtension('WEBGL_lose_context')?.loseContext();
      canvas.width = 1; canvas.height = 1;
    },
  };
}

export { parseCssColor, parseCssColorA, luminance, hexToRgb };
