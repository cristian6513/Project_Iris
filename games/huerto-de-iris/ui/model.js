/**
 * Lógica sin DOM de Huerto de Iris: textos, tiempos, navigate() y el mensaje
 * para «Cuidar con Iris». Se prueba en Node.
 */
import { sdkJsonBytes, askProblem, isPlainObject, ASK_DATA_MAX } from './sdk.js';

export const APP_ID = 'huerto-de-iris';
export const PLOTS = 6;
export const CROP_IDS = Object.freeze(['chispa', 'lunabaya', 'azucena', 'nubecilla', 'aurora', 'campanilla', 'cristalina']);
export const CROP_NAMES = Object.freeze({
  chispa: 'Chispa de rocío',
  lunabaya: 'Lunabaya',
  nubecilla: 'Nubecilla',
  campanilla: 'Campanilla estelar',
  cristalina: 'Cristalina',
  azucena: 'Azucena solar',
  aurora: 'Helecho aurora',
});
export const CROP_COLORS = Object.freeze({
  chispa: '#ffe27a',
  lunabaya: '#a184ff',
  nubecilla: '#ffb3d9',
  campanilla: '#6fa8ff',
  cristalina: '#4fe8d6',
  azucena: '#ffad64',
  aurora: '#b7a1ff',
});
export const STAGE_INDEX = Object.freeze({ vacia: -1, semilla: 0, brote: 1, creciendo: 2, casi: 3, lista: 4 });
export const STAGE_LABEL = Object.freeze({
  vacia: 'Vacía',
  semilla: 'Recién sembrada',
  brote: 'Brote',
  creciendo: 'Creciendo',
  casi: 'Casi lista',
  lista: '¡Lista para cosechar!',
});
export const SECTIONS = Object.freeze(['parcela', 'tienda', 'cesta', 'mejoras', 'metas']);

export const cropName = (id) => CROP_NAMES[id] || id || '';

/** «menos de 1 min», «12 min», «1 h 05 min», «6 h». */
export function formatRemaining(seconds) {
  const s = Math.max(0, Math.ceil(Number(seconds) || 0));
  if (s <= 0) return 'lista';
  if (s < 60) return 'menos de 1 min';
  const mins = Math.ceil(s / 60);
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h} h ${String(m).padStart(2, '0')} min` : `${h} h`;
}

/** Duración de crecimiento de la tienda: «2 min», «1 h», «6 h». */
export function formatGrow(seconds) {
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.round(m / 60)} h`;
}

export function clockTime(ms) {
  return new Date(ms).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
}

/**
 * Segundos que faltan según el reloj local. `offset` = now_ms del backend − Date.now()
 * al recibir el estado, para no depender de que los relojes coincidan.
 */
export function liveRemaining(plot, offset = 0, now = Date.now()) {
  if (!plot || !plot.crop || !plot.ready_at_ms) return 0;
  return Math.max(0, Math.ceil((plot.ready_at_ms - (now + offset)) / 1000));
}

export function liveProgress(plot, offset = 0, now = Date.now()) {
  if (!plot || !plot.crop) return 0;
  if (plot.ready) return 1;
  const rem = liveRemaining(plot, offset, now);
  if (rem <= 0) return 1;
  // progress y remaining_s llegan juntos: el total se deduce de ambos.
  const p0 = Math.min(0.999, Math.max(0, Number(plot.progress) || 0));
  const total = (Number(plot.remaining_s) || 0) / (1 - p0);
  return total > 0 ? Math.min(1, Math.max(0, 1 - rem / total)) : 0;
}

/**
 * Lo que acepta navigate(), p. ej. desde openApp('huerto-de-iris', datos):
 * {} | { plot: 1–6 } | { section: 'parcela'|'tienda'|'cesta'|'mejoras' } | ambos.
 * Devuelve el objeto normalizado o null si no es válido.
 */
export function parseNavigate(payload) {
  if (payload == null) return {};
  if (!isPlainObject(payload)) return null;
  const keys = Object.keys(payload);
  if (keys.some((k) => k !== 'plot' && k !== 'section')) return null;
  const out = {};
  if ('plot' in payload) {
    if (!Number.isInteger(payload.plot) || payload.plot < 1 || payload.plot > PLOTS) return null;
    out.plot = payload.plot;
  }
  if ('section' in payload) {
    if (typeof payload.section !== 'string' || !SECTIONS.includes(payload.section)) return null;
    out.section = payload.section;
  }
  return out;
}

function nonZero(obj) {
  const out = {};
  for (const id of CROP_IDS) if (obj && Number(obj[id]) > 0) out[id] = Number(obj[id]);
  return out;
}

/** Resumen de conteos: { ready, growing, empty }. */
export function counts(state) {
  const plots = Array.isArray(state?.plots) ? state.plots : [];
  let ready = 0, growing = 0, empty = 0;
  for (const p of plots) {
    if (!p.crop) empty++;
    else if (p.ready) ready++;
    else growing++;
  }
  return { ready, growing, empty };
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/**
 * Texto y datos para context.askIris({ text, data }). Se prepara antes del clic.
 * text 1–300 caracteres, sin «/» inicial; data <= 4096 bytes (medida de Core).
 */
export function buildAsk(state) {
  if (!state || !Array.isArray(state.plots)) return null;
  const c = counts(state);
  const parts = [];
  if (c.ready) parts.push(plural(c.ready, 'lista para cosechar', 'listas para cosechar'));
  if (c.growing) parts.push(plural(c.growing, 'creciendo', 'creciendo'));
  if (c.empty) parts.push(plural(c.empty, 'vacía', 'vacías'));
  let text = `Mira mi Huerto de Iris: ${parts.join(', ')}. ¿Me ayudas a cuidarlo?`;
  if (state.iris?.care_available) text += ' Hoy todavía puedes darle tu cuidado diario.';
  const data = {
    app: APP_ID,
    monedas: Number(state.coins) || 0,
    parcelas: state.plots.slice(0, PLOTS).map((p) => ({
      n: p.plot,
      cultivo: p.crop || '',
      etapa: p.stage,
      faltan_min: p.crop && !p.ready ? Math.ceil((Number(p.remaining_s) || 0) / 60) : 0,
      regada: Boolean(p.watered),
    })),
    semillas: nonZero(state.seeds),
    cesta: nonZero(state.basket),
    mejoras: Object.keys(state.upgrades || {}).filter((k) => state.upgrades[k]),
    cuidado_diario_disponible: Boolean(state.iris?.care_available),
  };
  if (sdkJsonBytes(data) > ASK_DATA_MAX) { delete data.cesta; delete data.semillas; }
  const req = { text, data };
  return askProblem(req) ? null : req;
}

/** Datos del widget y una firma para dibujar solo cuando algo cambia. */
export function widgetSummary(state, offset = 0, now = Date.now()) {
  const c = counts(state);
  const cells = (state?.plots || []).slice(0, PLOTS).map((p) => ({
    plot: p.plot, crop: p.crop || '', stage: p.stage || 'vacia', ready: Boolean(p.ready),
  }));
  let next = null;
  for (const p of state?.plots || []) {
    if (!p.crop || p.ready) continue;
    const rem = liveRemaining(p, offset, now);
    if (!next || rem < next.remaining) next = { plot: p.plot, crop: p.crop, remaining: rem };
  }
  const firstReady = (state?.plots || []).find((p) => p.ready);
  const nextText = next ? `${cropName(next.crop)} en ${formatRemaining(next.remaining)}` : '';
  const sig = JSON.stringify([c, Number(state?.coins) || 0, cells.map((x) => x.crop + x.stage), nextText]);
  return { ...c, coins: Number(state?.coins) || 0, cells, next, nextText, firstReady: firstReady?.plot || 0, sig };
}

/**
 * Qué decir tras context.askIris(). IRIS devuelve { sent, reason } y, cuando
 * rechaza, puede traer su propio texto: se muestra tal cual en lugar del código
 * («refused»). El nombre exacto de ese campo no está en la guía; se aceptan
 * message, detail, error y reason_text, en ese orden.
 */
export const ASK_SENT_TEXT = 'Mensaje enviado a Iris. Verás aquí lo que haga.';
export const ASK_OFFLINE_TEXT = 'Iris no está conectada ahora; revisa el chat.';
const ASK_REASON_TEXT = Object.freeze({
  refused: 'Iris no aceptó el mensaje; mira el chat para saber por qué.',
  gesture: 'Hace falta pulsar el botón otra vez para enviarlo.',
  disabled: 'Los mensajes de esta app a Iris están desactivados en Administrar aplicaciones.',
  busy: 'Iris está ocupada con otra cosa; inténtalo en un momento.',
});

function irisText(v) {
  if (typeof v !== 'string') return '';
  const t = v.replace(/\s+/g, ' ').trim();
  return t.length > 160 ? `${t.slice(0, 159)}…` : t;
}

export function askOutcome(result) {
  if (result && result.sent === true) return { kind: 'sent', text: ASK_SENT_TEXT };
  const reason = typeof result?.reason === 'string' ? result.reason : '';
  if (reason === 'cancelled') return { kind: 'cancelled', text: 'Envío cancelado.' };
  if (reason === 'offline') return { kind: 'offline', text: ASK_OFFLINE_TEXT };
  const detail = irisText(result?.message) || irisText(result?.detail) || irisText(result?.error) || irisText(result?.reason_text);
  if (detail) return { kind: 'error', text: `Iris no lo aceptó: ${detail}` };
  if (ASK_REASON_TEXT[reason]) return { kind: 'error', text: ASK_REASON_TEXT[reason] };
  return { kind: 'error', text: reason ? `No se pudo enviar (${irisText(reason)}).` : 'No se pudo enviar.' };
}

/** Texto para un askIris que lanza una excepción (el mensaje lo pone IRIS). */
export function askErrorOutcome(error) {
  const text = irisText(error?.message) || irisText(typeof error === 'string' ? error : '');
  return { kind: 'error', text: text ? `No se pudo enviar: ${text}` : 'No se pudo enviar.' };
}

/**
 * Parcelas cuyo aviso pidió el backend (plot.notice) pero que no aparecen en
 * context.scheduledNotices(): IRIS lo rechazó (avisos desactivados o cuota de
 * avisos nuevos por hora). Core no se lo dice al backend; esta es la única pista.
 */
export function missingNotices(state, noticeKeys, offset = 0, now = Date.now()) {
  if (!state || !Array.isArray(state.plots) || !noticeKeys) return [];
  const out = [];
  for (const p of state.plots) {
    if (!p || !p.notice || !p.crop || p.ready) continue;
    if (liveRemaining(p, offset, now) <= 5) continue;
    if (!noticeKeys.has(`parcela_${p.plot}`)) out.push(p.plot);
  }
  return out;
}

export function missingNoticeText(plots) {
  if (!plots || !plots.length) return '';
  const which = plots.length === 1 ? `de la parcela ${plots[0]}` : `de las parcelas ${plots.slice(0, -1).join(', ')} y ${plots[plots.length - 1]}`;
  return `IRIS no aceptó el aviso ${which} (quizá los avisos están desactivados o hubo muchos seguidos). Pásate a mirarla tú cuando quieras.`;
}
