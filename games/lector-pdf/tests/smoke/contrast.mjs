// Contraste de texto con los perfiles de tema de IRIS real (lección de Iris Chess 0.3.2).
// IRIS solo garantiza --iris-os-accent y --iris-os-accent-2; el panel de cristal es blanco casi
// transparente y el cristal claro no pone .light ni data-theme. Se mide cada texto visible contra
// su fondo efectivo (fondos translúcidos compuestos hasta el body) y con la opacidad acumulada.
export const PROFILES = {
  glass: 'body{--os-panel:rgba(255,255,255,.06)!important;--os-text:#f3eafc!important;--os-line:rgba(255,255,255,.14)!important;--os-muted:#bfaecf!important;--iris-os-accent:#ff4fd8!important;--iris-os-accent-2:#7c5cff!important;background:#1a1024!important;color:#f3eafc!important}',
  'glass-light': 'body{--os-panel:rgba(255,255,255,.72)!important;--os-text:#2a1a36!important;--os-line:rgba(42,26,54,.18)!important;--os-muted:#6a5a78!important;--iris-os-accent:#d81bb0!important;--iris-os-accent-2:#7c5cff!important;background:#f3eaf7!important;color:#2a1a36!important}',
  novars: 'body{--os-panel:initial!important;--os-text:initial!important;--os-line:initial!important;--os-muted:initial!important;--iris-os-accent:initial!important;--iris-os-accent-2:initial!important;background:#14101c!important;color:#eeeeee!important}',
  'novars-light': 'body{--os-panel:initial!important;--os-text:initial!important;--os-line:initial!important;--os-muted:initial!important;--iris-os-accent:initial!important;--iris-os-accent-2:initial!important;background:#ffffff!important;color:#111111!important}',
};

// Devuelve [{ cls, text, ratio }] de los textos visibles bajo los selectores dados.
export function measureContrast(page, selectors) {
  return page.evaluate((selectors) => {
    const parse = (c) => {
      let m = c.match(/^rgba?\(([^)]+)\)$/);
      if (m) { const p = m[1].split(/[,\s/]+/).filter(Boolean).map(Number); return [p[0] / 255, p[1] / 255, p[2] / 255, p[3] ?? 1]; }
      m = c.match(/^color\(srgb ([^)]+)\)$/);
      if (m) { const p = m[1].split(/[\s/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p[3] ?? 1]; }
      return null;
    };
    const over = (f, b) => [0, 1, 2].map((i) => f[i] * f[3] + b[i] * (1 - f[3])).concat(1);
    const lum = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
    const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
    const bgOf = (el) => {
      const chain = []; for (let n = el; n && n.nodeType === 1; n = n.parentElement) chain.push(n);
      let bg = [1, 1, 1, 1];
      for (const n of chain.reverse()) {
        const cs = getComputedStyle(n); const c = parse(cs.backgroundColor);
        if (c && c[3] > 0) bg = over([...c.slice(0, 3), c[3] * Number(cs.opacity)], bg);
      }
      return bg;
    };
    const out = [];
    for (const el of selectors.flatMap((s) => [...document.querySelectorAll(s)])) {
      if (!(el instanceof HTMLElement)) continue;
      if (el.closest('[aria-hidden="true"]') || (el.tagName === 'INPUT' && el.type === 'file')) continue; // no se ve ni se lee
      if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && el.tagName !== 'INPUT') continue;
      const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue;
      if (el.closest('button:disabled, [aria-disabled="true"]')) continue; // WCAG excluye controles desactivados
      const cs = getComputedStyle(el); if (cs.visibility === 'hidden') continue;
      let op = 1; for (let n = el; n; n = n.parentElement) op *= Number(getComputedStyle(n).opacity);
      const fg0 = parse(cs.color); if (!fg0) continue;
      const bg = bgOf(el); const fg = over([...fg0.slice(0, 3), fg0[3] * op], bg);
      const text = (el.value || el.textContent || el.placeholder || '').trim().slice(0, 40);
      out.push({ cls: String(el.className || el.tagName).split(' ')[0], text, ratio: Math.round(ratio(fg, bg) * 100) / 100 });
    }
    return out;
  }, selectors);
}

// Aplica un perfil, mide, y lo quita. Devuelve { min, bad } con bad = textos por debajo de 4.5.
export async function auditProfile(page, profile, selectors, settleMs = 150) {
  const tag = await page.addStyleTag({ content: PROFILES[profile] });
  await page.waitForTimeout(settleMs);
  await page.evaluate(async () => { await window.__onTheme?.(); window.__syncPh?.(); }); // la app relee los tokens (como al cambiar el tema en IRIS)
  await page.waitForTimeout(settleMs);
  const rows = await measureContrast(page, selectors);
  await tag.evaluate((n) => n.remove());
  await page.evaluate(async () => { await window.__onTheme?.(); });
  const bad = rows.filter((r) => r.ratio < 4.5);
  return { n: rows.length, min: Math.min(...rows.map((r) => r.ratio)), bad };
}
