/** Música local y efectos del arcade, con un solo contexto de audio por ventana. */
const MUSIC_VOLUME = 0.24;

export function createSound(onMusicError) {
  let context = null;
  let recording = null, source = null;
  let wanted = false, offset = 0, startedAt = 0;
  const effects = new Set();

  function open() {
    const Audio = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!Audio) return null;
    context ||= new Audio();
    return context;
  }

  function beep(f0, f1, duration, type = 'square', volume = 0.05, delay = 0) {
    try {
      const audio = open();
      if (!audio) return;
      if (audio.state === 'suspended') audio.resume().catch(() => {});
      const t = audio.currentTime + delay;
      const tone = audio.createOscillator();
      const gain = audio.createGain();
      tone.type = type;
      tone.frequency.setValueAtTime(f0, t);
      tone.frequency.exponentialRampToValueAtTime(f1, t + duration);
      gain.gain.setValueAtTime(volume, t);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + duration);
      tone.connect(gain).connect(audio.destination);
      effects.add(tone);
      tone.onended = () => { effects.delete(tone); tone.disconnect(); gain.disconnect(); };
      tone.start(t);
      tone.stop(t + duration + 0.02);
    } catch { /* El juego sigue si el audio no está disponible. */ }
  }

  async function startMusic() {
    try {
      const audio = open();
      if (!audio) throw new Error('AudioContext no disponible');
      if (audio.state === 'suspended') await audio.resume();
      if (!wanted || context !== audio || source) return;
      recording ||= import('./audio/salto-de-neon.json', { with: { type: 'json' } })
        .then(({ default: track }) => audio.decodeAudioData(Uint8Array.from(atob(track.audio), c => c.charCodeAt(0)).buffer));
      const buffer = await recording;
      if (!wanted || context !== audio || source) return;
      const track = audio.createBufferSource();
      const gain = audio.createGain();
      track.buffer = buffer;
      track.loop = true;
      gain.gain.value = MUSIC_VOLUME;
      track.connect(gain).connect(audio.destination);
      track.onended = () => { track.disconnect(); gain.disconnect(); };
      startedAt = audio.currentTime;
      track.start(0, offset);
      source = track;
    } catch {
      if (wanted) onMusicError?.();
    }
  }

  function setMusic(playing, reset = false) {
    wanted = playing;
    if (source && (!playing || reset)) {
      offset = (offset + context.currentTime - startedAt) % source.buffer.duration;
      source.stop();
      source = null;
    }
    if (reset) offset = 0;
    if (playing && !source) void startMusic();
  }

  function silenceEffects() {
    for (const tone of effects) tone.stop();
    effects.clear();
  }

  return {
    jump: () => beep(420, 840, 0.09),
    chip: () => beep(1200, 1600, 0.06, 'triangle', 0.04),
    hit: () => beep(260, 70, 0.28, 'sawtooth', 0.06),
    best: () => { beep(660, 990, 0.1, 'triangle'); beep(990, 1320, 0.12, 'triangle', 0.05, 0.11); },
    duck: () => beep(300, 180, 0.07, 'triangle', 0.035),
    jump2: () => beep(620, 1240, 0.1, 'triangle', 0.045),
    power: () => { beep(520, 780, 0.08, 'triangle'); beep(780, 1170, 0.1, 'triangle', 0.05, 0.09); },
    boss: () => { beep(140, 90, 0.35, 'sawtooth'); beep(120, 70, 0.4, 'sawtooth', 0.05, 0.38); },
    shot: laser => beep(laser ? 740 : 230, laser ? 240 : 75, 0.16, laser ? 'square' : 'sawtooth', 0.032),
    core: () => { beep(660, 700, 0.15, 'sine', 0.055); beep(990, 1040, 0.19, 'triangle', 0.035, 0.08); },
    bossImpact: () => { beep(220, 64, 0.24, 'triangle', 0.07); beep(680, 920, 0.13, 'sine', 0.04, 0.035); },
    win: () => { beep(523, 784, 0.1, 'triangle'); beep(784, 1046, 0.1, 'triangle', 0.05, 0.11); beep(1046, 1568, 0.16, 'triangle', 0.05, 0.22); },
    setMusic,
    silenceEffects,
    close() {
      setMusic(false, true);
      silenceEffects();
      context?.close().catch(() => {});
      context = recording = null;
    },
  };
}
