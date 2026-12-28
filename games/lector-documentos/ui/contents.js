import { runsPlain } from './model.js';
export function documentContents(model) {
  if (!model) return [];
  if (model.tipo === 'hoja') return model.hojas.map((sh, i) => ({ index: i, label: sh.nombre || `Hoja ${i + 1}`, level: 1, hidden: Boolean(sh.oculta) }));
  if (model.tipo === 'diapos') return model.diapos.map((slide, i) => ({ index: i, label: `${i + 1}. ${slide.titulo || 'Sin título'}`, level: 1, hidden: Boolean(slide.oculta) }));
  return (model.blocks || []).flatMap((block, i) => block.t === 'p' && block.lvl > 0
    ? [{ index: i, label: runsPlain(block.runs || []).trim().slice(0, 180) || '(sin título)', level: Math.min(6, block.lvl) }] : []);
}
