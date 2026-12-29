/** What «Estado de Iris» says, in the person's words. Pure text: panel.js puts it on screen. */
import { EMOTIONS, canonicalEmotion } from './emotions.js?v=3';

export const BRAIN_HINT = 'Cuando IRIS te responda, aquí verás qué dijo y con qué ánimo.';

/** The last thing IRIS answered in the conversation the chat shows, as «Estado de Iris» takes it. */
export function lastReply(entries = []) {
    const entry = (Array.isArray(entries) ? entries : [])
        .findLast((item) => (item?.sender || item?.role) === 'IRIS' && String(item.text || item.content || '').trim());
    return entry ? { text: String(entry.text || entry.content), emocion: entry.emotion || '' } : null;
}

export function brainSummary(text = '', emotion = '') {
    const reply = String(text ?? '').trim();
    const name = canonicalEmotion(emotion);
    const known = emotion && Object.hasOwn(EMOTIONS, name) ? name : '';
    return { reply, mood: known ? `Ánimo: ${known}` : '', hint: reply ? '' : BRAIN_HINT };
}
