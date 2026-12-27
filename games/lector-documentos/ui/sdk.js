/**
 * Ayudas para las funciones de la ampliación del 28 de octubre del SDK 2
 * (askIris, openApp con datos) — copia de Aprende con Iris 0.1.0. Sin DOM: se prueban en Node.
 */

export const ASK_TEXT_MAX = 300;
export const ASK_DATA_MAX = 4096;

function quote(s) {
  // json.dumps(ensure_ascii=True): escapa " y \, los controles y todo lo que
  // no es ASCII imprimible (incluido DEL) como \uXXXX por unidad UTF-16.
  let out = '"';
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c === 0x22) out += '\\"';
    else if (c === 0x5c) out += '\\\\';
    else if (c === 0x0a) out += '\\n';
    else if (c === 0x0d) out += '\\r';
    else if (c === 0x09) out += '\\t';
    else if (c === 0x08) out += '\\b';
    else if (c === 0x0c) out += '\\f';
    else if (c < 0x20 || c > 0x7e) out += '\\u' + c.toString(16).padStart(4, '0');
    else out += s[i];
  }
  return out + '"';
}

// Lo que Python recibe: JSON.stringify da un entero (int) o un decimal (float, repr corto).
function pyNumber(n) {
  const js = JSON.stringify(n);
  if (/^-?\d+$/.test(js)) return js;
  const [mant, expS] = Math.abs(n).toExponential().split('e');
  const digits = mant.replace('.', '');
  const exp = Number(expS);
  const sign = n < 0 ? '-' : '';
  if (exp < -4 || exp >= 16) {
    const m = digits.length > 1 ? digits[0] + '.' + digits.slice(1) : digits;
    const e = String(Math.abs(exp)).padStart(2, '0');
    return `${sign}${m}e${exp < 0 ? '-' : '+'}${e}`;
  }
  if (exp < 0) return `${sign}0.${'0'.repeat(-exp - 1)}${digits}`;
  const int = digits.slice(0, exp + 1).padEnd(exp + 1, '0');
  const frac = digits.slice(exp + 1) || '0';
  return `${sign}${int}.${frac}`;
}

/** Serializa como json.dumps(value, ensure_ascii=True) con separadores por defecto. */
export function pyJson(value) {
  if (value === null) return 'null';
  if (value === true) return 'true';
  if (value === false) return 'false';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('JSON no finito');
    return pyNumber(value);
  }
  if (typeof value === 'string') return quote(value);
  if (Array.isArray(value)) return '[' + value.map(pyJson).join(', ') + ']';
  if (typeof value === 'object') {
    return '{' + Object.keys(value).map((k) => quote(k) + ': ' + pyJson(value[k])).join(', ') + '}';
  }
  throw new Error('valor no JSON');
}

/** Medición de Core: len(json.dumps(v, ensure_ascii=True, allow_nan=False).encode('utf-8')). */
export function sdkJsonBytes(value) {
  return pyJson(value).length; // ensure_ascii deja solo ASCII: 1 byte por carácter
}

/** Devuelve null si { text, data } cumple las reglas de askIris, o el motivo. */
export function askProblem({ text, data } = {}) {
  if (typeof text !== 'string') return 'text debe ser texto';
  if (text.length < 1 || text.length > ASK_TEXT_MAX) return 'text debe tener de 1 a 300 caracteres';
  if (text.startsWith('/')) return 'text no puede empezar por /';
  if (data !== undefined) {
    try {
      if (sdkJsonBytes(data) > ASK_DATA_MAX) return 'data supera 4096 bytes';
    } catch {
      return 'data no es JSON válido';
    }
  }
  return null;
}

export function isPlainObject(v) {
  return v != null && typeof v === 'object' && !Array.isArray(v)
    && (Object.getPrototypeOf(v) === Object.prototype || Object.getPrototypeOf(v) === null);
}

/** Recorta sin partir emojis y con .length <= max (más estricto que contar puntos de código). */
export function clip(text, max) {
  const s = String(text);
  if (s.length <= max) return s;
  let out = '';
  for (const ch of s) {
    if (out.length + ch.length > max - 1) break;
    out += ch;
  }
  return out + '…';
}
