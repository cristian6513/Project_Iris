/**
 * What the person reads for a caught error.
 *
 * IRIS' own errors carry a Spanish sentence, thrown with it or sent by Core. The browser's («Failed
 * to fetch», «Unexpected token '<'…») and bare codes («HTTP 500») do not: they become a next step,
 * and the original stays in the console.
 */

const RAW = new Set(['TypeError', 'SyntaxError', 'RangeError', 'ReferenceError', 'EvalError', 'URIError',
    'AbortError', 'NetworkError', 'TimeoutError', 'NotSupportedError', 'InvalidStateError', 'QuotaExceededError']);
const CODE = /(?:^|[\s:])HTTP(?:\s+[\d/]+)?\s*(?:desconocido|undefined)?\s*$|^\s*(?:HTTP\s*)?\d{3}\s*$/i;
const OFFLINE = 'No pude conectar con IRIS. Espera un momento; si sigue igual, cierra la app y vuelve a abrirla.';

export function errorText(error, fallback = 'No se pudo completar. Vuelve a intentarlo en un momento.') {
    const message = String((typeof error === 'string' ? error : error?.message) ?? '').replace(/\s+/g, ' ').trim();
    const raw = RAW.has(error?.name) || CODE.test(message);
    if (message && !raw) return message.slice(0, 600);
    if (message) globalThis.console?.warn?.('[IRIS]', fallback, error);
    const network = error?.name === 'NetworkError' || (error?.name === 'TypeError' && /fetch|network|load failed/i.test(message));
    return network ? OFFLINE : fallback;
}
