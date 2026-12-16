/**
 * Her emotions, in light (2026-12-08).
 *
 * When her mood changes to a strong one there is a short moment around her: the rings of the
 * platform she stands on light up in the mood's colour and spin in layers, a soft column of light
 * rises around her body and particles leave her (warm sparks, stars, hearts, falling motes…). It
 * lasts one to three seconds and settles to nothing. While she speaks the rings only breathe,
 * faintly, in her mood's colour.
 *
 * Everything is anchored to her body: her feet for the floor, her hips and head for the column
 * and the particles, wherever she stands. Seated or lying (sofa, bed, desk) only the particles
 * show, around her body; while she jumps in a line of light nothing new starts. Before an avatar
 * has loaded nothing shows at all: there is no fallback place in the room.
 *
 * Cost: one group, three draw calls at most and only while something is lit (none at rest), no
 * render pass, no allocation per frame, 160 particles at most. «Reducir movimiento» turns it off;
 * «Ahorro» keeps the rings only. Video renders switch it off with `app.emotionFx.enabled = false`.
 *
 * The old gold aura ring of particles.js sat at the room's centre and never followed her: removed
 * 2026-12-07. This replaces it.
 */
import * as THREE from 'three';

export const EMOTION_FX = Object.freeze({
    cooldown: 6,          // s between two big moments, whatever the emotions
    repeatAfter: 25,      // s before the same emotion has its big moment again
    echoEvery: 2,         // s between two soft echoes (a new mood inside the cooldown)
    speakSwellAfter: 4,   // s of silence before speaking swells the rings again
    particles: 160,       // the particle budget
    nightScale: 0.8,      // «Noche»: the room is darker, the light needs less
});

const RUG_RADIUS = 2.28;          // the circular rug (room.js), whose printed rings light up
const RUG_DESIGN = 0.74;          // of its radius: the rings and ticks end there
const PLATFORM_REACH = [0.35, 0.8];   // feet from the rug's centre: on it, then off it
const AWAY_RADIUS = 1.25;         // the rings drawn at her feet away from the platform
const FLOOR_LIFT = 0.007;         // over the rug (y -1.185), out of its depth
const COLUMN_RADIUS = 0.6;
const HEAD_ROOM = 0.42;           // the column ends this far above her head
const NEAREST = 1.2;              // a particle nearer the camera than this stops growing
const STAND_FEET = 0.3;           // feet higher than this over the floor: not standing
const STAND_HEAD = 1.65;          // her head less than this over her feet: seated (standing ≈2.1, sofa ≈1.4)
const PMX_HEAD = 2.15;            // no humanoid: her head this high over the feet
const PMX_HIPS = 1.05;

// Each band of the rug's design spins at its own speed and way (rad/s at spin 1). The bands
// split in the gaps between its rings: radius 0.31, 0.415, 0.475 and 0.615 of the rug.
const BAND_SPIN = [0.35, -0.6, 0.9, -0.28, 0.5];

const SHAPES = Object.freeze({ dot: 0, star: 1, heart: 2, petal: 3 });

const ease = (t) => t * t * (3 - 2 * t);
const easeOut = (t) => 1 - (1 - t) * (1 - t);
const clamp01 = (t) => (t < 0 ? 0 : t > 1 ? 1 : t);
const between = (pair, random) => pair[0] + random() * (pair[1] - pair[0]);
const envelope = (t, attack, hold, release) => {
    if (t < 0) return 0;
    if (t < attack) return ease(t / attack);
    if (t < attack + hold) return 1;
    if (t < attack + hold + release) return 1 - ease((t - attack - hold) / release);
    return 0;
};

function emitter(kind, count, from, to, shape, extra = {}) {
    return Object.freeze({ kind, count, from, to, shape: SHAPES[shape], ...extra });
}

function moment(spec) {
    return Object.freeze({
        ...spec,
        floor: spec.floor ? Object.freeze({ attack: 0.12, hold: 0.5, release: 1, spin: 1, wave: 0.45, inward: false,
            haze: 0.45, shock: 0, shockReach: 2.2, shockTime: 0.6, small: 0, jitter: 0, flicker: 0, wobble: 0, ...spec.floor }) : null,
        column: spec.column ? Object.freeze({ attack: 0.08, hold: 0.2, release: 0.7, rise: 0.5, streaks: 0.6,
            flicker: 0, body: 1, ...spec.column }) : null,
        emit: Object.freeze(spec.emit ?? []),
    });
}

/** The moments, per emotion. Colours are what you see; the light adds over the room. */
export const MOMENTS = Object.freeze({
    // Warm gold and pink sparks rise from her feet, stars burst up from her shoulders.
    feliz: moment({
        color: 0xffc46b, accent: 0xff8cc6, hot: 0xfff2d8, seconds: 2.4,
        floor: { power: 1, attack: 0.12, hold: 0.55, release: 1.2, spin: 1, wave: 0.45, haze: 0.5 },
        column: { power: 0.6, rise: 0.55, hold: 0.2, release: 0.7, streaks: 0.8 },
        emit: [
            emitter('rise', 30, 0, 0.9, 'dot', { size: [0.06, 0.11], speed: [0.55, 1.15], life: [1.1, 1.9] }),
            emitter('burst', 22, 0.1, 0.35, 'star', { size: [0.11, 0.18], speed: [0.7, 1.3], life: [0.9, 1.5], mix: 0.5 }),
        ],
    }),
    // The same, stronger: a shockwave, a brighter column and a burst of big stars, then a second pop.
    emocionada: moment({
        color: 0xffd36e, accent: 0xff6fb5, hot: 0xffffff, seconds: 2.6,
        floor: { power: 1.25, attack: 0.08, hold: 0.7, release: 1.2, spin: 1.8, wave: 0.35, haze: 0.6,
            shock: 0.7, shockReach: 2, shockTime: 0.6 },
        column: { power: 0.85, rise: 0.4, hold: 0.3, release: 0.8, streaks: 1.2 },
        emit: [
            emitter('rise', 34, 0, 0.8, 'dot', { size: [0.06, 0.11], speed: [0.7, 1.4], life: [1, 1.8] }),
            emitter('burst', 32, 0.05, 0.25, 'star', { size: [0.14, 0.24], speed: [1, 1.8], life: [0.9, 1.6], mix: 0.5 }),
            emitter('burst', 14, 0.5, 0.7, 'star', { size: [0.09, 0.15], speed: [0.6, 1.1], life: [0.8, 1.3], mix: 0.7 }),
        ],
    }),
    // One quick shockwave across the floor, a flash of light and a few stars popping at her head.
    sorprendida: moment({
        color: 0x9ff3ff, accent: 0xffffff, hot: 0xffffff, seconds: 1.6,
        floor: { power: 1.1, attack: 0.04, hold: 0.12, release: 0.8, spin: 0.6, wave: 0.2, haze: 0.3,
            shock: 1.2, shockReach: 2.6, shockTime: 0.65 },
        column: { power: 0.55, rise: 0.22, hold: 0.05, release: 0.45, streaks: 0 },
        emit: [
            emitter('pop', 12, 0, 0.08, 'star', { size: [0.09, 0.15], speed: [0.5, 0.9], life: [0.5, 0.9] }),
        ],
    }),
    // A red pulse that flickers like heat, embers shooting up.
    enojada: moment({
        color: 0xff3a24, accent: 0xff8a1f, hot: 0xffd27a, seconds: 2.2,
        floor: { power: 1.05, attack: 0.06, hold: 0.7, release: 1, spin: 1.4, wave: 0.3, haze: 0.6,
            flicker: 0.35, jitter: 0.35 },
        column: { power: 0.7, rise: 0.45, hold: 0.35, release: 0.6, streaks: 1.6, flicker: 0.4 },
        emit: [
            emitter('rise', 46, 0, 1.1, 'dot', { size: [0.045, 0.085], speed: [0.9, 1.8], life: [0.6, 1.1], turbulence: 0.6 }),
        ],
    }),
    // Slow blue motes drift down around her; the rings light from the outside in, dimly.
    triste: moment({
        color: 0x5f9dff, accent: 0x9cc8ff, hot: 0xd6e8ff, seconds: 3.2,
        floor: { power: 0.9, attack: 0.5, hold: 0.6, release: 1.6, spin: -0.25, wave: 0.9, inward: true, haze: 0.45 },
        emit: [
            emitter('fall', 28, 0, 1.8, 'petal', { size: [0.08, 0.13], speed: [0.12, 0.24], life: [2, 2.8] }),
        ],
    }),
    // Soft pink hearts and petals rise around her.
    'cariñosa': moment({
        color: 0xff8fc4, accent: 0xffc4dd, hot: 0xffe6f1, seconds: 2.8,
        floor: { power: 0.8, attack: 0.25, hold: 0.7, release: 1.3, spin: 0.5, wave: 0.6, haze: 0.55 },
        column: { power: 0.35, rise: 0.9, hold: 0.3, release: 0.9, streaks: 0.3 },
        emit: [
            emitter('hearts', 12, 0.1, 1.4, 'heart', { size: [0.16, 0.24], speed: [0.25, 0.45], life: [1.7, 2.4], hotness: 0.3 }),
            emitter('hearts', 10, 0.2, 1.6, 'petal', { size: [0.09, 0.13], speed: [0.2, 0.4], life: [1.6, 2.2], mix: 0.6, hotness: 0.2 }),
        ],
    }),
    // Very slow, dim motes; the rings breathe once.
    somnolienta: moment({
        color: 0x8c7dff, accent: 0xb7a8ff, hot: 0xd9d2ff, seconds: 3.4,
        floor: { power: 0.6, attack: 1, hold: 0.5, release: 1.8, spin: 0.15, wave: 1.2, haze: 0.45 },
        emit: [
            emitter('motes', 16, 0, 2.2, 'dot', { size: [0.16, 0.24], speed: [0.04, 0.09], life: [2.4, 3.2], dim: 0.9 }),
        ],
    }),
    // A small ring that cannot keep still, motes circling her head this way and that.
    confundida: moment({
        color: 0xb98cff, accent: 0x7fe3ff, hot: 0xe9dcff, seconds: 2.2,
        floor: { power: 0.55, attack: 0.15, hold: 0.8, release: 0.9, spin: 0.9, wobble: 2.7, wave: 0.3, haze: 0.3,
            small: 2.2, jitter: 0.7 },
        emit: [
            emitter('orbit', 7, 0, 0.6, 'dot', { size: [0.1, 0.14], speed: [1.4, 2.2], life: [1.4, 2], erratic: 1 }),
        ],
    }),
    // The small ring trembles; tiny sparks flicker around her.
    nerviosa: moment({
        color: 0x9ff0ff, accent: 0xfff08a, hot: 0xffffff, seconds: 2,
        floor: { power: 0.55, attack: 0.1, hold: 0.8, release: 0.8, spin: 0.9, wobble: 6, wave: 0.25, haze: 0.3,
            small: 2.2, jitter: 1 },
        emit: [
            emitter('flicker', 28, 0, 1.4, 'star', { size: [0.08, 0.12], speed: [0, 0.05], life: [0.15, 0.35], mix: 0.4 }),
        ],
    }),
    // A ring of light scans slowly up her body; a few motes circle her head.
    pensativa: moment({
        color: 0x6fd3ff, accent: 0x8f9dff, hot: 0xdff6ff, seconds: 2.6,
        floor: { power: 0.8, attack: 0.4, hold: 0.7, release: 1.2, spin: 0.3, wave: 0.8, haze: 0.35 },
        column: { power: 0.9, rise: 1.5, hold: 0, release: 0.6, streaks: 0, body: 0 },
        emit: [
            emitter('orbit', 5, 0.2, 0.8, 'dot', { size: [0.08, 0.12], speed: [0.8, 1.2], life: [1.8, 2.4] }),
        ],
    }),
    // Tiny pink sparkles beside her cheeks: the blush IRIS' face does not have.
    avergonzada: moment({
        color: 0xff86b0, accent: 0xffb3cc, hot: 0xffe2ec, seconds: 2.2,
        floor: { power: 0.75, attack: 0.2, hold: 0.6, release: 1, spin: 0.3, wave: 0.5, haze: 0.45 },
        emit: [
            emitter('cheeks', 22, 0, 1.4, 'star', { size: [0.1, 0.15], speed: [0.02, 0.08], life: [0.6, 1], hotness: 0.5 }),
        ],
    }),
});

/** A new mood inside the cooldown: the rings answer in its colour, softly, and nothing more. */
const ECHO = Object.freeze({ power: 0.35, attack: 0.1, hold: 0.2, release: 0.8, spin: 0.5, wave: 0.3, seconds: 1.1 });
/** While she speaks: the rings breathe, and a few motes rise. */
const SPEAKING = Object.freeze({ power: 0.4, spin: 0.35, haze: 0.35, rise: 3, fall: 1.6, trickle: 4 });
/** Speaking with no mood of her own: the room's colours. */
const NEUTRAL = Object.freeze({
    cyber: [0x8defff, 0xffb86b], sakura: [0xff8ac8, 0x8be9ff], hacker: [0x39ff6a, 0x9eff7d], classic: [0xd4a017, 0xa8d8ea],
});

// ── Shaders ────────────────────────────────────────────────────────────────────────────────────
// Every value is finite: no pow of a negative, no atan(0, 0), clamped before it adds. One pixel
// brighter than the bloom can hold became a black block once (bloom_guard.js).

const FLOOR_VERTEX = /* glsl */`
    uniform float uRadius;
    varying vec2 vLocal;
    void main() {
        vLocal = (uv * 2.0 - 1.0) * uRadius;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }`;

const FLOOR_FRAGMENT = /* glsl */`
    uniform vec3 uColor;
    uniform vec3 uAccent;
    uniform float uPower;
    uniform float uRadius;
    uniform vec2 uFeet;
    uniform vec2 uRugCentre;
    uniform float uRugRadius;
    uniform float uPlatform;
    uniform sampler2D uRug;
    uniform float uHasRug;
    uniform float uAwayRadius;
    uniform vec4 uSpinA;
    uniform float uSpinB;
    uniform float uWave;
    uniform float uWaveFront;
    uniform float uInward;
    uniform float uHaze;
    uniform float uShock;
    uniform float uShockPower;
    uniform float uSmall;
    uniform float uJitter;
    uniform float uTime;
    varying vec2 vLocal;

    const float TAU = 6.2831853;
    float gauss(float x, float w) { float k = x / w; return exp(-k * k); }
    vec2 turn(vec2 p, float a) { float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }
    float bandAngle(float r) {
        return r < 0.31 ? uSpinA.x : r < 0.415 ? uSpinA.y : r < 0.475 ? uSpinA.z : r < 0.615 ? uSpinA.w : uSpinB;
    }
    // Away from the platform: the same design as the rug's, drawn. p in design units (1 = rug edge).
    float drawnRings(vec2 p, float r) {
        float a = atan(p.y, p.x + 1e-5) / TAU + bandAngle(r) / TAU;
        float m = gauss(r - 0.235, 0.011) + gauss(r - 0.19, 0.004) * 0.45 + gauss(r - 0.275, 0.004) * 0.4;
        m += gauss(r - 0.355, 0.007) * 0.9;
        m += gauss(r - 0.395, 0.005) * 0.55 * smoothstep(0.3, 0.5, fract(a * 48.0)) * smoothstep(0.9, 0.7, fract(a * 48.0));
        m += gauss(r - 0.45, 0.006) * 0.55 * gauss(fract(a * 96.0) - 0.5, 0.16);
        m += gauss(r - 0.51, 0.008) * 0.95 + gauss(r - 0.585, 0.005) * 0.7;
        m += smoothstep(0.628, 0.64, r) * smoothstep(0.705, 0.692, r) * gauss(fract(a * 24.0 + 0.5) - 0.5, 0.05);
        return m;
    }
    // Light runs around each band as it turns: two soft highlights per ring, its own speed.
    float sweep(vec2 p, float r) {
        float a = atan(p.y, p.x + 1e-5) / TAU;
        float lane = r < 0.31 ? 0.0 : r < 0.415 ? 1.0 : r < 0.475 ? 2.0 : r < 0.615 ? 3.0 : 4.0;
        float head = fract(2.0 * (a + bandAngle(r) * 0.55 + lane * 0.137));
        return gauss(head - 0.5, 0.16);
    }
    // On the platform: the rug's own printed rings, each band turned by its angle.
    float printedRings(vec2 p, float r) {
        vec2 uv = turn(p, bandAngle(r)) * 0.5 + 0.5;
        float lum = dot(texture2D(uRug, uv).rgb, vec3(0.2126, 0.7152, 0.0722));
        return smoothstep(0.16, 0.62, lum) * 1.25 * step(r, 0.73);
    }
    void main() {
        float fromFeet = length(vLocal - uFeet);
        float reach = length(vLocal);
        if (reach > uRadius) discard;

        vec2 rugP = (vLocal - uRugCentre) / uRugRadius;
        vec2 awayP = (vLocal - uFeet) / uAwayRadius;
        float rugR = length(rugP), awayR = length(awayP);
        float printed = uHasRug > 0.5 ? printedRings(rugP, rugR) : drawnRings(rugP, rugR);
        float rings = mix(drawnRings(awayP, awayR), printed, uPlatform);
        float r = mix(awayR, rugR, uPlatform);

        // The ignition runs out from her feet (or in, for sadness); what it passed stays lit.
        float lit = uInward > 0.5 ? smoothstep(0.78 - uWave - 0.05, 0.78 - uWave + 0.03, r)
                                  : smoothstep(r - 0.03, r + 0.05, uWave);
        float front = gauss(r - (uInward > 0.5 ? 0.78 - uWave : uWave), 0.03) * uWaveFront;
        float accentBand = max(step(0.615, r), gauss(r - 0.235, 0.03));
        vec2 ringP = mix(awayP, rugP, uPlatform);
        float run = sweep(ringP, r);
        vec3 lineColour = mix(uColor, uAccent, accentBand * 0.75);
        lineColour = mix(lineColour, vec3(1.0), run * clamp(rings - 0.8, 0.0, 0.5) * 0.6);
        vec3 colour = lineColour * rings * lit * (0.75 + 1.35 * run);
        colour += mix(uAccent, vec3(1.0), 0.4) * front * step(r, 0.75);
        colour += uColor * (gauss(fromFeet, 0.5) * 0.55 + gauss(fromFeet, 1.1) * 0.12) * uHaze;
        colour *= uPower;

        // A small ring that cannot keep still (confusion, nerves).
        float a = atan(vLocal.y - uFeet.y, vLocal.x - uFeet.x + 1e-5);
        float wobble = uJitter * (0.022 * sin(a * 5.0 + uTime * 31.0) + 0.014 * sin(a * 11.0 - uTime * 47.0));
        float dashes = 0.55 + 0.45 * smoothstep(0.2, 0.5, fract(a / TAU * 12.0 + uTime * 0.7));
        colour += mix(mix(uColor, uAccent, 0.5), vec3(1.0), 0.25) * gauss(fromFeet - 0.42 - wobble, 0.014) * dashes * uSmall;
        colour += uColor * gauss(fromFeet - 0.3 + wobble, 0.009) * 0.55 * uSmall;
        colour += uColor * gauss(fromFeet - 0.36, 0.12) * 0.12 * uSmall;

        // The shockwave, across the floor past the platform.
        float shockWidth = 0.03 + uShock * 0.025;
        colour += mix(uColor, vec3(1.0), 0.45) * (gauss(fromFeet - uShock, shockWidth)
            + gauss(fromFeet - uShock * 0.82, shockWidth * 2.5) * 0.25) * uShockPower;

        colour *= smoothstep(uRadius, uRadius * 0.9, reach);
        gl_FragColor = vec4(min(colour, vec3(3.0)), 1.0);
    }`;

const COLUMN_VERTEX = /* glsl */`
    varying vec2 vUv;
    varying float vEdge;
    void main() {
        vUv = uv;
        vec4 view = modelViewMatrix * vec4(position, 1.0);
        vec3 normalView = normalize(normalMatrix * normal);
        vec3 toEye = normalize(-view.xyz + vec3(0.0, 0.0, 1e-5));
        vEdge = 1.0 - abs(dot(normalView, toEye));
        gl_Position = projectionMatrix * view;
    }`;

const COLUMN_FRAGMENT = /* glsl */`
    uniform vec3 uColor;
    uniform vec3 uAccent;
    uniform float uPower;
    uniform float uRise;
    uniform float uFront;
    uniform float uBody;
    uniform float uStreaks;
    uniform float uTime;
    varying vec2 vUv;
    varying float vEdge;
    float hash(float n) { return fract(sin(n) * 43758.5453); }
    float gauss(float x, float w) { float k = x / w; return exp(-k * k); }
    // One strand of light per lane, rising in soft dashes, each at its own pace.
    float strands(vec2 uv) {
        float lanes = 26.0;
        float lane = floor(uv.x * lanes);
        float across = fract(uv.x * lanes) - 0.5 - (hash(lane * 1.7) - 0.5) * 0.5;
        float width = 0.07 + hash(lane * 2.3) * 0.12;
        float pace = 0.35 + hash(lane * 3.1) * 0.75;
        float dash = fract(uv.y * (1.1 + hash(lane * 5.3)) - uTime * pace + hash(lane * 7.7));
        float streak = smoothstep(0.0, 0.55, dash) * smoothstep(1.0, 0.82, dash);
        return gauss(across, width) * streak * (0.35 + 0.65 * hash(lane * 9.1));
    }
    void main() {
        float v = vUv.y;
        // It rises from the platform: no hard edge, it thins out as it goes up.
        float under = smoothstep(uRise + 0.18, uRise - 0.3, v);
        float height = exp(-v * 1.9) * smoothstep(1.0, 0.62, v) * smoothstep(0.0, 0.04, v);
        float edge = 0.35 + 0.65 * vEdge * vEdge;
        float light = strands(vUv) * (0.6 + 0.6 * uStreaks) * edge;
        float pool = exp(-v * 9.0) * (0.25 + 0.75 * vEdge * vEdge) * 0.9;
        vec3 colour = mix(uColor, mix(uAccent, vec3(1.0), 0.35), clamp(light - 0.6, 0.0, 0.4)) * (light + pool) * under * height * uBody;
        float k = (v - uRise) / 0.025;
        colour += mix(uAccent, vec3(1.0), 0.45) * exp(-k * k) * (0.2 + 0.8 * vEdge * vEdge) * uFront * (1.0 - 0.5 * v);
        gl_FragColor = vec4(min(colour * uPower, vec3(3.0)), 1.0);
    }`;

const PARTICLE_VERTEX = /* glsl */`
    attribute vec3 aColor;
    attribute float aSize;
    attribute float aFade;
    attribute float aShape;
    attribute float aSpin;
    uniform float uScale;
    uniform float uNearest;
    varying vec3 vColour;
    varying float vFade;
    varying float vShape;
    varying float vSpin;
    void main() {
        vColour = aColor; vFade = aFade; vShape = aShape; vSpin = aSpin;
        vec4 view = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = aFade > 0.002 ? clamp(aSize * uScale / max(-view.z, uNearest), 1.0, 160.0) : 0.0;
        gl_Position = projectionMatrix * view;
    }`;

const PARTICLE_FRAGMENT = /* glsl */`
    varying vec3 vColour;
    varying float vFade;
    varying float vShape;
    varying float vSpin;
    float dot2(vec2 v) { return dot(v, v); }
    float heart(vec2 p) {    // tip at (0, 0), lobes up to y 1.1 (Inigo Quilez's heart)
        p.x = abs(p.x);
        if (p.y + p.x > 1.0) return sqrt(dot2(p - vec2(0.25, 0.75))) - 0.35355;
        return sqrt(min(dot2(p - vec2(0.0, 1.0)), dot2(p - 0.5 * max(p.x + p.y, 0.0)))) * sign(p.x - p.y);
    }
    void main() {
        vec2 p = gl_PointCoord * 2.0 - 1.0;
        p.y = -p.y;
        float c = cos(vSpin), s = sin(vSpin);
        p = vec2(c * p.x - s * p.y, s * p.x + c * p.y);
        float r = length(p);
        float a;
        if (vShape < 0.5) {
            a = exp(-r * r * 9.0) + 0.3 * exp(-r * r * 2.5);
        } else if (vShape < 1.5) {
            float rays = exp(-abs(p.x) * 18.0) * exp(-abs(p.y) * 2.4) + exp(-abs(p.y) * 18.0) * exp(-abs(p.x) * 2.4);
            a = rays * 0.85 + exp(-r * r * 22.0) + 0.18 * exp(-r * r * 4.0);
        } else if (vShape < 2.5) {
            float d = heart(vec2(p.x, p.y + 0.55) * 1.05);
            a = smoothstep(0.05, -0.05, d) * 0.85 + exp(-max(d, 0.0) * 9.0) * 0.3;
        } else {
            float d = length(vec2(p.x * 2.3, p.y)) - 0.78;
            a = smoothstep(0.12, -0.12, d) * (0.55 + 0.45 * (1.0 - abs(p.y))) + exp(-max(d, 0.0) * 6.0) * 0.15;
        }
        a *= smoothstep(1.0, 0.82, r);
        vec3 colour = mix(vColour, vec3(1.0), clamp(a - 0.75, 0.0, 0.5) * 0.6);
        gl_FragColor = vec4(min(colour * a * vFade, vec3(3.0)), 1.0);
    }`;

function lightMaterial(vertexShader, fragmentShader, uniforms, side = THREE.FrontSide) {
    return new THREE.ShaderMaterial({
        uniforms, vertexShader, fragmentShader,
        blending: THREE.AdditiveBlending,
        transparent: true,
        depthWrite: false,
        side,
    });
}

// ── Particles ──────────────────────────────────────────────────────────────────────────────────

class Motes {
    constructor(count) {
        this.count = count;
        this.position = new Float32Array(count * 3);
        this.colour = new Float32Array(count * 3);
        this.size = new Float32Array(count);
        this.fade = new Float32Array(count);
        this.shape = new Float32Array(count);
        this.spin = new Float32Array(count);
        this.velocity = new Float32Array(count * 3);
        this.hot = new Float32Array(count * 3);
        this.cool = new Float32Array(count * 3);
        this.base = new Float32Array(count);
        this.life = new Float32Array(count);
        this.age = new Float32Array(count);
        this.lift = new Float32Array(count);      // upward acceleration (negative falls)
        this.drag = new Float32Array(count);
        this.sway = new Float32Array(count);
        this.phase = new Float32Array(count);
        this.spinSpeed = new Float32Array(count);
        this.orbit = new Float32Array(count * 4); // radius, angle, speed, height (0 radius: not orbiting)
        this.style = new Uint8Array(count);       // 0 plain, 1 twinkle, 2 pop-in, 3 erratic orbit
        this.dim = new Float32Array(count);
        this.next = 0;
        this.alive = 0;

        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute('position', new THREE.BufferAttribute(this.position, 3).setUsage(THREE.DynamicDrawUsage));
        geometry.setAttribute('aColor', new THREE.BufferAttribute(this.colour, 3).setUsage(THREE.DynamicDrawUsage));
        geometry.setAttribute('aSize', new THREE.BufferAttribute(this.size, 1).setUsage(THREE.DynamicDrawUsage));
        geometry.setAttribute('aFade', new THREE.BufferAttribute(this.fade, 1).setUsage(THREE.DynamicDrawUsage));
        geometry.setAttribute('aShape', new THREE.BufferAttribute(this.shape, 1).setUsage(THREE.DynamicDrawUsage));
        geometry.setAttribute('aSpin', new THREE.BufferAttribute(this.spin, 1).setUsage(THREE.DynamicDrawUsage));
        this.material = lightMaterial(PARTICLE_VERTEX, PARTICLE_FRAGMENT, {
            uScale: { value: 600 }, uNearest: { value: NEAREST },
        });
        this.points = new THREE.Points(geometry, this.material);
        this.points.name = 'emotion_fx_particles';
        this.points.frustumCulled = false;   // world positions, a stale bounding sphere
        this.points.renderOrder = 14;
        const bufferSize = new THREE.Vector2();
        this.points.onBeforeRender = (renderer, scene, camera) => {
            const target = renderer.getRenderTarget();
            const height = target ? target.height : renderer.getDrawingBufferSize(bufferSize).y;
            const fov = camera.isPerspectiveCamera ? camera.fov : 45;
            this.material.uniforms.uScale.value = height / (2 * Math.tan(fov * Math.PI / 360) || 1);
        };
    }

    /** A slot for a new particle: a free one, or else the oldest. */
    take() {
        for (let k = 0; k < this.count; k++) {
            const i = (this.next + k) % this.count;
            if (this.life[i] <= 0) { this.next = (i + 1) % this.count; return i; }
        }
        const i = this.next;
        this.next = (i + 1) % this.count;
        return i;
    }

    update(delta, centre) {
        let alive = 0;
        for (let i = 0; i < this.count; i++) {
            if (this.life[i] <= 0) continue;
            this.age[i] += delta;
            const t = this.age[i] / this.life[i];
            if (t >= 1) {
                this.life[i] = 0;
                this.fade[i] = 0;
                continue;
            }
            alive++;
            const i3 = i * 3, i4 = i * 4;
            if (this.orbit[i4] > 0) {
                // Around her head, which may move: the orbit is kept relative to it.
                let speed = this.orbit[i4 + 2];
                if (this.style[i] === 3) speed *= Math.sin(this.age[i] * 2.3 + this.phase[i] * 6) > -0.2 ? 1 : -1.4;
                this.orbit[i4 + 1] += speed * delta;
                const radius = this.orbit[i4] * (1 + (this.style[i] === 3 ? 0.12 * Math.sin(this.age[i] * 9 + this.phase[i]) : 0));
                this.position[i3] = centre.x + Math.cos(this.orbit[i4 + 1]) * radius;
                this.position[i3 + 1] = centre.y + this.orbit[i4 + 3] + Math.sin(this.age[i] * 1.7 + this.phase[i]) * 0.04;
                this.position[i3 + 2] = centre.z + Math.sin(this.orbit[i4 + 1]) * radius;
            } else {
                const drag = Math.exp(-this.drag[i] * delta);
                this.velocity[i3] *= drag;
                this.velocity[i3 + 2] *= drag;
                this.velocity[i3 + 1] = this.velocity[i3 + 1] * drag + this.lift[i] * delta;
                const sway = Math.sin(this.age[i] * 2.6 + this.phase[i]) * this.sway[i];
                this.position[i3] += (this.velocity[i3] + sway) * delta;
                this.position[i3 + 1] += this.velocity[i3 + 1] * delta;
                this.position[i3 + 2] += (this.velocity[i3 + 2] + sway * 0.6) * delta;
            }
            // Hot when born, its mood's colour as it cools.
            const cool = clamp01(t * 2.5);
            for (let k = 0; k < 3; k++) this.colour[i3 + k] = this.hot[i3 + k] + (this.cool[i3 + k] - this.hot[i3 + k]) * cool;
            let size = this.base[i] * (1 - 0.35 * t);
            let fade = Math.min(1, this.age[i] / 0.12) * (t > 0.55 ? 1 - ease((t - 0.55) / 0.45) : 1);
            if (this.style[i] === 1) size *= 0.75 + 0.25 * Math.sin(this.age[i] * 19 + this.phase[i] * 6);
            if (this.style[i] === 2) {
                const pop = clamp01(this.age[i] / 0.28);
                size *= pop < 1 ? easeOut(pop) * 1.15 : 1;
                fade = Math.min(fade, 1);
            }
            this.size[i] = size;
            this.fade[i] = fade * this.dim[i];
            this.spin[i] += this.spinSpeed[i] * delta;
        }
        this.alive = alive;
        if (alive || this._drawn) {
            const attributes = this.points.geometry.attributes;
            attributes.position.needsUpdate = true;
            attributes.aColor.needsUpdate = true;
            attributes.aSize.needsUpdate = true;
            attributes.aFade.needsUpdate = true;
            attributes.aShape.needsUpdate = true;
            attributes.aSpin.needsUpdate = true;
        }
        this._drawn = alive > 0;
        return alive;
    }

    clear() {
        this.life.fill(0);
        this.fade.fill(0);
        this.alive = 0;
    }
}

// ── The system ─────────────────────────────────────────────────────────────────────────────────

export class EmotionFx {
    /**
     * @param {THREE.Scene} scene
     * @param {object} options
     * @param {() => object|null} options.getAvatar  her AvatarManager avatar: `vrm.humanoid` and `group`
     * @param {() => string} options.getPosture  'standing', 'seated', 'lying' or 'hidden' (her jump)
     * @param {() => boolean} options.reducedMotion  «Reducir movimiento»: off
     * @param {() => string} options.getQuality  'saving' («Ahorro»): the rings only
     * @param {() => THREE.Mesh|null} options.getRug  the circular rug, whose printed rings light up
     * @param {() => string} options.getTheme  the room's theme, for speaking without a mood
     * @param {() => string} options.getAtmosphere  'night' («Noche») softens the light
     * @param {THREE.Camera} options.camera  for the blush sparkles beside her cheeks
     */
    constructor(scene, {
        getAvatar = () => null, getPosture = () => 'standing', reducedMotion = () => false,
        getQuality = () => 'balanced', getRug = () => null, getTheme = () => 'cyber', getAtmosphere = () => 'original',
        camera = null, floorY = -1.185, random = Math.random,
    } = {}) {
        Object.assign(this, { scene, getAvatar, getPosture, reducedMotion, getQuality, getRug, getTheme, getAtmosphere, camera, floorY, random });
        this._enabled = true;
        this.time = 0;
        this.mood = 'neutral';
        this.speaking = false;
        this.speakLevel = 0;
        this._silentSince = -Infinity;
        this._lastBig = -Infinity;
        this._lastEcho = -Infinity;
        this._lastByMood = new Map();
        this.active = null;      // { name, spec, age, mode: 'full'|'reduced'|'light', emitted: Int32Array }
        this.echo = null;        // { age, colour }
        this.angles = new Float32Array(5);

        // Her body this frame (scratch, never reallocated).
        this.body = { found: false, feet: new THREE.Vector3(), hips: new THREE.Vector3(), head: new THREE.Vector3(),
            chest: new THREE.Vector3(), feetLift: 0, standing: false };
        this._floorAt = new THREE.Vector3();
        this._toCamera = new THREE.Vector3();
        this._right = new THREE.Vector3();
        this._colour = new THREE.Color();
        this._accent = new THREE.Color();
        this._mixA = new THREE.Color();
        this._mixB = new THREE.Color();
        this._hot = new THREE.Color();
        this._rugCentre = new THREE.Vector3();
        this._speakPair = [0, 0];
        this._trickleSpec = { color: 0, accent: 0, hot: 0xffffff };
        this.standingWeight = 0;
        this.platformWeight = 0;

        const plane = new THREE.PlaneGeometry(2, 2);
        this.floor = new THREE.Mesh(plane, lightMaterial(FLOOR_VERTEX, FLOOR_FRAGMENT, {
            uColor: { value: new THREE.Color() }, uAccent: { value: new THREE.Color() }, uPower: { value: 0 },
            uRadius: { value: 2 }, uFeet: { value: new THREE.Vector2() }, uRugCentre: { value: new THREE.Vector2() },
            uRugRadius: { value: RUG_RADIUS }, uPlatform: { value: 0 }, uRug: { value: null }, uHasRug: { value: 0 },
            uAwayRadius: { value: AWAY_RADIUS }, uSpinA: { value: new THREE.Vector4() }, uSpinB: { value: 0 },
            uWave: { value: 1 }, uWaveFront: { value: 0 }, uInward: { value: 0 }, uHaze: { value: 0 },
            uShock: { value: 0 }, uShockPower: { value: 0 }, uSmall: { value: 0 }, uJitter: { value: 0 }, uTime: { value: 0 },
        }));
        this.floor.name = 'emotion_fx_floor';
        this.floor.rotation.x = -Math.PI / 2;
        this.floor.renderOrder = 13;   // after the rug (12), which writes no depth either

        const cylinder = new THREE.CylinderGeometry(0.82, 1, 1, 48, 1, true);   // a little narrower at the top
        cylinder.translate(0, 0.5, 0);
        this.column = new THREE.Mesh(cylinder, lightMaterial(COLUMN_VERTEX, COLUMN_FRAGMENT, {
            uColor: { value: new THREE.Color() }, uAccent: { value: new THREE.Color() }, uPower: { value: 0 },
            uRise: { value: 0 }, uFront: { value: 0 }, uBody: { value: 1 }, uStreaks: { value: 0 }, uTime: { value: 0 },
        }, THREE.DoubleSide));
        this.column.name = 'emotion_fx_column';
        this.column.renderOrder = 14;

        this.motes = new Motes(EMOTION_FX.particles);

        this.group = new THREE.Group();
        this.group.name = 'emotion_fx';
        this.group.add(this.floor, this.column, this.motes.points);
        this.group.visible = false;
        this.floor.visible = this.column.visible = this.motes.points.visible = false;
        scene.add(this.group);
    }

    /** Off: nothing shows and nothing starts (video renders, tests). On again: from rest. */
    get enabled() { return this._enabled; }
    set enabled(on) {
        this._enabled = Boolean(on);
        if (!this._enabled) this._clear();
    }

    /** What would draw now: 'off', 'light' («Ahorro»: the rings) or 'full'. */
    get mode() {
        if (!this._enabled || this._safe(this.reducedMotion, false)) return 'off';
        return this._safe(this.getQuality, 'balanced') === 'saving' ? 'light' : 'full';
    }

    /** Links the shaders while the page loads, so that the first moment does not stall a frame. */
    prepare(renderer, camera) {
        if (!renderer?.compile || !camera) return;
        const target = new THREE.WebGLRenderTarget(4, 4);
        const previous = renderer.getRenderTarget();
        const shown = [this.group.visible, this.floor.visible, this.column.visible, this.motes.points.visible];
        this.group.visible = this.floor.visible = this.column.visible = this.motes.points.visible = true;
        try {
            // Into a target, with the room's lights: the same program the room's frames will ask for.
            renderer.setRenderTarget(target);
            renderer.compile(this.group, camera, this.scene);
        } catch (error) {
            console.warn('[emotion_fx] could not prepare the shaders:', error);
        } finally {
            renderer.setRenderTarget(previous);
            [this.group.visible, this.floor.visible, this.column.visible, this.motes.points.visible] = shown;
            target.dispose();
        }
    }

    setMood(emotion) {
        const name = typeof emotion === 'string' ? emotion : 'neutral';
        if (name === this.mood) return;      // each sentence repeats her mood: nothing new
        this.mood = name;
        const spec = MOMENTS[name];
        if (!spec || this.mode === 'off') return;
        const now = this.time;
        const sinceBig = now - this._lastBig;
        const sinceSame = now - (this._lastByMood.get(name) ?? -Infinity);
        if (sinceBig >= EMOTION_FX.cooldown && sinceSame >= EMOTION_FX.repeatAfter) {
            this._start(name, spec);
        } else if (now - this._lastEcho >= EMOTION_FX.echoEvery) {
            this._lastEcho = now;
            this.echo = { age: 0, colour: spec.color, accent: spec.accent };
            this.group.visible = true;
        }
    }

    setSpeaking(speaking) {
        const on = Boolean(speaking);
        if (on === this.speaking) return;
        this.speaking = on;
        if (on) {
            // A reply after a pause swells the rings a little; the next sentence does not.
            this._swell = this.time - this._silentSince >= EMOTION_FX.speakSwellAfter ? 1 : 0;
            if (this.mode !== 'off') this.group.visible = true;
        } else {
            this._silentSince = this.time;
        }
    }

    _start(name, spec) {
        this._readBody();
        const posture = this._safe(this.getPosture, 'standing');
        if (!this.body.found || posture === 'hidden') return;
        this._lastBig = this.time;
        this._lastByMood.set(name, this.time);
        const standing = posture === 'standing' && this.body.standing;
        const mode = this.mode === 'light' ? 'light' : standing ? 'full' : 'reduced';
        if (mode === 'light' && !standing) return;    // «Ahorro» seated: nothing
        // From dark, the rings start where they are printed; already lit, they go on turning.
        if (this.floor.material.uniforms.uPower.value < 0.02) this.angles.fill(0);
        this.active = { name, spec, age: 0, mode, emitted: new Int32Array(spec.emit.length), standing };
        this.echo = null;
        this.group.visible = true;
    }

    update(delta) {
        const dt = Number.isFinite(delta) ? Math.max(0, Math.min(delta, 0.1)) : 0;
        this.time += dt;
        if (!this.speaking && this.speakLevel === 0 && !this.active && !this.echo && this.motes.alive === 0
            && !this.group.visible) return;
        const mode = this.mode;
        if (mode === 'off') { this._clear(); return; }

        this._readBody();
        const posture = this._safe(this.getPosture, 'standing');
        const hidden = posture === 'hidden' || !this.body.found;
        const standing = !hidden && posture === 'standing' && this.body.standing;
        // Lit from dark, the rings are where she is at once; lit, they ease along as she moves.
        const dark = this.floor.material.uniforms.uPower.value < 0.004;
        // Gone in a line of light, the rings go with her at once (the jump has its own ring).
        this.standingWeight = hidden ? 0 : THREE.MathUtils.damp(this.standingWeight, standing ? 1 : 0, standing ? 6 : 12, dt);
        if (this.body.found) {
            const fromRug = this._rugDistance();
            const onPlatform = 1 - clamp01((fromRug - PLATFORM_REACH[0]) / (PLATFORM_REACH[1] - PLATFORM_REACH[0]));
            this.platformWeight = dark ? onPlatform : THREE.MathUtils.damp(this.platformWeight, onPlatform, 5, dt);
        }

        // Speaking: up quickly, down slowly; the first sentence after a pause swells.
        const speakTarget = this.speaking && !hidden ? 1 : 0;
        this.speakLevel = THREE.MathUtils.damp(this.speakLevel, speakTarget, speakTarget ? SPEAKING.rise : SPEAKING.fall, dt);
        if (this.speakLevel < 0.01 && !speakTarget) this.speakLevel = 0;
        if (this._swell > 0) this._swell = Math.max(0, this._swell - dt / 0.9);

        const active = this.active;
        if (active) {
            active.age += dt;
            if (active.age >= active.spec.seconds) this.active = null;
            else if (!hidden && active.mode !== 'light') this._emit(active, dt);
        }
        if (this.echo) {
            this.echo.age += dt;
            if (this.echo.age >= ECHO.seconds) this.echo = null;
        }
        if (this.speaking && this.speakLevel > 0.3 && !hidden && mode === 'full') this._trickle(dt, standing);

        const night = this._safe(this.getAtmosphere, 'original') === 'night' ? EMOTION_FX.nightScale : 1;
        const floorOn = this._updateFloor(dt, night, mode);
        const columnOn = mode === 'full' && this._updateColumn(night);
        this.motes.material.uniforms.uNearest.value = NEAREST;
        const motesOn = mode === 'full' && this.motes.update(dt, this.body.head) > 0;
        if (mode !== 'full' && this.motes.alive) this.motes.clear();

        this.floor.visible = floorOn;
        this.column.visible = columnOn;
        this.motes.points.visible = motesOn;
        this.group.visible = floorOn || columnOn || motesOn || Boolean(this.active || this.echo) || this.speakLevel > 0;
    }

    _updateFloor(dt, night, mode) {
        const u = this.floor.material.uniforms;
        const active = this.active, spec = active?.spec, floor = spec?.floor;
        const standing = this.standingWeight;
        // The moment, the echo and the speaking glow, each with its weight and colour.
        let momentPower = 0, spin = 0, haze = 0, wave = 1, waveFront = 0, inward = 0;
        let shock = 0, shockPower = 0, small = 0, jitter = 0;
        if (floor && active.standing) {
            const t = active.age;
            const env = envelope(t, floor.attack, floor.hold, floor.release);
            momentPower = env * floor.power;
            if (floor.flicker) momentPower *= 1 - floor.flicker * (0.5 + 0.5 * Math.sin(t * 37) * Math.sin(t * 23.7 + 1.3));
            const waveT = clamp01(t / Math.max(0.05, floor.wave));
            wave = easeOut(waveT) * 0.78;
            waveFront = (1 - waveT) * 0.9;
            inward = floor.inward ? 1 : 0;
            spin = floor.spin * (0.25 + 0.75 * env) * (floor.wobble ? Math.sin(t * floor.wobble) : 1);
            haze = floor.haze * env;
            if (floor.shock) {
                const s = clamp01(t / floor.shockTime);
                shock = easeOut(s) * floor.shockReach;
                shockPower = (1 - s) * (1 - s) * floor.shock;
            }
            small = floor.small * env;
            jitter = floor.jitter;
        }
        let echoPower = 0;
        if (this.echo) {
            echoPower = envelope(this.echo.age, ECHO.attack, ECHO.hold, ECHO.release) * ECHO.power;
            spin = Math.max(spin, ECHO.spin * echoPower / ECHO.power);
            if (!floor) {
                const waveT = clamp01(this.echo.age / ECHO.wave);
                wave = easeOut(waveT) * 0.78;
                waveFront = (1 - waveT) * 0.5;
            }
        }
        const breathe = 0.82 + 0.18 * Math.sin(this.time * 2.1);
        const speakPower = this.speakLevel * SPEAKING.power * breathe * (1 + 0.8 * (this._swell ?? 0));
        spin += SPEAKING.spin * this.speakLevel;
        haze = Math.max(haze, SPEAKING.haze * this.speakLevel);

        const total = momentPower + echoPower + speakPower;
        const power = total * standing * night;
        const extra = (shockPower + small) * standing * night;
        if ((power < 0.004 && extra < 0.004) || mode === 'off') {
            u.uPower.value = 0;
            return false;
        }

        // Colour: what lights the most leads.
        const colour = this._colour.setRGB(0, 0, 0), accent = this._accent.setRGB(0, 0, 0);
        if (spec) this._addColour(spec.color, spec.accent, momentPower);
        if (this.echo) this._addColour(this.echo.colour, this.echo.accent, echoPower);
        const speakColours = this._speakingColours();
        this._addColour(speakColours[0], speakColours[1], speakPower);
        if (total > 1e-4) {
            colour.multiplyScalar(1 / total);
            accent.multiplyScalar(1 / total);
        } else if (spec) {
            colour.setHex(spec.color);
            accent.setHex(spec.accent);
        }
        u.uColor.value.copy(colour);
        u.uAccent.value.copy(accent);

        for (let k = 0; k < 5; k++) this.angles[k] += BAND_SPIN[k] * spin * dt;
        u.uSpinA.value.set(this.angles[0], this.angles[1], this.angles[2], this.angles[3]);
        u.uSpinB.value = this.angles[4];
        u.uPower.value = power;
        u.uWave.value = speakPower > momentPower + echoPower ? Math.max(wave, 0.78) : wave;
        u.uWaveFront.value = waveFront;
        u.uInward.value = inward;
        u.uHaze.value = haze;
        u.uShock.value = shock;
        u.uShockPower.value = shockPower * standing * night;
        u.uSmall.value = small * standing * night;
        u.uJitter.value = jitter;
        u.uTime.value = this.time;
        this._placeFloor(shock);
        return true;
    }

    _addColour(hex, hexAccent, weight) {
        if (weight <= 0) return;
        this._colour.add(this._mixA.setHex(hex).multiplyScalar(weight));
        this._accent.add(this._mixB.setHex(hexAccent).multiplyScalar(weight));
    }

    /** Over the rug's centre while she stands on it (its rings are hers), at her feet elsewhere. */
    _placeFloor(shock) {
        const u = this.floor.material.uniforms;
        const rug = this._safe(this.getRug, null);
        const platform = rug ? this.platformWeight : 0;
        const feet = this.body.feet;
        const rugCentre = rug ? rug.getWorldPosition(this._rugCentre) : this._rugCentre.set(0, this.floorY, 0);
        const cx = feet.x + (rugCentre.x - feet.x) * platform;
        const cz = feet.z + (rugCentre.z - feet.z) * platform;
        const y = (rug ? rugCentre.y : this.floorY) + FLOOR_LIFT;
        this.floor.position.set(cx, y, cz);
        // Disc-local: x is world x, y is world -z (the plane lies face up).
        u.uFeet.value.set(feet.x - cx, -(feet.z - cz));
        u.uRugCentre.value.set(rugCentre.x - cx, -(rugCentre.z - cz));
        const rugRadius = rug?.geometry?.parameters?.radius ?? RUG_RADIUS;
        u.uRugRadius.value = rugRadius;
        const map = platform > 0.01 ? rug?.material?.map ?? null : null;
        u.uRug.value = map;
        u.uHasRug.value = map ? 1 : 0;
        u.uPlatform.value = platform;
        const design = platform > 0.5 ? rugRadius * RUG_DESIGN : AWAY_RADIUS * RUG_DESIGN;
        const radius = Math.max(design + 0.12, shock + 0.25, 0.9);
        u.uRadius.value = radius;
        this.floor.scale.set(radius, radius, 1);
    }

    _updateColumn(night) {
        const active = this.active, column = active?.spec?.column;
        const u = this.column.material.uniforms;
        if (!column || active.mode !== 'full' || this.standingWeight < 0.05) { u.uPower.value = 0; return false; }
        const t = active.age;
        const env = envelope(t, column.attack, column.rise + column.hold, column.release);
        if (env <= 0.002) { u.uPower.value = 0; return false; }
        const riseT = clamp01(t / column.rise);
        let power = env * column.power * this.standingWeight * night;
        if (column.flicker) power *= 1 - column.flicker * (0.5 + 0.5 * Math.sin(t * 41) * Math.sin(t * 17.3 + 0.7));
        const spec = active.spec;
        u.uColor.value.setHex(spec.color);
        u.uAccent.value.setHex(spec.accent);
        u.uPower.value = power;
        u.uRise.value = easeOut(riseT) * 1.1;
        u.uFront.value = column.body ? (1 - riseT) * 0.9 : 1 - ease(clamp01((t - column.rise * 0.7) / (column.rise * 0.5)));
        u.uBody.value = column.body;
        u.uStreaks.value = column.streaks;
        u.uTime.value = this.time;
        const { feet, head } = this.body;
        const height = Math.max(0.8, head.y - this._floorY() + HEAD_ROOM);
        this.column.position.set(feet.x, this._floorY() + FLOOR_LIFT, feet.z);
        this.column.scale.set(COLUMN_RADIUS, height, COLUMN_RADIUS);
        return true;
    }

    // ── Particles: where each kind is born ──

    _emit(active, dt) {
        const reduced = active.mode === 'reduced';
        const age = active.age, emitters = active.spec.emit;
        for (let k = 0; k < emitters.length; k++) {
            const emitter = emitters[k];
            if (age < emitter.from) continue;
            const count = reduced ? Math.ceil(emitter.count * 0.5) : emitter.count;
            const span = Math.max(1e-3, emitter.to - emitter.from);
            const due = Math.min(count, Math.floor(count * clamp01((age - emitter.from) / span)) + 1);
            for (; active.emitted[k] < due; active.emitted[k]++) this._spawn(emitter, active.spec, reduced);
        }
    }

    _trickle(dt, standing) {
        this._trickleOwed = (this._trickleOwed ?? 0) + dt * SPEAKING.trickle;
        if (this._trickleOwed < 1) return;
        this._trickleOwed -= 1;
        const colours = this._speakingColours(), spec = MOMENTS[this.mood], trickle = this._trickleSpec;
        trickle.color = colours[0];
        trickle.accent = colours[1];
        trickle.hot = spec?.hot ?? 0xffffff;
        this._spawn(TRICKLE, trickle, !standing);
    }

    _spawn(emitter, spec, reduced) {
        const m = this.motes, R = this.random, i = m.take(), i3 = i * 3, i4 = i * 4;
        const { feet, hips, head, chest } = this.body;
        const angle = R() * Math.PI * 2, cos = Math.cos(angle), sin = Math.sin(angle);
        const speed = emitter.speed ? between(emitter.speed, R) : 0.75;
        let x = 0, y = 0, z = 0, vx = 0, vy = 0, vz = 0;
        let lift = 0, drag = 0.6, sway = 0, style = 0, spin = 0;
        m.orbit[i4] = 0;
        let kind = emitter.kind;
        // Seated or lying, nothing is born at her feet: it starts around her body.
        if (reduced && (kind === 'rise' || kind === 'trickle')) kind = 'body';
        switch (kind) {
            case 'rise': case 'trickle': {
                const r = kind === 'trickle' ? 0.2 + R() * 0.35 : 0.22 + R() * 0.4;
                x = feet.x + cos * r; z = feet.z + sin * r; y = this._floorY() + 0.03 + R() * 0.12;
                const swirl = (R() - 0.5) * 0.5;
                vx = -sin * swirl + cos * 0.05; vz = cos * swirl + sin * 0.05; vy = speed;
                lift = 0.1; drag = 0.5;
                if (emitter.turbulence) sway = (R() - 0.5) * emitter.turbulence;
                break;
            }
            case 'body': {
                const along = R();
                const r = 0.18 + R() * 0.3;
                x = hips.x + (head.x - hips.x) * along + cos * r;
                y = hips.y + (head.y - hips.y) * along;
                z = hips.z + (head.z - hips.z) * along + sin * r;
                vy = speed * 0.5; lift = 0.05; drag = 0.8; sway = (R() - 0.5) * 0.1;
                break;
            }
            case 'burst': {
                const r = 0.14 + R() * 0.2;
                const along = 0.35 + R() * 0.45;
                x = chest.x + cos * r; z = chest.z + sin * r;
                y = chest.y + (head.y - chest.y) * along;
                vx = cos * speed * 0.7; vz = sin * speed * 0.7; vy = speed * (0.6 + R() * 0.6);
                lift = -0.6; drag = 1.6; style = 1; spin = (R() - 0.5) * 2;
                break;
            }
            case 'pop': {
                const r = 0.1 + R() * 0.15;
                x = head.x + cos * r; z = head.z + sin * r; y = head.y + 0.05 + R() * 0.2;
                vx = cos * speed; vz = sin * speed; vy = speed * (0.4 + R() * 0.5);
                lift = -0.4; drag = 3; style = 1;
                break;
            }
            case 'fall': {
                const r = 0.15 + R() * 0.6;
                x = head.x + cos * r; z = head.z + sin * r; y = head.y + 0.25 + R() * 0.35;
                vy = -speed; lift = 0; drag = 0; sway = (R() - 0.5) * 0.16;
                break;
            }
            case 'hearts': {
                const r = 0.25 + R() * 0.28;
                const along = R() * 0.7;
                x = chest.x + cos * r; z = chest.z + sin * r; y = chest.y + (head.y - chest.y) * along;
                vy = speed; lift = 0.02; drag = 0.3; sway = (R() - 0.5) * 0.26; style = 2;
                spin = (R() - 0.5) * 0.6;
                break;
            }
            case 'motes': {
                const along = R();
                const r = 0.2 + R() * 0.45;
                x = hips.x + cos * r; z = hips.z + sin * r; y = hips.y + (head.y - hips.y) * along;
                vy = speed; lift = 0; drag = 0; sway = (R() - 0.5) * 0.06;
                break;
            }
            case 'orbit': {
                m.orbit[i4] = 0.36 + R() * 0.14;
                m.orbit[i4 + 1] = angle;
                m.orbit[i4 + 2] = speed * (R() < 0.5 ? -1 : 1);
                m.orbit[i4 + 3] = -0.12 + R() * 0.28;
                style = emitter.erratic ? 3 : 0;
                x = head.x; y = head.y; z = head.z;
                break;
            }
            case 'flicker': {
                const along = R();
                const r = 0.28 + R() * 0.28;
                x = hips.x + (head.x - hips.x) * along + cos * r;
                y = hips.y + (head.y - hips.y) * along + 0.1;
                z = hips.z + (head.z - hips.z) * along + sin * r;
                vy = speed; drag = 2; style = 1;
                break;
            }
            case 'cheeks': {
                // Beside her cheeks as the camera sees them: her blush, which IRIS' face lacks.
                this._cameraRight(head);
                const side = R() < 0.5 ? -1 : 1;
                const r = this._right;
                const out = 0.11 + R() * 0.07;
                x = head.x + r.x * side * out + this._toCamera.x * 0.1;
                y = head.y - 0.06 + (R() - 0.5) * 0.08;
                z = head.z + r.z * side * out + this._toCamera.z * 0.1;
                vy = speed; vx = r.x * side * 0.03; vz = r.z * side * 0.03; drag = 1.5; style = 1;
                break;
            }
            default:
                break;
        }
        m.position[i3] = x; m.position[i3 + 1] = y; m.position[i3 + 2] = z;
        m.velocity[i3] = vx; m.velocity[i3 + 1] = vy; m.velocity[i3 + 2] = vz;
        // Its colour: hot at birth, cooling to the mood's (or its accent).
        const cool = this._mixA.setHex(R() < (emitter.mix ?? 0.25) ? spec.accent : spec.color);
        const hot = this._hot.setHex(spec.hot ?? 0xffffff);
        m.hot[i3] = hot.r; m.hot[i3 + 1] = hot.g; m.hot[i3 + 2] = hot.b;
        m.cool[i3] = cool.r; m.cool[i3 + 1] = cool.g; m.cool[i3 + 2] = cool.b;
        // Born hot (sparks, stars) or in its own colour (motes, hearts mostly).
        const hotness = emitter.hotness ?? (kind === 'fall' || kind === 'motes' || kind === 'orbit' ? 0 : 1);
        for (let k = 0; k < 3; k++) m.hot[i3 + k] = m.cool[i3 + k] + (m.hot[i3 + k] - m.cool[i3 + k]) * hotness;
        m.base[i] = emitter.size ? between(emitter.size, R) : 0.05;
        m.size[i] = 0;
        m.shape[i] = emitter.shape ?? 0;
        // Stars nearly upright, hearts a little tilted, petals turning; a falling tear hangs straight.
        const falls = kind === 'fall';
        m.spin[i] = falls ? 0 : emitter.shape === SHAPES.star ? R() * 0.4 - 0.2 : emitter.shape === SHAPES.heart ? (R() - 0.5) * 0.5 : R() * Math.PI;
        m.spinSpeed[i] = falls ? 0 : emitter.shape === SHAPES.petal ? (R() - 0.5) * 3 : spin * 0.3;
        m.life[i] = emitter.life ? between(emitter.life, R) : 1.3;
        m.age[i] = 0;
        m.lift[i] = lift;
        m.drag[i] = drag;
        m.sway[i] = sway;
        m.phase[i] = R() * Math.PI * 2;
        m.style[i] = style;
        m.dim[i] = (emitter.dim ?? 1) * (reduced ? 0.85 : 1);
        m.fade[i] = 0;
    }

    // ── Her body ──

    /** Feet, hips, head and chest in the world, from her humanoid; a PMX without one, from her root. */
    _readBody() {
        const body = this.body;
        body.found = false;
        const avatar = this._safe(this.getAvatar, null);
        const humanoid = avatar?.vrm?.humanoid;
        const bone = humanoid?.getRawBoneNode ? humanoid : null;
        const head = bone?.getRawBoneNode('head'), hips = bone?.getRawBoneNode('hips');
        const left = bone?.getRawBoneNode('leftFoot'), right = bone?.getRawBoneNode('rightFoot');
        if (head && hips && left && right) {
            head.getWorldPosition(body.head);
            hips.getWorldPosition(body.hips);
            left.getWorldPosition(body.feet);
            right.getWorldPosition(this._floorAt);
            body.feetLift = Math.min(body.feet.y, this._floorAt.y) - this._floorY();
            body.feet.add(this._floorAt).multiplyScalar(0.5);
            body.found = true;
        } else if (avatar?.group?.getWorldPosition) {
            avatar.group.getWorldPosition(body.feet);
            body.feet.y = this._floorY();
            body.hips.copy(body.feet); body.hips.y += PMX_HIPS;
            body.head.copy(body.feet); body.head.y += PMX_HEAD;
            body.feetLift = 0;
            body.found = true;
        }
        if (!body.found) return body;
        if (avatar?.group && avatar.group.visible === false) body.found = false;
        body.chest.copy(body.hips).lerp(body.head, 0.55);
        // Standing: feet on the floor and her head well above them.
        body.standing = body.feetLift < STAND_FEET && body.head.y - body.feet.y > STAND_HEAD;
        return body;
    }

    _floorY() {
        const rug = this._safe(this.getRug, null);
        return rug && this.platformWeight > 0.5 ? rug.getWorldPosition(this._rugCentre).y : this.floorY;
    }

    _rugDistance() {
        const rug = this._safe(this.getRug, null);
        if (!rug) return Infinity;
        rug.getWorldPosition(this._rugCentre);
        return Math.hypot(this.body.feet.x - this._rugCentre.x, this.body.feet.z - this._rugCentre.z);
    }

    _cameraRight(head) {
        const camera = this.camera;
        if (!camera) { this._right.set(1, 0, 0); this._toCamera.set(0, 0, 1); return; }
        this._toCamera.setFromMatrixPosition(camera.matrixWorld).sub(head).setY(0);
        if (this._toCamera.lengthSq() < 1e-6) this._toCamera.set(0, 0, 1);
        this._toCamera.normalize();
        this._right.set(this._toCamera.z, 0, -this._toCamera.x);
    }

    /** Her mood's colours, or the room's when she has none (a reused pair: no allocation). */
    _speakingColours() {
        const spec = MOMENTS[this.mood];
        if (!spec) return NEUTRAL[this._safe(this.getTheme, 'cyber')] ?? NEUTRAL.cyber;
        this._speakPair[0] = spec.color;
        this._speakPair[1] = spec.accent;
        return this._speakPair;
    }

    _safe(read, fallback) {
        try {
            const value = read();
            return value ?? fallback;
        } catch {
            return fallback;
        }
    }

    _clear() {
        this.active = null;
        this.echo = null;
        this.speakLevel = 0;
        this._swell = 0;
        this.motes.clear();
        this.floor.material.uniforms.uPower.value = 0;
        this.column.material.uniforms.uPower.value = 0;
        this.floor.visible = this.column.visible = this.motes.points.visible = false;
        this.group.visible = false;
    }

    dispose() {
        this._clear();
        this.group.removeFromParent();
        this.floor.geometry.dispose();
        this.floor.material.dispose();
        this.column.geometry.dispose();
        this.column.material.dispose();
        this.motes.points.geometry.dispose();
        this.motes.material.dispose();
    }
}

/** The motes that rise while she speaks. */
const TRICKLE = emitter('trickle', 1, 0, 0, 'dot', { size: [0.045, 0.075], speed: [0.25, 0.5], life: [1.2, 1.8], dim: 0.6 });
