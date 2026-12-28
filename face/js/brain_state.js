/** What «Estado de Iris» says, in the person's words. Pure text: panel.js puts it on screen. */
import { EMOTIONS, canonicalEmotion } from './emotions.js?v=3';

export const BRAIN_HINT = 'Todavía no has hablado con IRIS. Cuando IRIS te responda, aquí verás qué dijo y con qué ánimo.';

export function brainSummary(text = '', emotion = '') {
    const reply = String(text ?? '').trim();
    const name = canonicalEmotion(emotion);
    const known = emotion && Object.hasOwn(EMOTIONS, name) ? name : '';
    return { reply, mood: known ? `Ánimo: ${known}` : '', hint: reply ? '' : BRAIN_HINT };
}
