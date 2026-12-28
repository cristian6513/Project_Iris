import { createDataTools } from './data-tools.js';
/**
 * Lector PDF — ventana principal (IRIS SDK 2).
 * Lee con PDF.js, anota y organiza en memoria, guarda copias con pdf-lib.
 * Los PDF no salen del equipo: el backend solo guarda recientes, ajustes,
 * la firma y el texto que la persona decide pasar a Iris.
 */
import {
  APRENDE_ID, QUIZ_SIZES, askOutcome, askErrorOutcome, baseName, briefText, buildAsk, clip,
  copyName, findMatches, firmaFromStrokes, fold, formatBytes, makeParts, mergeRects, newPedido, normRect,
  notesBlock, pageKey, pageText, paginas, parseRange, planFrom, quizScore, removeFromPlan, rotatePlan, movePlan,
  simplify, splitPlan, stepZoom, themeFromTokens, timeAgo, topicFromName, isPlainObject,
} from './model.js';
import { canOverwrite, download, releaseDownloads, fingerprint, idbDel, idbSet, exportDrafts, restoreDrafts, writeDraft, overwrite, pickPdf, reopenHandle, saveCopy, canPickNative } from './files.js';
import { icon } from './icons.js';
import { createReadingFocus } from './reading-focus.js';

const CSS_UNITS = 96 / 72;
const KEEP_RENDERED = 8;
const POLL_MS = 2500;
const WAIT_MAX_MS = 10 * 60 * 1000;
const MAX_CANVAS_PX = 8e6;
const COLORS = ['#ffd23f', '#7ee081', '#5cc8ff', '#ff7eb6', '#ff6b4a'];
const INK_COLORS = ['#1f3a93', '#d7263d', '#111111', '#0b8a5f'];
const DOC_RE = /^[A-Za-z0-9_-]{1,64}$/;
const TOOLS = [
  ['sel', 'cursor', 'Seleccionar'], ['hl', 'hl', 'Resaltar'], ['ul', 'ul', 'Subrayar'], ['note', 'note', 'Nota'],
  ['ink', 'pen', 'Dibujar'], ['txt', 'text', 'Texto'], ['sig', 'sign', 'Firma'], ['erase', 'eraser', 'Borrar anotación'],
];
const TIPO_LABEL = { resumen: 'Resumen', explicacion: 'Explicación', quiz: 'Quiz' };

let pdfjsP = null;
function loadPdfjs() {
  pdfjsP ||= import('./pdf.min.js').then(async (m) => {
    const { pdfWorkerUrl } = await import('./pdf.worker.min.js');
    m.GlobalWorkerOptions.workerSrc = await pdfWorkerUrl();
    return m;
  }).catch((e) => { pdfjsP = null; throw e; });
  return pdfjsP;
}
let saveP = null;
const loadSave = () => (saveP ||= import('./save.js').catch((e) => { saveP = null; throw e; }));

function h(tag, props = {}, kids = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k === 'dataset') Object.assign(n.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else if (k === 'hidden' || k === 'disabled' || k === 'checked') n[k] = Boolean(v);
    else if (k === 'value') n.value = v;
    else n.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of [].concat(kids)) if (c != null && c !== false) n.append(c);
  return n;
}
const SVGNS = 'http://www.w3.org/2000/svg';
function s(tag, attrs = {}) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, String(v));
  return n;
}
function ibtn(name, label, onclick, extra = {}) {
  return h('button', { type: 'button', title: label, 'aria-label': label, onclick, ...extra, class: `lp-btn lp-ibtn ${extra.class || ''}`.trim() }, [icon(name)]);
}
function btn(label, onclick, extra = {}) {
  const kids = extra.icon ? [icon(extra.icon), h('span', { text: label })] : [label];
  const props = { type: 'button', onclick, ...extra, class: `lp-btn ${extra.class || ''}`.trim() };
  delete props.icon;
  return h('button', props, kids);
}

/** Valida lo que llega por navigate()/openApp: solo {doc} y {panel}. */
export function parseNavigate(p) {
  if (p == null) return {};
  if (!isPlainObject(p)) return null;
  const out = {};
  for (const [k, v] of Object.entries(p)) {
    if (k === 'doc' && typeof v === 'string' && DOC_RE.test(v)) out.doc = v;
    else if (k === 'panel' && ['iris', 'buscar', 'notas'].includes(v)) out.panel = v;
    else return null;
  }
  return out;
}

export function createApp(context = {}) {
  let root = null;
  let disposed = false;
  let visible = true;
  let state = null;          // estado público del backend
  let doc = null;            // documento abierto
  let sources = [];          // [{bytes, pdf, name, dims: []}]
  let plan = [];
  let annots = {};
  let form = {};
  let past = [];
  let future = [];
  let dirty = false;
  let mode = 'leer';
  let tool = 'sel';
  let color = COLORS[0];
  let inkColor = INK_COLORS[0];
  let txtSize = 14;
  let zoom = 1;
  let fit = 'ancho';
  let invert = false;
  let showThumbs = true;
  let panel = null;          // null | iris | buscar | notas
  let cur = 0;               // página actual (índice del plan)
  let views = [];            // por índice del plan
  let rendered = new Set();
  let io = null;
  let thumbIo = null;
  let ro = null;
  let gen = 0;
  let openGen = 0;
  let nextPageId = 0;
  let renders = 0;
  let selected = new Set();  // organizar: ids
  let lastSel = null;        // {text, page}
  let search = { q: '', hits: [], idx: -1 };
  let texts = new Map();     // "src:page" → texto
  let upload = { sig: '', state: 'none', parts: 0, total: 0, recortado: false, chars: 0 };
  let waits = new Map();     // pedido → {since, tipo}
  let answers = new Map();   // pedido → pedido completo
  let quizAns = new Map();   // pedido → [respuesta]
  let pollTimer = null;
  let progressTimer = null;
  let scrollRaf = 0;
  let pendingNav = null;
  let lastNotes = '';
  const ui = {};

  const canCall = () => typeof context.call === 'function';
  const canAsk = () => typeof context.askIris === 'function';
  const locked = () => Boolean(doc?.locked);

  async function call(action, args) {
    if (!canCall()) throw new Error('Esta app necesita una versión más nueva de IRIS.');
    const res = await context.call(action, args);
    if (res && res.ok === false) throw Object.assign(new Error(res.message || res.error || 'Error'), { code: res.error });
    return res;
  }

  // ---------------------------------------------------------------- mensajes
  let bannerTimer = null;
  function banner(text, kind = 'ok', ms = 0) {
    if (!ui.banner) return;
    clearTimeout(bannerTimer);
    bannerTimer = null;
    ui.banner.hidden = !text;
    ui.banner.dataset.kind = kind;
    ui.bannerText.textContent = text || '';
    if (text && ms) bannerTimer = setTimeout(() => { bannerTimer = null; if (ui.banner) ui.banner.hidden = true; }, ms);
  }
  function irisStatus(text, kind = 'info') {
    if (!ui.irisStatus) return;
    ui.irisStatus.textContent = text || '';
    ui.irisStatus.dataset.kind = kind;
  }

  async function confirmDlg(opts) {
    try {
      return typeof context.confirm === 'function'
        ? Boolean(await context.confirm(opts))
        : Boolean(globalThis.confirm?.(`${opts.title}\n\n${opts.message}`));
    } catch { return false; }
  }

  // ------------------------------------------------------------ construcción
  function build() {
    ui.file = h('input', { type: 'file', accept: 'application/pdf,.pdf', class: 'lp-file', tabindex: '-1', 'aria-hidden': 'true' });
    ui.bannerText = h('span', { class: 'lp-banner-text' });
    ui.banner = h('div', { class: 'lp-banner', role: 'status', 'aria-live': 'polite', hidden: true }, [
      ui.bannerText, ibtn('close', 'Cerrar aviso', () => banner(''), { class: 'lp-banner-x' }),
    ]);
    ui.tabs = h('div', { class: 'lp-tabs', role: 'tablist', 'aria-label': 'Modo' }, [
      ['leer', 'read', 'Leer'], ['editar', 'edit', 'Editar'], ['organizar', 'pages', 'Organizar'],
    ].map(([m, ic, label]) => h('button', {
      type: 'button', role: 'tab', class: 'lp-tab', dataset: { mode: m }, onclick: () => setMode(m),
    }, [icon(ic), h('span', { text: label })])));
    ui.pageInput = h('input', { type: 'text', inputmode: 'numeric', class: 'lp-pagein', 'aria-label': 'Página', value: '1', onchange: () => goTo(Number(ui.pageInput.value) - 1), onkeydown: (e) => { if (e.key === 'Enter') goTo(Number(ui.pageInput.value) - 1); } });
    ui.pageTotal = h('span', { class: 'lp-muted', text: '/ 0' });
    ui.zoomLabel = h('span', { class: 'lp-zoom', text: '100 %' });
    ui.fitSel = h('select', { class: 'lp-select', 'aria-label': 'Ajuste', onchange: () => setFit(ui.fitSel.value) }, [
      h('option', { value: 'ancho', text: 'Ancho' }), h('option', { value: 'pagina', text: 'Página' }), h('option', { value: 'libre', text: 'Libre' }),
    ]);
    ui.invertBtn = ibtn('moon', 'Invertir colores de las páginas', () => setInvert(!invert), { 'aria-pressed': 'false' });
    ui.thumbBtn = ibtn('thumbs', 'Miniaturas', () => setThumbs(!showThumbs), { 'aria-pressed': 'true' });
    ui.indexBtn = btn('Índice', () => togglePanel('indice'), { 'aria-pressed': 'false' });
    ui.searchBtn = ibtn('search', 'Buscar (Ctrl+F)', () => togglePanel('buscar'), { 'aria-pressed': 'false' });
    ui.notesBtn = ibtn('note', 'Anotaciones', () => togglePanel('notas'), { 'aria-pressed': 'false' });
    ui.irisBtn = btn('Iris', () => togglePanel('iris'), { icon: 'iris', class: 'lp-iris-btn', 'aria-pressed': 'false' });
    ui.saveBtn = btn('Guardar una copia', () => onSaveCopy(), { icon: 'save', class: 'lp-primary' });
    ui.overBtn = btn('Guardar en el original', () => onOverwrite(), { icon: 'save', hidden: true });
    ui.docName = h('span', { class: 'lp-docname' });
    ui.nav = h('div', { class: 'lp-nav' }, [
      ibtn('prev', 'Página anterior', () => goTo(cur - 1)), ui.pageInput, ui.pageTotal, ibtn('next', 'Página siguiente', () => goTo(cur + 1)),
      h('span', { class: 'lp-sep' }), ibtn('minus', 'Alejar', () => setZoom(stepZoom(zoom, -1))), ui.zoomLabel,
      ibtn('plus', 'Acercar', () => setZoom(stepZoom(zoom, 1))), ui.fitSel,
    ]);
    ui.top = h('header', { class: 'lp-top' }, [
      h('div', { class: 'lp-brand' }, [icon('logo', 'lp-logo'), h('h1', { text: 'Lector PDF' })]),
      btn('Abrir', () => onOpen(), { icon: 'open' }), ui.saveBtn, ui.overBtn, ui.tabs, ui.nav,
      h('div', { class: 'lp-top-end' }, [ui.docName, ui.thumbBtn, ui.indexBtn, ui.searchBtn, ui.notesBtn, ui.invertBtn, ui.irisBtn]),
    ]);
    buildToolRow();
    buildOrgRow();
    ui.thumbs = h('nav', { class: 'lp-thumbs', 'aria-label': 'Miniaturas' });
    ui.pages = h('div', { class: 'lp-pages', tabindex: '0', 'aria-label': 'Páginas del PDF', onscroll: onScroll });
    ui.grid = h('div', { class: 'lp-grid', hidden: true, 'aria-label': 'Páginas para organizar' });
    ui.side = h('aside', { class: 'lp-side', hidden: true });
    ui.empty = h('div', { class: 'lp-empty' });
    ui.overlay = h('div', { class: 'lp-overlay', hidden: true });
    ui.selbar = h('div', { class: 'lp-selbar', hidden: true, role: 'toolbar', 'aria-label': 'Texto seleccionado' }, [
      btn('Resaltar', () => fromSelection('hl'), { icon: 'hl' }), btn('Subrayar', () => fromSelection('ul'), { icon: 'ul' }),
      btn('Explícame esto', () => askExplain(), { icon: 'iris' }),
    ]);
    ui.body = h('div', { class: 'lp-body' }, [ui.thumbs, h('div', { class: 'lp-center' }, [ui.pages, ui.grid, ui.selbar]), ui.side]);
    ui.root = h('div', {
      class: 'lp-root', dataset: { theme: 'dark', mode, hasdoc: 'false', invert: 'false', thumbs: 'true' },
      ondragover: onDragOver, ondragleave: onDragLeave, ondrop: onDrop, onkeydown: onKey,
    }, [ui.top, ui.toolRow, ui.orgRow, ui.banner, ui.empty, ui.body, ui.overlay, ui.file]);
    ui.readingFocus = createReadingFocus(ui.root, { prefix: 'lp', target: ui.pages, onEnter: () => { setMode('leer'); hideSelbar(); } });
    ui.dataTools = createDataTools({ context, app: 'lector-pdf', exportBrowser: exportDrafts, restoreBrowser: restoreDrafts,
      beforeBackup: async () => { clearTimeout(progressTimer); progressTimer = null; await saveProgress(); await saveDraftNow(); },
      beforeRestore: async () => { openGen++; clearTimeout(draftTimer); draftTimer = null; clearTimeout(progressTimer); progressTimer = null; closeDoc(); waits.clear(); answers.clear(); clearTimeout(pollTimer); pollTimer = null; },
      afterRestore: async () => { await loadState(); syncChrome(); renderEmpty(); }, });
    ui.top.append(ui.dataTools.element);
    return ui.root;
  }

  function buildToolRow() {
    ui.toolBtns = TOOLS.map(([t, ic, label]) => h('button', {
      type: 'button', class: 'lp-btn lp-tool', dataset: { tool: t }, title: label, 'aria-label': label, 'aria-pressed': 'false', onclick: () => setTool(t),
    }, [icon(ic), h('span', { class: 'lp-tool-l', text: label })]));
    ui.swatches = h('div', { class: 'lp-swatches', role: 'radiogroup', 'aria-label': 'Color' });
    ui.sizeSel = h('select', { class: 'lp-select', 'aria-label': 'Tamaño del texto', onchange: () => { txtSize = Number(ui.sizeSel.value) || 14; } },
      [10, 12, 14, 18, 24, 32].map((n) => h('option', { value: String(n), text: `${n} pt` })));
    ui.sizeSel.value = '14';
    ui.undoBtn = ibtn('undo', 'Deshacer (Ctrl+Z)', () => undo());
    ui.redoBtn = ibtn('redo', 'Rehacer (Ctrl+Y)', () => redo());
    ui.firmaBtn = btn('Mi firma…', () => openFirma(), {});
    ui.toolRow = h('div', { class: 'lp-toolrow', role: 'toolbar', 'aria-label': 'Herramientas de edición', hidden: true }, [
      ...ui.toolBtns, h('span', { class: 'lp-sep' }), ui.swatches, ui.sizeSel, ui.firmaBtn, h('span', { class: 'lp-sep' }), ui.undoBtn, ui.redoBtn,
    ]);
  }

  function buildOrgRow() {
    ui.splitIn = h('input', { type: 'text', inputmode: 'numeric', class: 'lp-input lp-num', 'aria-label': 'Dividir después de la página', placeholder: 'n.º', oninput: syncOrg });
    ui.rangeIn = h('input', { type: 'text', class: 'lp-input lp-range', 'aria-label': 'Seleccionar páginas (ej. 1-3, 5)', placeholder: 'ej. 1-3, 5', onchange: () => selectRange() });
    ui.split1 = btn('Guardar parte 1', () => onSplit(0), { disabled: true });
    ui.split2 = btn('Guardar parte 2', () => onSplit(1), { disabled: true });
    ui.orgCount = h('span', { class: 'lp-muted', text: '' });
    ui.orgRow = h('div', { class: 'lp-orgrow', role: 'toolbar', 'aria-label': 'Organizar páginas', hidden: true }, [
      btn('Todas', () => { selected = new Set(selected.size === plan.length ? [] : plan.map((p) => p.id)); renderGridSel(); }),
      ui.rangeIn, ui.orgCount,
      ibtn('rotl', 'Girar a la izquierda', () => orgRotate(-90)), ibtn('rotr', 'Girar a la derecha', () => orgRotate(90)),
      ibtn('left', 'Mover antes', () => orgMove(-1)), ibtn('right', 'Mover después', () => orgMove(1)),
      ibtn('trash', 'Eliminar páginas', () => orgDelete()),
      h('span', { class: 'lp-sep' }),
      btn('Unir otro PDF…', () => onMerge(), { icon: 'merge' }),
      btn('Guardar selección…', () => onExtract(), { icon: 'extract' }),
      h('span', { class: 'lp-sep' }), h('label', { class: 'lp-muted', text: 'Dividir tras la pág.' }), ui.splitIn, ui.split1, ui.split2,
      h('span', { class: 'lp-sep' }), ibtn('undo', 'Deshacer', () => undo()), ibtn('redo', 'Rehacer', () => redo()),
    ]);
  }

  function renderSwatches() {
    const list = tool === 'ink' ? INK_COLORS : COLORS;
    const curColor = tool === 'ink' ? inkColor : color;
    ui.swatches.replaceChildren(...list.map((c) => h('button', {
      type: 'button', role: 'radio', class: 'lp-swatch', style: `--sw:${c}`, title: c, 'aria-label': `Color ${c}`,
      'aria-checked': String(c === curColor), onclick: () => {
        if (tool === 'ink') inkColor = c; else { color = c; void saveAjustes({ color: c }); }
        renderSwatches();
      },
    })));
    ui.sizeSel.hidden = tool !== 'txt';
    ui.firmaBtn.hidden = tool !== 'sig';
  }

  // ------------------------------------------------------------------- tema
  function applyTheme() {
    if (!ui.root) return;
    const cs = getComputedStyle(ui.root);
    const panelTok = cs.getPropertyValue('--os-panel').trim();
    const textTok = cs.getPropertyValue('--os-text').trim() || cs.color;
    ui.root.dataset.theme = themeFromTokens(panelTok, textTok).dark ? 'dark' : 'light';
  }

  // ------------------------------------------------------------ estado app
  async function loadState() {
    if (!canCall()) { renderEmpty(); return; }
    try {
      const s = await call('get_state', {});
      if (disposed) return;
      setState(s);
    } catch (e) {
      if (!disposed && !doc) banner(`No se pudo leer el estado: ${e.message}`, 'error');
    }
  }

  function setState(s) {
    if (!s || !Array.isArray(s.recientes)) return;
    const first = !state;
    state = s;
    if (first && s.ajustes) {
      invert = Boolean(s.ajustes.invertir);
      fit = ['ancho', 'pagina', 'libre'].includes(s.ajustes.ajuste) ? s.ajustes.ajuste : 'ancho';
      if (/^#[0-9a-f]{6}$/i.test(s.ajustes.color || '') && COLORS.includes(s.ajustes.color)) color = s.ajustes.color;
      showThumbs = s.ajustes.miniaturas !== false;
      syncChrome();
    }
    if (!doc) renderEmpty();
    renderIris();
  }

  async function saveAjustes(cambios) {
    if (!canCall()) return;
    try { await call('ajustes', { cambios }); } catch { /* no es grave */ }
  }

  function syncChrome() {
    if (!ui.root) return;
    ui.root.dataset.mode = mode;
    ui.root.dataset.hasdoc = String(Boolean(doc));
    ui.root.dataset.invert = String(invert);
    ui.root.dataset.thumbs = String(showThumbs);
    ui.root.dataset.panel = panel || '';
    ui.root.dataset.tool = tool;
    ui.invertBtn.setAttribute('aria-pressed', String(invert));
    ui.thumbBtn.setAttribute('aria-pressed', String(showThumbs));
    ui.indexBtn.disabled = !doc;
    ui.indexBtn.setAttribute('aria-pressed', String(panel === 'indice'));
    ui.searchBtn.setAttribute('aria-pressed', String(panel === 'buscar'));
    ui.notesBtn.setAttribute('aria-pressed', String(panel === 'notas'));
    ui.irisBtn.setAttribute('aria-pressed', String(panel === 'iris'));
    for (const b of ui.tabs.children) {
      b.setAttribute('aria-selected', String(b.dataset.mode === mode));
      b.disabled = !doc || (locked() && b.dataset.mode !== 'leer');
    }
    for (const b of ui.toolBtns) b.setAttribute('aria-pressed', String(b.dataset.tool === tool));
    ui.fitSel.value = fit;
    ui.zoomLabel.textContent = `${Math.round(zoom * 100)} %`;
    ui.toolRow.hidden = !doc || mode !== 'editar';
    ui.orgRow.hidden = !doc || mode !== 'organizar';
    ui.empty.hidden = Boolean(doc);
    ui.body.hidden = !doc;
    ui.pages.hidden = mode === 'organizar';
    ui.grid.hidden = mode !== 'organizar';
    ui.thumbs.hidden = !showThumbs || mode === 'organizar';
    ui.side.hidden = !panel || !doc;
    ui.saveBtn.disabled = !doc || locked();
    ui.overBtn.hidden = !doc || locked() || !canOverwrite(doc.handle);
    ui.docName.textContent = doc ? doc.nombre : '';
    ui.docName.title = doc ? doc.nombre : '';
    ui.pageTotal.textContent = `/ ${plan.length}`;
    ui.pageInput.value = String(plan.length ? cur + 1 : 0);
    ui.undoBtn.disabled = !past.length;
    ui.redoBtn.disabled = !future.length;
    for (const b of ui.nav.querySelectorAll('button,input,select')) b.disabled = !doc;
    renderSwatches();
  }

  // ------------------------------------------------------- pantalla vacía
  function renderEmpty() {
    if (!ui.empty || doc) return;
    const rec = state?.recientes || [];
    const kids = [
      h('div', { class: 'lp-drop' }, [
        icon('file', 'lp-drop-ic'),
        h('h2', { text: 'Abre un PDF para leerlo, anotarlo u organizarlo' }),
        h('p', { class: 'lp-muted', text: 'Pulsa «Abrir PDF» o arrastra el archivo aquí. El PDF no sale de tu equipo.' }),
        h('div', { class: 'lp-row lp-center-row' }, [
          btn('Abrir PDF', () => onOpen(), { icon: 'open', class: 'lp-primary lp-big' }),
          btn('Probar con un PDF de ejemplo', () => onSample(), { icon: 'sample', class: 'lp-big' }),
        ]),
        h('p', { class: 'lp-note', text: 'Para no estropear tus archivos, Lector PDF guarda los cambios en una copia nueva («Guardar una copia»). Sobrescribir el original solo es posible si el sistema da permiso de escritura, y siempre se pregunta antes.' }),
      ]),
    ];
    if (rec.length) {
      kids.push(h('section', { class: 'lp-recents', 'aria-label': 'Recientes' }, [
        h('div', { class: 'lp-row lp-between' }, [h('h3', { text: 'Recientes' }), btn('Vaciar lista', () => forgetDoc(''), { class: 'lp-link' })]),
        h('ul', { class: 'lp-reclist' }, rec.map((r) => h('li', { class: 'lp-rec', dataset: { doc: r.doc, target: String(pendingNav?.doc === r.doc) } }, [
          h('button', { type: 'button', class: 'lp-rec-main', onclick: () => onRecent(r) }, [
            icon('file'),
            h('span', { class: 'lp-rec-text' }, [
              h('span', { class: 'lp-rec-name', text: r.nombre }),
              h('span', { class: 'lp-muted', text: [r.paginas ? `pág. ${r.pagina} de ${r.paginas}` : '', formatBytes(r.tamano), timeAgo(r.abierto_ms)].filter(Boolean).join(' · ') }),
            ]),
          ]),
          ibtn('close', `Quitar «${r.nombre}» de recientes`, () => forgetDoc(r.doc), { class: 'lp-rec-x' }),
        ]))),
        h('p', { class: 'lp-muted lp-small', text: canPickNative()
          ? 'Al elegir un reciente se vuelve a abrir el archivo (si el sistema lo permite) o se te pide elegirlo otra vez.'
          : 'Por seguridad, al elegir un reciente tendrás que volver a elegir el archivo; se abrirá en la página donde lo dejaste.' }),
      ]));
    }
    ui.empty.replaceChildren(...kids.filter((k) => k != null && k !== false));
  }

  async function forgetDoc(id) {
    if (id === '' && !(await confirmDlg({ title: 'Vaciar recientes', message: 'Se olvidarán todos los PDF recientes y el texto que pasaste a Iris. Tus archivos no se tocan.', confirmLabel: 'Vaciar' }))) return;
    try {
      const s = await call('olvidar_documento', { doc: id });
      await idbDel('handles', id || null);
      await idbDel('drafts', id || null);
      setState(s);
    } catch (e) { banner(e.message, 'error'); }
  }

  async function onRecent(r) {
    if (!(await leaveOk())) return;
    let got = canPickNative() ? await reopenHandle(r.doc) : null;
    if (!got) {
      banner(`Elige otra vez «${r.nombre}».`, 'info');
      got = await pickPdf(ui.file);
    }
    if (got) await openFile(got.file, got.handle);
  }

  // --------------------------------------------------------------- abrir
  async function leaveOk() {
    if (!doc || !dirty) return true;
    return confirmDlg({ title: 'Cambios sin guardar', message: `«${doc.nombre}» tiene cambios sin guardar. Las anotaciones quedan como borrador en este equipo, pero los cambios de páginas se pierden.`, confirmLabel: 'Abrir otro' });
  }

  async function onOpen() {
    if (!(await leaveOk())) return;
    const got = await pickPdf(ui.file);
    if (got) await openFile(got.file, got.handle);
  }

  async function onSample() {
    if (!(await leaveOk())) return;
    banner('Creando el PDF de ejemplo…', 'info');
    try {
      const { sample } = await import('./sample.js');
      const bytes = await sample();
      await openBytes(bytes, { name: 'ejemplo-lector-pdf.pdf', handle: null });
    } catch (e) { banner(`No se pudo crear el ejemplo: ${e.message}`, 'error'); }
  }

  async function openFile(file, handle) {
    if (!file) return false;
    if (file.size > 300 * 1024 * 1024) { banner('Ese PDF pasa de 300 MB: es demasiado grande para abrirlo aquí.', 'error'); return false; }
    let bytes;
    try { bytes = new Uint8Array(await file.arrayBuffer()); } catch { banner('No se pudo leer el archivo.', 'error'); return false; }
    return openBytes(bytes, { name: file.name, handle });
  }

  function looksPdfHead(bytes) {
    const head = new TextDecoder('latin1').decode(bytes.subarray(0, 1024));
    return head.includes('%PDF-');
  }

  async function openBytes(bytes, { name, handle = null }) {
    const my = ++openGen;
    if (!looksPdfHead(bytes)) { banner(`«${baseName(name)}» no es un PDF.`, 'error'); return false; }
    banner(`Abriendo «${baseName(name)}»…`, 'info');
    let pdfjs, saveMod;
    try { [pdfjs, saveMod] = await Promise.all([loadPdfjs(), loadSave()]); } catch (e) {
      banner(`No se pudo cargar el lector de PDF: ${e.message}`, 'error'); return false;
    }
    const enc = saveMod.looksEncrypted(bytes);
    const task = pdfjs.getDocument({ data: bytes.slice(), isEvalSupported: false, enableXfa: false, useSystemFonts: true, verbosity: 0 });
    let usedPassword = false;
    task.onPassword = (update, reason) => {
      usedPassword = true;
      askPassword(reason === pdfjs.PasswordResponses.INCORRECT_PASSWORD, baseName(name), update, () => { void task.destroy(); });
    };
    let pdf;
    try {
      pdf = await task.promise;
      if (!pdf.numPages) throw Object.assign(new Error('sin páginas'), { name: 'InvalidPDFException' });
    } catch (e) {
      closeOverlay();
      if (my !== openGen || disposed) return false;
      const n = e?.name || '';
      if (n === 'PasswordException') banner('Este PDF necesita contraseña para abrirse.', 'error');
      else if (n === 'InvalidPDFException' || n === 'FormatError' || n === 'UnknownErrorException') banner(`«${baseName(name)}» está dañado o incompleto y no se puede abrir.`, 'error');
      else if (/destroy|abort|cancel/i.test(`${n} ${e?.message}`)) banner('Apertura cancelada.', 'info', 4000);
      else banner(`No se pudo abrir «${baseName(name)}»: ${clip(e?.message || String(e), 120)}`, 'error');
      try { await pdf?.destroy(); } catch { /* nada */ }
      return false;
    }
    closeOverlay();
    if (my !== openGen || disposed) { void pdf.destroy(); return false; }
    let info = {};
    try { info = (await pdf.getMetadata())?.info || {}; } catch { /* sin metadatos */ }
    const id = await fingerprint(bytes);
    if (my !== openGen || disposed) { void pdf.destroy(); return false; }
    closeDoc();
    doc = {
      id, nombre: baseName(name), titulo: clip(String(info.Title || '').trim(), 120), paginas: pdf.numPages,
      tamano: bytes.length, handle, locked: enc || usedPassword,
      firmado: Boolean(info.IsSignaturesPresent), xfa: Boolean(info.IsXFAPresent), conForm: Boolean(info.IsAcroFormPresent),
    };
    sources = [{ bytes, pdf, name: doc.nombre, dims: [] }];
    plan = planFrom(pdf.numPages, 0, 0);
    nextPageId = pdf.numPages;
    annots = {}; form = {}; past = []; future = []; dirty = false;
    cur = 0; selected = new Set(); lastSel = null; texts = new Map();
    upload = { sig: '', state: 'none', parts: 0, total: 0, recortado: false, chars: 0 };
    search = { q: '', hits: [], idx: -1 };
    if (mode !== 'leer' && doc.locked) mode = 'leer';
    await loadDims(0, 1);
    if (my !== openGen || disposed) return false;
    let startPage = 1;
    let startZoom = null;
    if (canCall()) {
      try {
        const s = await call('abrir_documento', { doc: id, nombre: doc.nombre, titulo: doc.titulo, paginas: doc.paginas, tamano: doc.tamano });
        if (s?.documento) { startPage = s.documento.pagina || 1; startZoom = s.documento.zoom; }
        setState(s);
      } catch { /* sin backend: seguimos */ }
    }
    if (handle) void idbSet('handles', id, handle);
    if (fit === 'libre' && startZoom) zoom = startZoom;
    await restoreDraft();
    if (my !== openGen || disposed) return false;
    layout(true);
    goTo(Math.min(plan.length, startPage) - 1, false);
    const warn = [];
    if (doc.locked) warn.push('PDF protegido: puedes leerlo y pedir ayuda a Iris, pero Lector PDF no lo modifica ni guarda copias.');
    if (doc.firmado) warn.push('Tiene firmas digitales: una copia con cambios ya no conservará la firma válida.');
    if (doc.xfa) warn.push('Es un formulario XFA: puede que no se vea completo; ábrelo en Acrobat para rellenarlo.');
    banner(warn.join(' ') || (startPage > 1 ? `Seguimos en la página ${startPage}.` : ''), warn.length ? 'warn' : 'ok', warn.length ? 0 : 4000);
    syncChrome();
    sendBrief();
    void loadDims(1, plan.length);
    if (panel === 'iris') void ensureUpload();
    return true;
  }

  function closeDoc() {
    outlinePromise = null;
    ui.readingFocus?.set(false);
    gen += 1;
    for (const v of views) cancelView(v);
    views = [];
    rendered = new Set();
    io?.disconnect(); io = null;
    thumbIo?.disconnect(); thumbIo = null;
    for (const s of sources) { try { void s.pdf?.destroy(); } catch { /* nada */ } }
    sources = [];
    plan = [];
    doc = null;
    ui.pages?.replaceChildren();
    ui.thumbs?.replaceChildren();
    ui.grid?.replaceChildren();
    hideSelbar();
  }

  /** Lee tamaño y rotación de las páginas [from, to) del documento 0 (y de los unidos al usarlos). */
  async function loadDims(from, to, src = 0) {
    const S = sources[src];
    if (!S) return;
    const my = gen;
    let changed = false;
    for (let i = from; i < Math.min(to, S.pdf.numPages); i++) {
      if (S.dims[i]) continue;
      try {
        const p = await S.pdf.getPage(i + 1);
        if (my !== gen || disposed) return;
        const [x1, y1, x2, y2] = p.view;
        S.dims[i] = { w: Math.abs(x2 - x1), h: Math.abs(y2 - y1), rot: p.rotate || 0 };
        if (i > 0) changed = true;
      } catch { S.dims[i] = S.dims[0] || { w: 595, h: 842, rot: 0 }; }
      if (changed && i % 50 === 49) { changed = false; resizeViews(); }
    }
    if (changed) resizeViews();
  }

  function dimsOf(it) {
    const S = sources[it.src];
    return S?.dims[it.page] || S?.dims[0] || sources[0]?.dims[0] || { w: 595, h: 842, rot: 0 };
  }
  function totalRot(it) { return (((dimsOf(it).rot + (it.rot || 0)) % 360) + 360) % 360; }
  function cssSize(it, z = zoom) {
    const d = dimsOf(it);
    const swap = totalRot(it) % 180 !== 0;
    const w = (swap ? d.h : d.w) * z * CSS_UNITS;
    const hh = (swap ? d.w : d.h) * z * CSS_UNITS;
    return { w, h: hh };
  }

  // ------------------------------------------------------------ páginas
  function fitZoom() {
    if (fit === 'libre' || !ui.pages || !plan.length) return zoom;
    const it = plan[Math.min(cur, plan.length - 1)];
    const base = cssSize(it, 1);
    const cw = Math.max(200, ui.pages.clientWidth - 40);
    const ch = Math.max(200, ui.pages.clientHeight - 24);
    let z = cw / base.w;
    if (fit === 'pagina') z = Math.min(z, ch / base.h);
    return Math.max(0.25, Math.min(4, Math.round(z * 100) / 100));
  }

  function layout(reset) {
    if (!doc) return;
    gen += 1;
    for (const v of views) cancelView(v);
    io?.disconnect();
    thumbIo?.disconnect();
    rendered = new Set();
    zoom = fitZoom();
    io = new IntersectionObserver(onIntersect, { root: ui.pages, rootMargin: '900px 0px' });
    thumbIo = new IntersectionObserver(onThumbIntersect, { root: null, rootMargin: '300px 0px' });
    views = plan.map((it, i) => makeView(it, i));
    ui.pages.replaceChildren(...views.map((v) => v.el));
    for (const v of views) io.observe(v.el);
    renderThumbs();
    if (mode === 'organizar') renderGrid();
    if (reset) ui.pages.scrollTop = 0;
    syncChrome();
  }

  function makeView(it, i) {
    const { w, h: hh } = cssSize(it);
    const canvasWrap = h('div', { class: 'lp-paint' });
    const textDiv = h('div', { class: 'textLayer' });
    const formDiv = h('div', { class: 'lp-form' });
    const notesDiv = h('div', { class: 'lp-notes' });
    const label = h('span', { class: 'lp-pnum', text: String(i + 1), 'aria-hidden': 'true' });
    const el = h('div', { class: 'lp-page', dataset: { i: String(i), id: String(it.id) }, role: 'region', 'aria-label': `Página ${i + 1}`, style: `width:${w}px;height:${hh}px` },
      [canvasWrap, textDiv, formDiv, notesDiv, label]);
    const v = { it, i, el, canvasWrap, textDiv, formDiv, notesDiv, canvas: null, svg: null, g: null, task: null, textLayer: null, state: 'empty', vp: null, zoom: 0 };
    el.addEventListener('pointerdown', (e) => onPagePointerDown(v, e));
    return v;
  }

  function cancelView(v) {
    try { v.task?.cancel(); } catch { /* nada */ }
    v.task = null;
    try { v.textLayer?.cancel(); } catch { /* nada */ }
    v.textLayer = null;
    if (v.canvas) { v.canvas.width = 0; v.canvas.height = 0; }
    v.canvas = null;
    v.state = 'empty';
  }

  function unrender(v) {
    cancelView(v);
    v.canvasWrap.replaceChildren();
    v.textDiv.replaceChildren();
    v.formDiv.replaceChildren();
    v.notesDiv.replaceChildren();
    v.svg = null; v.g = null; v.vp = null; v.zoom = 0;
    rendered.delete(v);
  }

  function resizeViews() {
    if (!doc || !views.length) return;
    const anchor = views[cur];
    const frac = anchor ? (ui.pages.scrollTop - anchor.el.offsetTop) / Math.max(1, anchor.el.offsetHeight) : 0;
    for (const v of views) {
      const { w, h: hh } = cssSize(v.it);
      v.el.style.width = `${w}px`;
      v.el.style.height = `${hh}px`;
    }
    if (anchor) ui.pages.scrollTop = anchor.el.offsetTop + frac * anchor.el.offsetHeight;
    for (const v of [...rendered]) if (v.zoom !== zoom || v.rot !== totalRot(v.it)) void renderView(v);
    syncChrome();
  }

  function onIntersect(entries) {
    for (const e of entries) {
      const v = views[Number(e.target.dataset.i)];
      if (!v) continue;
      v.near = e.isIntersecting;
      if (e.isIntersecting) void renderView(v);
    }
    prune();
  }

  function prune() {
    if (rendered.size <= KEEP_RENDERED) return;
    const far = [...rendered].filter((v) => !v.near).sort((a, b) => Math.abs(b.i - cur) - Math.abs(a.i - cur));
    while (rendered.size > KEEP_RENDERED && far.length) unrender(far.shift());
  }

  // Si el zoom o el giro cambian mientras se dibuja, se vuelve a dibujar al acabar.
  async function renderView(v) {
    await renderViewOnce(v);
    if (!disposed && doc && v.state === 'done' && views.includes(v) && rendered.has(v)
      && (v.zoom !== zoom || v.rot !== totalRot(v.it))) void renderView(v);
  }

  async function renderViewOnce(v) {
    if (!doc || v.state === 'rendering' || (v.state === 'done' && v.zoom === zoom && v.rot === totalRot(v.it))) return;
    const S = sources[v.it.src];
    if (!S) return;
    const my = gen;
    v.state = 'rendering';
    rendered.add(v);
    let page;
    try { page = await S.pdf.getPage(v.it.page + 1); } catch (e) { console.warn('lector-pdf: getPage', v.it, e?.message); v.state = 'error'; return; }
    if (my !== gen || disposed || !views.includes(v)) { if (v.state === 'rendering') v.state = 'empty'; rendered.delete(v); return; }
    if (!S.dims[v.it.page]) {
      const [x1, y1, x2, y2] = page.view;
      S.dims[v.it.page] = { w: Math.abs(x2 - x1), h: Math.abs(y2 - y1), rot: page.rotate || 0 };
    }
    const pdfjs = await loadPdfjs();
    if (my !== gen || disposed || !views.includes(v)) { if (v.state === 'rendering') v.state = 'empty'; rendered.delete(v); return; }
    const z = zoom;
    const rot = totalRot(v.it);
    const vp = page.getViewport({ scale: z * CSS_UNITS, rotation: rot });
    v.el.style.width = `${vp.width}px`;
    v.el.style.height = `${vp.height}px`;
    const dpr = Math.max(1, globalThis.devicePixelRatio || 1);
    const outScale = Math.min(dpr, Math.sqrt(MAX_CANVAS_PX / Math.max(1, vp.width * vp.height)));
    const canvas = document.createElement('canvas');
    canvas.className = 'lp-canvas';
    canvas.width = Math.max(1, Math.floor(vp.width * outScale));
    canvas.height = Math.max(1, Math.floor(vp.height * outScale));
    canvas.style.width = `${vp.width}px`;
    canvas.style.height = `${vp.height}px`;
    const withForm = v.it.src === 0 && doc.conForm && !locked();
    try { v.task?.cancel(); } catch { /* nada */ }
    const task = page.render({
      canvasContext: canvas.getContext('2d', { alpha: false }), canvas, viewport: vp,
      transform: outScale !== 1 ? [outScale, 0, 0, outScale, 0, 0] : null,
      annotationMode: withForm ? pdfjs.AnnotationMode.ENABLE_FORMS : pdfjs.AnnotationMode.ENABLE,
    });
    v.task = task;
    try { await task.promise; } catch (e) {
      if (v.task === task) v.task = null;
      canvas.width = 0;
      if (e?.name === 'RenderingCancelledException' || my !== gen) { if (v.state === 'rendering' && !v.task) v.state = v.canvas ? 'done' : 'empty'; return; }
      v.state = 'error';
      v.canvasWrap.replaceChildren(h('div', { class: 'lp-page-err', text: 'No se pudo dibujar esta página.' }));
      return;
    }
    if (v.task === task) v.task = null;
    if (my !== gen || disposed || !views.includes(v) || !rendered.has(v)) { canvas.width = 0; if (v.state === 'rendering') v.state = 'empty'; return; }
    if (v.canvas && v.canvas !== canvas) { v.canvas.width = 0; v.canvas.height = 0; }
    v.canvas = canvas;
    v.vp = vp; v.zoom = z; v.rot = rot; v.state = 'done';
    renders += 1;
    v.el.style.setProperty('--scale-factor', String(vp.scale));
    v.el.style.setProperty('--total-scale-factor', String(vp.scale));
    v.el.style.setProperty('--user-unit', '1');
    v.svg = s('svg', { class: 'lp-svg', width: vp.width, height: vp.height, viewBox: `0 0 ${vp.width} ${vp.height}` });
    v.g = s('g', { transform: `matrix(${vp.transform.join(' ')})` });
    v.svg.append(v.g);
    v.canvasWrap.replaceChildren(canvas, v.svg);
    drawOverlay(v);
    // capa de texto (para seleccionar y buscar)
    try {
      v.textDiv.replaceChildren();
      const tl = new pdfjs.TextLayer({ textContentSource: page.streamTextContent({ includeMarkedContent: true, disableNormalization: true }), container: v.textDiv, viewport: vp });
      v.textLayer = tl;
      await tl.render();
      if (v.textLayer !== tl || my !== gen) return;
      v.textLayer = null;
      v.textDiv.append(h('div', { class: 'endOfContent' }));
      markHits(v);
    } catch { /* sin texto: no pasa nada */ }
    if (withForm && my === gen) await buildForm(v, page, vp);
  }

  function onScroll() {
    if (scrollRaf) return;
    scrollRaf = requestAnimationFrame(() => {
      scrollRaf = 0;
      if (!views.length) return;
      const mid = ui.pages.scrollTop + ui.pages.clientHeight * 0.35;
      let lo = 0, hi = views.length - 1;
      while (lo < hi) {
        const m = (lo + hi + 1) >> 1;
        if (views[m].el.offsetTop <= mid) lo = m; else hi = m - 1;
      }
      if (lo !== cur) { cur = lo; onPageChange(); }
      hideSelbar();
    });
  }

  function goTo(i, smooth = false) {
    if (!views.length || !Number.isFinite(i)) { syncChrome(); return; }
    const n = Math.max(0, Math.min(views.length - 1, Math.round(i)));
    const v = views[n];
    if (mode === 'organizar') { cur = n; onPageChange(); return; }
    ui.pages.scrollTo({ top: v.el.offsetTop - 12, behavior: smooth ? 'smooth' : 'auto' });
    cur = n;
    void renderView(v);
    onPageChange();
  }

  function onPageChange() {
    ui.pageInput.value = String(cur + 1);
    for (const t of ui.thumbs.querySelectorAll('.lp-thumb[aria-current]')) t.removeAttribute('aria-current');
    const t = ui.thumbs.children[cur];
    if (t) {
      t.setAttribute('aria-current', 'page');
      const r = t.getBoundingClientRect(), pr = ui.thumbs.getBoundingClientRect();
      if (r.top < pr.top || r.bottom > pr.bottom) ui.thumbs.scrollTop = t.offsetTop - 60;
    }
    clearTimeout(progressTimer);
    progressTimer = setTimeout(() => { progressTimer = null; void saveProgress(); sendBrief(); }, 1500);
  }

  async function saveProgress() {
    if (!doc || !canCall()) return;
    const it = plan[cur];
    // la página se guarda en la numeración original del PDF (si no se ha reorganizado coincide)
    const pagina = it && it.src === 0 ? it.page + 1 : cur + 1;
    try { await call('guardar_progreso', { doc: doc.id, pagina, zoom: Math.round(zoom * 100) / 100 }); } catch { /* no pasa nada */ }
  }

  function sendBrief() {
    if (typeof context.setBrief !== 'function') return;
    try {
      context.setBrief(briefText(doc ? { nombre: doc.nombre, pagina: cur + 1, paginas: plan.length, texto: upload.state === 'listo' } : null));
    } catch { /* opcional */ }
  }

  function setZoom(z) {
    if (!doc) return;
    fit = 'libre';
    zoom = Math.max(0.25, Math.min(4, z));
    resizeViews();
    void saveAjustes({ ajuste: 'libre' });
  }
  function setFit(f) {
    fit = f;
    if (doc && f !== 'libre') { zoom = fitZoom(); resizeViews(); }
    syncChrome();
    void saveAjustes({ ajuste: f });
  }
  function onResize() {
    if (!doc || fit === 'libre' || mode === 'organizar') return;
    const z = fitZoom();
    if (Math.abs(z - zoom) > 0.01) { zoom = z; resizeViews(); }
  }
  function setInvert(v) { invert = v; syncChrome(); void saveAjustes({ invertir: v }); }
  function setThumbs(v) { showThumbs = v; syncChrome(); requestAnimationFrame(onResize); void saveAjustes({ miniaturas: v }); }

  // ---------------------------------------------------------- miniaturas
  function thumbBox(it, width, cls) {
    const { w, h: hh } = cssSize(it, 1);
    const height = Math.round((width * hh) / w);
    const box = h('div', { class: `lp-tbox ${cls || ''}`.trim(), style: `width:${width}px;height:${height}px`, dataset: { src: String(it.src), page: String(it.page), rot: String(totalRot(it)), w: String(width) } });
    thumbIo?.observe(box);
    return box;
  }

  function renderThumbs() {
    ui.thumbs.replaceChildren(...plan.map((it, i) => h('button', {
      type: 'button', class: 'lp-thumb', 'aria-label': `Ir a la página ${i + 1}`, onclick: () => goTo(i),
    }, [thumbBox(it, 104), h('span', { class: 'lp-tnum', text: String(i + 1) })])));
    const t = ui.thumbs.children[cur];
    if (t) t.setAttribute('aria-current', 'page');
  }

  function onThumbIntersect(entries) {
    for (const e of entries) if (e.isIntersecting) { thumbIo?.unobserve(e.target); void drawThumb(e.target); }
  }

  async function drawThumb(box) {
    const S = sources[Number(box.dataset.src)];
    if (!S || box.dataset.done) return;
    box.dataset.done = '1';
    const my = gen;
    try {
      const page = await S.pdf.getPage(Number(box.dataset.page) + 1);
      if (my !== gen) return;
      const base = page.getViewport({ scale: 1, rotation: Number(box.dataset.rot) });
      const scale = Number(box.dataset.w) / base.width;
      const dpr = Math.min(2, Math.max(1, globalThis.devicePixelRatio || 1));
      const vp = page.getViewport({ scale: scale * dpr, rotation: Number(box.dataset.rot) });
      const c = document.createElement('canvas');
      c.className = 'lp-tcanvas';
      c.width = Math.floor(vp.width); c.height = Math.floor(vp.height);
      await page.render({ canvasContext: c.getContext('2d', { alpha: false }), canvas: c, viewport: vp }).promise;
      if (my !== gen) { c.width = 0; return; }
      box.replaceChildren(c);
    } catch { delete box.dataset.done; }
  }

  // ------------------------------------------------------ anotaciones
  let aSeq = 0;
  const newId = () => `a${Date.now().toString(36)}${(aSeq++).toString(36)}`;
  const flatD = (p) => p.reduce((d, v, i) => d + (i % 2 ? ` ${v.toFixed(2)}` : `${i ? ' L' : 'M'}${v.toFixed(2)}`), '');

  function drawOverlay(v) {
    if (!v.g || !v.vp) return;
    v.g.replaceChildren();
    v.notesDiv.replaceChildren();
    for (const a of annots[pageKey(v.it)] || []) {
      const g = s('g', { 'data-id': a.id, class: `lp-a lp-a-${a.t}` });
      if (a.t === 'hl') {
        for (const [x1, y1, x2, y2] of a.rects) g.append(s('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, fill: a.color, 'fill-opacity': 0.35 }));
      } else if (a.t === 'ul') {
        for (const [x1, y1, x2, y2] of a.rects) {
          const th = Math.max(0.8, (y2 - y1) * 0.07);
          g.append(s('line', { x1, y1: y1 + th, x2, y2: y1 + th, stroke: a.color, 'stroke-width': th }));
        }
      } else if (a.t === 'ink' || a.t === 'sig') {
        for (const p of a.paths) g.append(s('path', { d: flatD(p), fill: 'none', stroke: a.color, 'stroke-width': a.w || 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
      } else if (a.t === 'txt') {
        const t = s('text', {
          transform: `translate(${a.x} ${a.y}) rotate(${a.rot || 0}) scale(1 -1)`, fill: a.color, 'font-size': a.size,
          'font-family': a.font === 'cursiva' ? '"Times New Roman", Times, serif' : 'Helvetica, Arial, sans-serif',
          'font-style': a.font === 'cursiva' ? 'italic' : 'normal',
        });
        String(a.text).split('\n').forEach((line, k) => {
          const sp = s('tspan', { x: 0, y: k * a.size * 1.25 });
          sp.textContent = line || ' ';
          t.append(sp);
        });
        g.append(t);
      } else if (a.t === 'note') {
        const [px, py] = v.vp.convertToViewportPoint(a.x, a.y);
        v.notesDiv.append(h('button', {
          type: 'button', class: 'lp-pin', style: `left:${px}px;top:${py}px`, dataset: { id: a.id },
          title: a.text ? clip(a.text, 120) : 'Nota vacía', 'aria-label': `Nota: ${clip(a.text || 'vacía', 80)}`,
          onclick: (e) => { e.stopPropagation(); if (mode === 'editar' && tool === 'erase') removeAnnot(v.it, a.id); else openNoteEditor(v, a); },
        }, [icon('note')]));
        continue;
      }
      v.g.append(g);
    }
  }

  function redrawAll() { for (const v of rendered) drawOverlay(v); }

  function addAnnot(it, a) {
    const key = pageKey(it);
    commit(() => { annots = { ...annots, [key]: [...(annots[key] || []), { id: newId(), ...a }] }; });
  }
  function removeAnnot(it, id) {
    const key = pageKey(it);
    if (!(annots[key] || []).some((a) => a.id === id)) return;
    commit(() => {
      const list = annots[key].filter((a) => a.id !== id);
      annots = { ...annots };
      if (list.length) annots[key] = list; else delete annots[key];
    });
  }
  function updateAnnot(it, id, patch) {
    const key = pageKey(it);
    commit(() => { annots = { ...annots, [key]: (annots[key] || []).map((a) => (a.id === id ? { ...a, ...patch } : a)) }; });
  }

  // ---------------------------------------------------------- historial
  const snapshot = () => JSON.stringify({ plan, annots, form });
  function commit(fn) {
    const before = snapshot();
    const planBefore = JSON.stringify(plan);
    fn();
    if (snapshot() === before) return;
    past.push(before);
    if (past.length > 80) past.shift();
    future = [];
    changed(JSON.stringify(plan) !== planBefore);
  }
  function restore(snap) {
    const o = JSON.parse(snap);
    const planChanged = JSON.stringify(o.plan) !== JSON.stringify(plan);
    plan = o.plan; annots = o.annots; form = o.form;
    changed(planChanged, true);
  }
  function undo() { if (!past.length) return; future.push(snapshot()); restore(past.pop()); }
  function redo() { if (!future.length) return; past.push(snapshot()); restore(future.pop()); }

  function changed(planChanged, refreshForm = false) {
    dirty = true;
    if (planChanged) {
      if (cur >= plan.length) cur = plan.length - 1;
      const keep = ui.pages.scrollTop;
      layout(false);
      ui.pages.scrollTop = keep;
      upload.sig = '';
      if (search.q) search.hits = [];
    } else {
      redrawAll();
      if (refreshForm) syncFormInputs();
    }
    scheduleDraft();
    syncChrome();
    if (panel === 'notas') renderNotesPanel();
  }

  let draftTimer = null;
  function scheduleDraft() {
    clearTimeout(draftTimer);
    draftTimer = setTimeout(() => {
      draftTimer = null;
      if (!doc || locked()) return;
      const own = Object.fromEntries(Object.entries(annots).filter(([k]) => k.startsWith('0:')));
      if (!Object.keys(own).length && !Object.keys(form).length) void idbDel('drafts', doc.id);
      else void idbSet('drafts', doc.id, { annots: own, form, ts: Date.now() });
    }, 1200);
  }

  async function restoreDraft() {
    if (!doc || locked()) return;
    try {
      const { idbGet } = await import('./files.js');
      const d = await idbGet('drafts', doc.id);
      if (!d || !isPlainObject(d.annots)) return;
      const n = plan.length;
      annots = Object.fromEntries(Object.entries(d.annots).filter(([k, list]) => /^0:\d+$/.test(k) && Number(k.slice(2)) < n && Array.isArray(list)));
      form = isPlainObject(d.form) ? d.form : {};
      if (Object.keys(annots).length || Object.keys(form).length) {
        dirty = true;
        doc.draft = true;
        setTimeout(() => { if (doc?.draft) banner('Recuperé las anotaciones sin guardar de la última vez. Guarda una copia para conservarlas en el PDF.', 'info', 9000); }, 50);
      }
    } catch { /* sin IndexedDB */ }
  }

  // --------------------------------------------------------- formulario
  async function buildForm(v, page, vp) {
    let anns;
    try { anns = await page.getAnnotations({ intent: 'display' }); } catch { return; }
    if (!rendered.has(v) || v.vp !== vp) return;
    const kids = [];
    for (const a of anns) {
      if (a.subtype !== 'Widget' || !a.fieldName || a.hidden) continue;
      const [x1, y1, x2, y2] = normRect(...vp.convertToViewportRectangle(a.rect));
      const style = `left:${x1}px;top:${y1}px;width:${x2 - x1}px;height:${y2 - y1}px;font-size:${Math.max(9, Math.min(16 * zoom, (y2 - y1) * 0.62))}px`;
      const name = a.fieldName;
      const has = Object.prototype.hasOwnProperty.call(form, name);
      let el;
      if (a.fieldType === 'Tx') {
        el = a.multiLine ? h('textarea', { class: 'lp-field', style }) : h('input', { type: 'text', class: 'lp-field', style });
        el.value = has ? String(form[name]) : String(a.fieldValue ?? '');
        if (a.maxLen) el.maxLength = a.maxLen;
        el.addEventListener('input', () => setField(name, el.value));
      } else if (a.fieldType === 'Btn' && a.checkBox) {
        el = h('input', { type: 'checkbox', class: 'lp-field lp-check', style });
        el.checked = has ? Boolean(form[name]) : Boolean(a.fieldValue && a.fieldValue !== 'Off');
        el.addEventListener('change', () => setField(name, el.checked, true));
      } else if (a.fieldType === 'Btn' && a.radioButton) {
        el = h('input', { type: 'radio', class: 'lp-field lp-check', style, name: `lp-r-${v.it.id}-${name}`, value: a.buttonValue });
        el.checked = (has ? form[name] : a.fieldValue) === a.buttonValue;
        el.addEventListener('change', () => { if (el.checked) setField(name, a.buttonValue, true); });
      } else if (a.fieldType === 'Ch' && !a.multiSelect) {
        el = h('select', { class: 'lp-field lp-select', style }, [h('option', { value: '', text: '—' }),
          ...(a.options || []).map((o) => h('option', { value: o.exportValue ?? o.displayValue, text: o.displayValue ?? o.exportValue }))]);
        const val = has ? form[name] : (Array.isArray(a.fieldValue) ? a.fieldValue[0] : a.fieldValue);
        el.value = val ?? '';
        el.addEventListener('change', () => setField(name, el.value, true));
      } else continue;
      el.dataset.field = name;
      el.setAttribute('aria-label', a.alternativeText || name);
      if (a.readOnly) el.disabled = true;
      el.addEventListener('focus', () => { fieldSnap = snapshot(); });
      el.addEventListener('blur', () => { if (fieldSnap && fieldSnap !== snapshot()) { past.push(fieldSnap); future = []; syncChrome(); } fieldSnap = null; });
      kids.push(el);
    }
    v.formDiv.replaceChildren(...kids.filter(Boolean));
  }
  let fieldSnap = null;

  function setField(name, value, discrete = false) {
    if (discrete) {
      past.push(snapshot());
      if (past.length > 80) past.shift();
      future = [];
      form = { ...form, [name]: value };
      fieldSnap = snapshot();
    }
    else form = { ...form, [name]: value };
    dirty = true;
    scheduleDraft();
    syncChrome();
  }

  function syncFormInputs() {
    for (const v of rendered) {
      for (const el of v.formDiv.querySelectorAll('[data-field]')) {
        const name = el.dataset.field;
        const has = Object.prototype.hasOwnProperty.call(form, name);
        if (el.type === 'checkbox') el.checked = has ? Boolean(form[name]) : el.defaultChecked;
        else if (el.type === 'radio') el.checked = has ? form[name] === el.value : el.defaultChecked;
        else el.value = has ? String(form[name]) : '';
      }
    }
  }

  // ------------------------------------------------- herramientas ratón
  function setMode(m) {
    if (!doc || (locked() && m !== 'leer')) return;
    mode = m;
    if (m !== 'editar') tool = 'sel';
    hideSelbar();
    syncChrome();
    if (m === 'organizar') renderGrid();
    else requestAnimationFrame(() => { onResize(); goTo(cur); });
  }
  function setTool(t) { tool = t; if (t === 'sig' && !state?.firma) openFirma(); syncChrome(); }

  function localPt(v, e) {
    const r = v.el.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  function onPagePointerDown(v, e) {
    if (e.button !== 0 || !v.vp) return;
    if (e.target.closest('.lp-field, .lp-pin, .lp-pop')) return;
    if (mode !== 'editar' || locked()) return;
    const pt = localPt(v, e);
    if (tool === 'hl' || tool === 'ul') {
      if (e.target.closest('.textLayer span')) return; // se marca seleccionando texto
      dragShape(v, e, pt);
    } else if (tool === 'ink') {
      dragInk(v, e, pt);
    } else if (tool === 'txt') {
      e.preventDefault();
      openTextEditor(v, pt);
    } else if (tool === 'note') {
      e.preventDefault();
      const [x, y] = v.vp.convertToPdfPoint(...pt);
      const id = newId();
      const key = pageKey(v.it);
      commit(() => { annots = { ...annots, [key]: [...(annots[key] || []), { id, t: 'note', x, y, text: '' }] }; });
      const a = annots[key].find((n) => n.id === id);
      if (a) openNoteEditor(v, a, true);
    } else if (tool === 'sig') {
      e.preventDefault();
      placeFirma(v, pt);
    } else if (tool === 'erase') {
      const g = e.target.closest('[data-id]');
      if (g) { e.preventDefault(); removeAnnot(v.it, g.dataset.id); }
    }
  }

  function track(v, e, onMove, onEnd) {
    e.preventDefault();
    try { v.el.setPointerCapture(e.pointerId); } catch { /* nada */ }
    const move = (ev) => onMove(localPt(v, ev));
    const end = (ev) => {
      v.el.removeEventListener('pointermove', move);
      v.el.removeEventListener('pointerup', end);
      v.el.removeEventListener('pointercancel', end);
      onEnd(ev.type === 'pointercancel' ? null : localPt(v, ev));
    };
    v.el.addEventListener('pointermove', move);
    v.el.addEventListener('pointerup', end);
    v.el.addEventListener('pointercancel', end);
  }

  function dragShape(v, e, p0) {
    const tmp = s('rect', { class: 'lp-tmp', x: p0[0], y: p0[1], width: 0, height: 0, fill: color, 'fill-opacity': 0.3, stroke: color });
    v.svg?.append(tmp);
    track(v, e, (p) => {
      const [x1, y1, x2, y2] = normRect(p0[0], p0[1], p[0], p[1]);
      tmp.setAttribute('x', x1); tmp.setAttribute('y', y1); tmp.setAttribute('width', x2 - x1); tmp.setAttribute('height', y2 - y1);
    }, (p) => {
      tmp.remove();
      if (!p || Math.abs(p[0] - p0[0]) < 4 || Math.abs(p[1] - p0[1]) < 3) return;
      const a = v.vp.convertToPdfPoint(...p0), b = v.vp.convertToPdfPoint(...p);
      addAnnot(v.it, { t: tool, rects: [normRect(a[0], a[1], b[0], b[1]).map((n) => +n.toFixed(2))], color });
    });
  }

  function dragInk(v, e, p0) {
    const pts = [...v.vp.convertToPdfPoint(...p0)];
    let last = p0;
    const w = 2;
    const path = s('path', { d: flatD(pts), fill: 'none', stroke: inkColor, 'stroke-width': w, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
    v.g?.append(path);
    track(v, e, (p) => {
      if (Math.hypot(p[0] - last[0], p[1] - last[1]) < 1.5 || pts.length > 4000) return;
      last = p;
      pts.push(...v.vp.convertToPdfPoint(...p));
      path.setAttribute('d', flatD(pts));
    }, () => {
      path.remove();
      if (pts.length === 2) pts.push(pts[0] + 0.5, pts[1]);
      const simple = simplify(pts.map((n) => +n.toFixed(2)), 0.35);
      addAnnot(v.it, { t: 'ink', paths: [simple], w, color: inkColor });
    });
  }

  function popAt(v, pt, kids) {
    closePops();
    const pop = h('div', { class: 'lp-pop', style: `left:${Math.min(pt[0], v.vp.width - 250)}px;top:${pt[1]}px` }, kids);
    v.notesDiv.append(pop);
    return pop;
  }
  function closePops() { for (const p of ui.pages?.querySelectorAll('.lp-pop') || []) p.remove(); }

  function openTextEditor(v, pt) {
    const ta = h('textarea', { class: 'lp-input lp-txt-in', rows: '3', placeholder: 'Escribe el texto…', 'aria-label': 'Texto para añadir al PDF' });
    const rot = totalRot(v.it);
    const ok = () => {
      const text = ta.value.replace(/\r\n?/g, '\n').trim();
      pop.remove();
      if (!text) return;
      // la línea base queda una altura de letra por debajo del clic (en la dirección de lectura)
      const k = txtSize * zoom * CSS_UNITS;
      const [x, y] = v.vp.convertToPdfPoint(pt[0], pt[1] + k);
      const [ax, ay] = v.vp.convertToPdfPoint(pt[0], pt[1]);
      const [bx, by] = v.vp.convertToPdfPoint(pt[0] + 10, pt[1]);
      const angle = Math.round((Math.atan2(by - ay, bx - ax) * 180) / Math.PI / 90) * 90;
      addAnnot(v.it, { t: 'txt', x: +x.toFixed(2), y: +y.toFixed(2), size: txtSize, rot: ((angle % 360) + 360) % 360, font: 'helv', text: clip(text, 2000), color: inkColor });
      void rot;
    };
    const pop = popAt(v, pt, [ta, h('div', { class: 'lp-row' }, [btn('Añadir', ok, { class: 'lp-primary' }), btn('Cancelar', () => pop.remove())]),
      h('p', { class: 'lp-muted lp-small', text: 'Ctrl+Intro para añadir. Usa letras latinas: otros símbolos se guardan como «?».' })]);
    ta.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.stopPropagation(); pop.remove(); }
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); ok(); }
    });
    ta.focus();
  }

  function openNoteEditor(v, a, fresh = false) {
    const [px, py] = v.vp.convertToViewportPoint(a.x, a.y);
    const ta = h('textarea', { class: 'lp-input', rows: '4', 'aria-label': 'Texto de la nota', placeholder: 'Escribe tu nota…' });
    ta.value = a.text || '';
    const ok = () => {
      pop.remove();
      const text = clip(ta.value.trim(), 2000);
      if (!text && fresh) { removeAnnot(v.it, a.id); past.splice(-2, 2); return; }
      if (text !== a.text) updateAnnot(v.it, a.id, { text });
    };
    const pop = popAt(v, [px + 18, py], [h('strong', { text: 'Nota' }), ta, h('div', { class: 'lp-row' }, [
      btn('Guardar', ok, { class: 'lp-primary' }), btn('Borrar nota', () => { pop.remove(); removeAnnot(v.it, a.id); }), btn('Cerrar', () => { pop.remove(); if (fresh && !a.text && !ta.value.trim()) { removeAnnot(v.it, a.id); past.splice(-2, 2); } }),
    ])]);
    ta.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); pop.remove(); } if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); ok(); } });
    ta.focus();
  }

  // ---------------------------------------------------- selección de texto
  function selectionInPages() {
    const sel = globalThis.getSelection?.();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    const range = sel.getRangeAt(0);
    if (!ui.pages.contains(range.commonAncestorContainer)) return null;
    const text = sel.toString().replace(/\s+\n/g, '\n').trim();
    if (!text) return null;
    return { sel, range, text };
  }

  function onPagesPointerUp() {
    const got = selectionInPages();
    if (!got) { hideSelbar(); return; }
    const pageEl = (got.range.startContainer.parentElement || got.range.startContainer).closest?.('.lp-page');
    lastSel = { text: got.text, page: pageEl ? Number(pageEl.dataset.i) + 1 : cur + 1 };
    renderIrisSel();
    if (mode === 'editar' && (tool === 'hl' || tool === 'ul')) { fromSelection(tool); return; }
    showSelbar(got.range);
  }

  function showSelbar(range) {
    const r = range.getBoundingClientRect();
    const host = ui.selbar.parentElement.getBoundingClientRect();
    ui.selbar.hidden = false;
    ui.selbar.querySelectorAll('button')[0].disabled = locked();
    ui.selbar.querySelectorAll('button')[1].disabled = locked();
    const left = Math.max(8, Math.min(host.width - ui.selbar.offsetWidth - 8, r.left - host.left));
    const top = r.top - host.top - ui.selbar.offsetHeight - 8;
    ui.selbar.style.left = `${left}px`;
    ui.selbar.style.top = `${top < 4 ? r.bottom - host.top + 8 : top}px`;
  }
  function hideSelbar() { if (ui.selbar) ui.selbar.hidden = true; }

  /** Convierte la selección actual en resaltado/subrayado (una anotación por página). */
  function fromSelection(t) {
    hideSelbar();
    if (locked()) return false;
    const got = selectionInPages();
    if (!got) return false;
    const rects = [...got.range.getClientRects()];
    const byPage = new Map();
    for (const v of rendered) {
      if (!v.vp) continue;
      const pr = v.el.getBoundingClientRect();
      for (const r of rects) {
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        if (r.width < 1 || r.height < 2 || r.height > pr.height * 0.15 || cx < pr.left || cx > pr.right || cy < pr.top || cy > pr.bottom) continue;
        const a = v.vp.convertToPdfPoint(r.left - pr.left, r.top - pr.top);
        const b = v.vp.convertToPdfPoint(r.right - pr.left, r.bottom - pr.top);
        if (!byPage.has(v)) byPage.set(v, []);
        byPage.get(v).push(normRect(a[0], a[1], b[0], b[1]));
      }
    }
    if (!byPage.size) return false;
    commit(() => {
      const next = { ...annots };
      for (const [v, list] of byPage) {
        const key = pageKey(v.it);
        next[key] = [...(next[key] || []), { id: newId(), t, color, rects: mergeRects(list).map((r) => r.map((n) => +n.toFixed(2))) }];
      }
      annots = next;
    });
    got.sel.removeAllRanges();
    return true;
  }

  // ---------------------------------------------------------------- firma
  function viewAngle(v) {
    const [ax, ay] = v.vp.convertToPdfPoint(0, 0);
    const [bx, by] = v.vp.convertToPdfPoint(10, 0);
    const a = Math.round((Math.atan2(by - ay, bx - ax) * 180) / Math.PI / 90) * 90;
    return ((a % 360) + 360) % 360;
  }

  function placeFirma(v, pt) {
    const f = state?.firma;
    if (!f) { openFirma(); return; }
    const k = zoom * CSS_UNITS;
    if (f.tipo === 'texto') {
      const size = 26;
      const [x, y] = v.vp.convertToPdfPoint(pt[0], pt[1] + size * k * 0.5);
      addAnnot(v.it, { t: 'txt', x: +x.toFixed(2), y: +y.toFixed(2), size, rot: viewAngle(v), font: 'cursiva', text: f.texto, color: inkColor });
      return;
    }
    const sc = (170 * k) / Math.max(1, f.ancho);
    const paths = f.trazos.map((tr) => {
      const out = [];
      for (let i = 0; i + 1 < tr.length; i += 2) {
        const [x, y] = v.vp.convertToPdfPoint(pt[0] + tr[i] * sc, pt[1] + (tr[i + 1] - f.alto / 2) * sc);
        out.push(+x.toFixed(2), +y.toFixed(2));
      }
      return out;
    });
    addAnnot(v.it, { t: 'sig', paths, w: 1.6, color: inkColor });
  }

  function openFirma() {
    let tab = state?.firma?.tipo === 'texto' ? 'texto' : 'dibujo';
    const strokes = [];
    const W = 460, H = 170;
    const canvas = h('canvas', { class: 'lp-firma-canvas', width: String(W * 2), height: String(H * 2), style: `width:${W}px;height:${H}px`, 'aria-label': 'Dibuja tu firma con el ratón o el dedo' });
    const ctx = canvas.getContext('2d');
    ctx.scale(2, 2);
    const redraw = () => {
      ctx.clearRect(0, 0, W, H);
      ctx.strokeStyle = '#10202a'; ctx.lineWidth = 2.2; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      for (const st of strokes) {
        ctx.beginPath();
        for (let i = 0; i + 1 < st.length; i += 2) (i ? ctx.lineTo : ctx.moveTo).call(ctx, st[i], st[i + 1]);
        ctx.stroke();
      }
    };
    canvas.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      const r = canvas.getBoundingClientRect();
      const st = [e.clientX - r.left, e.clientY - r.top];
      strokes.push(st);
      try { canvas.setPointerCapture(e.pointerId); } catch { /* nada */ }
      const move = (ev) => { if (st.length < 1200) { st.push(ev.clientX - r.left, ev.clientY - r.top); redraw(); } };
      const up = () => { canvas.removeEventListener('pointermove', move); canvas.removeEventListener('pointerup', up); canvas.removeEventListener('pointercancel', up); redraw(); };
      canvas.addEventListener('pointermove', move);
      canvas.addEventListener('pointerup', up);
      canvas.addEventListener('pointercancel', up);
    });
    const typed = h('input', { type: 'text', class: 'lp-input', maxlength: '60', placeholder: 'Tu nombre', 'aria-label': 'Firma escrita' });
    typed.value = state?.firma?.tipo === 'texto' ? state.firma.texto : '';
    const preview = h('div', { class: 'lp-firma-prev', text: typed.value || 'Tu nombre' });
    typed.addEventListener('input', () => { preview.textContent = typed.value || 'Tu nombre'; });
    const msg = h('p', { class: 'lp-muted lp-small', role: 'status' });
    const drawPane = h('div', { class: 'lp-firma-pane' }, [canvas, h('div', { class: 'lp-row' }, [btn('Borrar trazos', () => { strokes.length = 0; redraw(); })])]);
    const typePane = h('div', { class: 'lp-firma-pane' }, [typed, preview]);
    const tabs = h('div', { class: 'lp-tabs lp-tabs-small', role: 'tablist' });
    const setTab = (t) => {
      tab = t;
      drawPane.hidden = t !== 'dibujo'; typePane.hidden = t !== 'texto';
      for (const b of tabs.children) b.setAttribute('aria-selected', String(b.dataset.t === t));
    };
    tabs.append(...[['dibujo', 'Dibujar'], ['texto', 'Escribir']].map(([t, l]) => h('button', { type: 'button', role: 'tab', class: 'lp-tab', dataset: { t }, onclick: () => setTab(t), text: l })));
    const save = async () => {
      let firma;
      if (tab === 'dibujo') {
        if (!strokes.length) { msg.textContent = 'Dibuja tu firma primero.'; return; }
        firma = firmaFromStrokes(strokes, W, H);
        if (!firma) { msg.textContent = 'La firma tiene demasiados trazos; prueba con una más sencilla.'; return; }
      } else {
        const t = typed.value.trim();
        if (!t) { msg.textContent = 'Escribe tu nombre.'; return; }
        firma = { tipo: 'texto', texto: clip(t, 60), estilo: 'cursiva' };
      }
      try {
        const res = await call('guardar_firma', { firma });
        state = { ...(state || {}), firma: res.firma, tiene_firma: true };
        closeOverlay();
        tool = 'sig';
        if (mode !== 'editar' && doc && !locked()) mode = 'editar';
        syncChrome();
        banner('Firma guardada en este equipo. Haz clic en la página donde quieras ponerla.', 'ok', 6000);
      } catch (e) { msg.textContent = e.message; }
    };
    const del = async () => {
      try { await call('guardar_firma', { firma: {} }); state = { ...(state || {}), firma: null, tiene_firma: false }; closeOverlay(); banner('Firma borrada.', 'ok', 3000); } catch (e) { msg.textContent = e.message; }
    };
    showOverlay('Mi firma', [
      h('p', { class: 'lp-muted', text: 'Se guarda solo en este equipo y se dibuja en el PDF como una imagen de tu firma. No es una firma digital certificada.' }),
      tabs, drawPane, typePane, msg,
      h('div', { class: 'lp-row lp-end' }, [state?.firma ? btn('Borrar firma guardada', del) : null, btn('Cancelar', closeOverlay), btn('Guardar firma', save, { class: 'lp-primary' })]),
    ]);
    setTab(tab);
    if (state?.firma?.tipo === 'dibujo') {
      const f = state.firma;
      const k = W / Math.max(f.ancho, 1);
      for (const tr of f.trazos) strokes.push(tr.map((n) => n * k));
      redraw();
    }
  }

  // ------------------------------------------------------- superposición
  let overlayKey = null;
  function showOverlay(title, kids, onKey) {
    overlayKey = onKey || null;
    ui.overlay.replaceChildren(h('div', { class: 'lp-dialog', role: 'dialog', 'aria-modal': 'true', 'aria-label': title }, [h('h2', { text: title }), ...kids.filter((k) => k != null && k !== false)]));
    ui.overlay.hidden = false;
    ui.overlay.querySelector('input, button')?.focus();
  }
  function closeOverlay() { if (!ui.overlay) return; ui.overlay.hidden = true; ui.overlay.replaceChildren(); overlayKey = null; }

  function askPassword(wrong, name, update, cancel) {
    const input = h('input', { type: 'password', class: 'lp-input', autocomplete: 'off', 'aria-label': 'Contraseña del PDF' });
    const go = () => { const pw = input.value; closeOverlay(); banner('Abriendo…', 'info'); update(pw); };
    showOverlay('PDF con contraseña', [
      h('p', { text: `«${name}» está protegido con contraseña.` }),
      wrong ? h('p', { class: 'lp-error', role: 'alert', text: 'Contraseña incorrecta. Prueba otra vez.' }) : null,
      input,
      h('p', { class: 'lp-muted lp-small', text: 'La contraseña solo se usa para abrirlo aquí; no se guarda. Los PDF protegidos se pueden leer, pero no editar ni guardar como copia.' }),
      h('div', { class: 'lp-row lp-end' }, [btn('Cancelar', () => { closeOverlay(); cancel(); }), btn('Abrir', go, { class: 'lp-primary' })]),
    ], (e) => { if (e.key === 'Enter') go(); if (e.key === 'Escape') { closeOverlay(); cancel(); } });
    input.focus();
  }

  // ------------------------------------------------------------ organizar
  function renderGrid() {
    if (!ui.grid) return;
    ui.grid.replaceChildren(...plan.map((it, i) => {
      const n = (annots[pageKey(it)] || []).length;
      const label = [`${i + 1}`, it.src ? clip(sources[it.src]?.name || '', 18) : '', it.rot ? `${it.rot}°` : ''].filter(Boolean).join(' · ');
      const card = h('div', {
        class: 'lp-card', role: 'checkbox', tabindex: '0', draggable: 'true', dataset: { id: String(it.id), i: String(i) },
        'aria-label': `Página ${i + 1}${it.src ? ` de ${sources[it.src]?.name}` : ''}`,
        onclick: (e) => toggleSel(it.id, i, e.shiftKey),
        onkeydown: (e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggleSel(it.id, i, e.shiftKey); } },
        ondragstart: (e) => { e.dataTransfer.setData('text/x-lp-page', String(it.id)); e.dataTransfer.effectAllowed = 'move'; },
        ondragover: (e) => { if (e.dataTransfer.types.includes('text/x-lp-page')) { e.preventDefault(); card.dataset.over = 'true'; } },
        ondragleave: () => { delete card.dataset.over; },
        ondrop: (e) => {
          delete card.dataset.over;
          const raw = e.dataTransfer.getData('text/x-lp-page');
          const id = Number(raw);
          if (raw === '' || !Number.isInteger(id)) return;
          e.preventDefault(); e.stopPropagation();
          const r = card.getBoundingClientRect();
          const after = e.clientX > r.left + r.width / 2;
          const ids = selected.has(id) ? plan.filter((p) => selected.has(p.id)).map((p) => p.id) : [id];
          if (ids.includes(it.id)) return;
          const set = new Set(ids);
          const to = plan.slice(0, i).filter((p) => !set.has(p.id)).length + (after ? 1 : 0);
          commit(() => { plan = movePlan(plan, ids, to); });
        },
      }, [thumbBox(it, 132, 'lp-card-thumb'), h('span', { class: 'lp-card-label', text: label }), n ? h('span', { class: 'lp-badge', title: `${n} anotaciones`, text: `✎ ${n}` }) : null]);
      return card;
    }));
    renderGridSel();
  }
  let lastClick = -1;
  function toggleSel(id, i, range) {
    if (range && lastClick >= 0) {
      const [a, b] = [Math.min(lastClick, i), Math.max(lastClick, i)];
      for (let k = a; k <= b; k++) selected.add(plan[k].id);
    } else if (selected.has(id)) selected.delete(id); else selected.add(id);
    lastClick = i;
    renderGridSel();
  }
  function renderGridSel() {
    const valid = new Set(plan.map((p) => p.id));
    for (const id of [...selected]) if (!valid.has(id)) selected.delete(id);
    for (const c of ui.grid.children) c.setAttribute('aria-checked', String(selected.has(Number(c.dataset.id))));
    ui.orgCount.textContent = selected.size ? `${selected.size} seleccionada${selected.size === 1 ? '' : 's'}` : paginas(plan.length);
    syncOrg();
  }
  function selectRange() {
    const idx = parseRange(ui.rangeIn.value, plan.length);
    if (!idx) { banner('Escribe páginas como «1-3, 5».', 'warn', 4000); return; }
    selected = new Set(idx.map((i) => plan[i].id));
    renderGridSel();
  }
  function syncOrg() {
    if (!ui.split1) return;
    const at = Number(ui.splitIn.value);
    const ok = Number.isInteger(at) && at >= 1 && at < plan.length;
    ui.split1.disabled = !ok || locked();
    ui.split2.disabled = !ok || locked();
  }
  const targetIds = () => (selected.size ? plan.filter((p) => selected.has(p.id)).map((p) => p.id) : plan[cur] ? [plan[cur].id] : []);
  function orgRotate(d) { const ids = targetIds(); if (ids.length) commit(() => { plan = rotatePlan(plan, ids, d); }); }
  function orgMove(dir) {
    const ids = targetIds();
    if (!ids.length) return;
    const first = plan.findIndex((p) => ids.includes(p.id));
    commit(() => { plan = movePlan(plan, ids, dir < 0 ? Math.max(0, first - 1) : first + 1); });
  }
  function orgDelete() {
    const ids = targetIds();
    const next = removeFromPlan(plan, ids);
    if (!next) { banner('No puedes eliminar todas las páginas.', 'warn', 4000); return; }
    commit(() => { plan = next; });
    selected.clear();
    renderGridSel();
    banner(`${ids.length} página${ids.length === 1 ? '' : 's'} quitada${ids.length === 1 ? '' : 's'} de la copia. Deshacer: Ctrl+Z.`, 'ok', 5000);
  }

  async function onMerge(file) {
    if (!doc || locked()) return;
    let got = file ? { file } : await pickPdf(ui.file);
    if (!got?.file) return;
    if (sources.length >= 12) { banner('Como mucho se pueden unir 12 PDF en una copia.', 'warn'); return; }
    let bytes;
    try { bytes = new Uint8Array(await got.file.arrayBuffer()); } catch { banner('No se pudo leer el archivo.', 'error'); return; }
    if (!looksPdfHead(bytes)) { banner(`«${baseName(got.file.name)}» no es un PDF.`, 'error'); return; }
    const [pdfjs, saveMod] = await Promise.all([loadPdfjs(), loadSave()]);
    if (saveMod.looksEncrypted(bytes)) { banner(`«${baseName(got.file.name)}» está protegido y no se puede unir.`, 'error'); return; }
    let pdf;
    try { pdf = await pdfjs.getDocument({ data: bytes.slice(), isEvalSupported: false, enableXfa: false, useSystemFonts: true, verbosity: 0 }).promise; } catch {
      banner(`«${baseName(got.file.name)}» está dañado y no se puede unir.`, 'error'); return;
    }
    if (!doc) { void pdf.destroy(); return; }
    const src = sources.length;
    sources.push({ bytes, pdf, name: baseName(got.file.name), dims: [] });
    await loadDims(0, pdf.numPages, src);
    const maxId = nextPageId;
    nextPageId += pdf.numPages;
    commit(() => { plan = [...plan, ...planFrom(pdf.numPages, src, maxId)]; });
    banner(`${pdf.numPages === 1 ? 'Añadida 1 página' : `Añadidas ${pdf.numPages} páginas`} de «${baseName(got.file.name)}» al final. Guarda una copia para tener el PDF unido.`, 'ok', 7000);
  }

  async function exportWith(p) {
    const { exportPdf } = await loadSave();
    return exportPdf({ sources: sources.map((x) => x.bytes), plan: p, annots, form, title: doc.titulo });
  }

  function savedText(res, extra = '') {
    const size = formatBytes(res.size);
    return res.how === 'picker'
      ? `Copia guardada como «${res.name}» (${size}).${extra} El original no se ha tocado.`
      : `Copia descargada como «${res.name}» (${size}) en tu carpeta de descargas.${extra} El original no se ha tocado.`;
  }

  async function doSave(name, p, extra) {
    if (!doc || locked()) return null;
    let res;
    try { res = await saveCopy(name, () => exportWith(p)); } catch (e) {
      banner(e?.code ? e.message : `No se pudo guardar: ${clip(e?.message || String(e), 140)}`, 'error');
      return null;
    }
    if (!res) { banner('Guardado cancelado.', 'info', 3000); return null; }
    banner(savedText(res, extra), 'ok');
    return res;
  }

  async function onSaveCopy() {
    const res = await doSave(copyName(doc?.nombre), plan, '');
    if (res && doc) { dirty = false; doc.draft = false; void idbDel('drafts', doc.id); }
  }

  async function onExtract() {
    const p = plan.filter((x) => selected.has(x.id));
    if (!p.length) { banner('Selecciona primero las páginas que quieres guardar.', 'warn', 4000); return; }
    const nums = plan.map((x, i) => (selected.has(x.id) ? i + 1 : 0)).filter(Boolean);
    await doSave(copyName(doc.nombre, nums.length === 1 ? `pág. ${nums[0]}` : `${nums.length} págs.`), p, '');
  }

  async function onSplit(part) {
    const parts = splitPlan(plan, Number(ui.splitIn.value));
    if (!parts) return;
    await doSave(copyName(doc.nombre, `parte ${part + 1}`), parts[part], part === 0 ? ' Ahora pulsa «Guardar parte 2».' : '');
  }

  async function onOverwrite() {
    if (!doc || locked() || !canOverwrite(doc.handle)) return;
    const handle = doc.handle;
    let perm = 'denied';
    try {
      perm = (await handle.queryPermission?.({ mode: 'readwrite' })) || 'prompt';
      if (perm !== 'granted') perm = (await handle.requestPermission?.({ mode: 'readwrite' })) || 'denied';
    } catch { perm = 'denied'; }
    if (perm !== 'granted') { banner('El sistema no dio permiso para escribir en el original. Usa «Guardar una copia».', 'warn'); return; }
    const ok = await confirmDlg({ title: 'Sobrescribir el original', message: `Se reemplazará «${doc.nombre}» por la versión con tus cambios. Esto no se puede deshacer.`, confirmLabel: 'Sobrescribir', cancelLabel: 'Cancelar' });
    if (!ok || !doc) return;
    try {
      const done = await overwrite(handle, () => exportWith(plan));
      if (!done) { banner('No se pudo escribir en el original. Usa «Guardar una copia».', 'warn'); return; }
      dirty = false; doc.draft = false; void idbDel('drafts', doc.id);
      banner(`«${doc.nombre}» guardado con tus cambios.`, 'ok', 6000);
    } catch (e) { banner(`No se pudo guardar: ${clip(e?.message || String(e), 140)}`, 'error'); }
  }

  // ------------------------------------------------------- panel lateral
  function togglePanel(p, force) {
    if (!doc) return;
    panel = force || panel !== p ? p : null;
    syncChrome();
    renderSide();
    requestAnimationFrame(onResize);
    if (panel === 'iris') void ensureUpload();
    if (panel === 'buscar') ui.searchIn?.focus();
  }

  function renderSide() {
    if (!ui.side) return;
    irisSig = '';
    if (panel === 'indice') void renderContents();
    else if (panel === 'buscar') renderSearchPanel();
    else if (panel === 'notas') renderNotesPanel();
    else if (panel === 'iris') renderIris(true);
    else ui.side.replaceChildren();
  }

  function sideHead(title, ic) {
    return h('div', { class: 'lp-side-head' }, [icon(ic), h('h2', { text: title }), ibtn('close', 'Cerrar panel', () => togglePanel(panel))]);
  }

  // ----- búsqueda
  async function planTexts(onProgress) {
    const my = openGen;
    const out = [];
    const items = plan.slice();
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const k = pageKey(it);
      if (!texts.has(k)) {
        try {
          const p = await sources[it.src].pdf.getPage(it.page + 1);
          const tc = await p.getTextContent();
          texts.set(k, pageText(tc.items));
        } catch { texts.set(k, ''); }
        if (my !== openGen || disposed) throw new Error('stale');
        if (onProgress && (i % 10 === 9 || i === items.length - 1)) onProgress(i + 1, items.length);
      }
      out.push(texts.get(k));
    }
    return out;
  }


  let outlinePromise = null;
  async function loadOutline() {
    const pdf = sources[0]?.pdf;
    if (!pdf) return [];
    const raw = await pdf.getOutline() || [];
    const result = [];
    async function visit(items, level) {
      for (const item of items) {
        if (result.length >= 250 || level > 8) break;
        const row = { label: String(item.title || '(sin título)').slice(0, 180), level, page: -1 };
        result.push(row);
        // Only internal destinations; never follow outline URLs or actions.
        try {
          const dest = typeof item.dest === 'string' ? await pdf.getDestination(item.dest) : item.dest;
          if (Array.isArray(dest) && dest.length) row.page = Number.isInteger(dest[0]) ? dest[0] : await pdf.getPageIndex(dest[0]);
        } catch { /* unavailable internal destination */ }
        if (Array.isArray(item.items)) await visit(item.items, level + 1);
      }
    }
    await visit(raw, 1); return result;
  }
  async function renderContents() {
    if (!doc || panel !== 'indice') return;
    const id = doc.id, my = openGen;
    const list = h('nav', { class: 'lp-contents', 'aria-label': 'Índice y marcadores' });
    const label = h('input', { class: 'lp-input', maxlength: '80', placeholder: 'Nombre del marcador (opcional)', 'aria-label': 'Nombre del marcador' });
    const status = h('p', { class: 'lp-muted lp-pad', role: 'status', text: 'Cargando índice…' });
    ui.side.replaceChildren(sideHead('Índice y marcadores', 'note'), label,
      btn('Guardar esta página', async () => {
        if (!doc || doc.id !== id || my !== openGen) return;
        try {
          await call('gestionar_datos', { command: 'set_bookmark', data: { doc: id, key: pageKey(plan[cur]), label: label.value.trim() || `Página ${cur + 1}` } });
          if (!disposed && doc?.id === id) void renderContents();
        } catch (e) { if (!disposed) status.textContent = e.message; }
      }), status, list);
    try {
      const marks = await call('gestionar_datos', { command: 'get_bookmarks', data: { doc: id } });
      outlinePromise ||= loadOutline().catch(() => []);
      const entries = await outlinePromise;
      if (disposed || my !== openGen || doc?.id !== id || panel !== 'indice' || !list.isConnected) return;
      list.append(h('h3', { text: 'Tus marcadores' }));
      if (!marks.items.length) list.append(h('p', { class: 'lp-muted', text: 'Guarda una página para volver a ella después.' }));
      for (const mark of marks.items) {
        const i = plan.findIndex((it) => pageKey(it) === mark.key);
        list.append(h('div', { class: 'lp-bookmark' }, [btn(mark.label, () => { const at = plan.findIndex((it) => pageKey(it) === mark.key); if (at >= 0) goTo(at); }, { disabled: i < 0, class: 'lp-index-item', title: i < 0 ? 'Esta página fue retirada del documento' : `Ir a la página ${i + 1}` }),
          btn('Quitar', async () => {
            try { await call('gestionar_datos', { command: 'remove_bookmark', data: { doc: id, key: mark.key } }); if (!disposed && doc?.id === id) void renderContents(); }
            catch (e) { if (!disposed) status.textContent = e.message; }
          }, { 'aria-label': `Quitar marcador ${mark.label}` })]));
      }
      list.append(h('h3', { text: 'Índice del PDF' }));
      for (const entry of entries) {
        const i = plan.findIndex((it) => it.src === 0 && it.page === entry.page);
        list.append(btn(entry.label, () => { const at = plan.findIndex((it) => it.src === 0 && it.page === entry.page); if (at >= 0) goTo(at); }, { disabled: i < 0, class: 'lp-index-item', style: `padding-left:${10 + (entry.level - 1) * 10}px` }));
      }
      status.textContent = entries.length ? `${entries.length} entradas del índice · hasta 250` : 'Este PDF no trae índice. Puedes guardar tus propios marcadores.';
    } catch (e) { if (!disposed && my === openGen) status.textContent = e.message; }
  }

  async function saveDraftNow() {
    clearTimeout(draftTimer); draftTimer = null;
    if (!doc || locked()) return;
    const own = Object.fromEntries(Object.entries(annots).filter(([key]) => key.startsWith('0:')));
    await writeDraft(doc.id, { annots: own, form, ts: Date.now() });
  }

  function renderSearchPanel() {
    ui.searchIn = h('input', { type: 'search', class: 'lp-input', placeholder: 'Buscar en el PDF', 'aria-label': 'Buscar en el PDF', value: search.q });
    ui.searchIn.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const q = ui.searchIn.value.trim();
      if (q === search.q && search.hits.length) gotoHit((search.idx + (e.shiftKey ? -1 : 1) + search.hits.length) % search.hits.length);
      else void runSearch(q);
    });
    ui.searchStatus = h('p', { class: 'lp-muted lp-small', role: 'status' });
    ui.searchList = h('ol', { class: 'lp-hits' });
    ui.side.replaceChildren(sideHead('Buscar', 'search'), h('div', { class: 'lp-row' }, [ui.searchIn, btn('Buscar', () => runSearch(ui.searchIn.value.trim()))]), ui.searchStatus, ui.searchList);
    renderHits();
  }

  async function runSearch(q) {
    search = { q, hits: [], idx: -1 };
    for (const v of rendered) markHits(v);
    if (fold(q).length < 2) { if (ui.searchStatus) ui.searchStatus.textContent = 'Escribe al menos 2 letras.'; renderHits(); return; }
    if (ui.searchStatus) ui.searchStatus.textContent = 'Buscando…';
    let pages;
    try { pages = await planTexts((a, b) => { if (ui.searchStatus) ui.searchStatus.textContent = `Buscando… ${a}/${b}`; }); } catch { return; }
    if (search.q !== q) return;
    search.hits = findMatches(pages, q, 300);
    renderHits();
    if (search.hits.length) gotoHit(0);
    for (const v of rendered) markHits(v);
  }

  function renderHits() {
    if (!ui.searchList) return;
    const n = search.hits.length;
    if (ui.searchStatus && search.q && fold(search.q).length >= 2) {
      ui.searchStatus.textContent = n ? `${n >= 300 ? 'Más de 300' : n} resultado${n === 1 ? '' : 's'}. Intro: siguiente · Mayús+Intro: anterior.`
        : (texts.size && [...texts.values()].every((t) => !t) ? 'Este PDF no tiene texto que buscar (¿es un escaneo?).' : 'Sin resultados.');
    }
    ui.searchList.replaceChildren(...search.hits.slice(0, 300).map((hit, k) => h('li', {}, [h('button', {
      type: 'button', class: 'lp-hit-btn', 'aria-current': k === search.idx ? 'true' : null, onclick: () => gotoHit(k),
    }, [h('span', { class: 'lp-hit-page', text: `Pág. ${hit.page + 1}` }), h('span', {}, [hit.before, h('mark', { text: hit.match }), hit.after])])])));
  }

  function gotoHit(k) {
    const hit = search.hits[k];
    if (!hit) return;
    search.idx = k;
    if (mode === 'organizar') setMode('leer');
    goTo(hit.page);
    for (const b of ui.searchList?.querySelectorAll('[aria-current]') || []) b.removeAttribute('aria-current');
    ui.searchList?.children[k]?.firstChild?.setAttribute('aria-current', 'true');
    const v = views[hit.page];
    if (v?.state === 'done') markHits(v, true);
  }

  function markHits(v, scroll = false) {
    const q = fold(search.q || '').trim();
    let first = null;
    for (const sp of v.textDiv.querySelectorAll('span')) {
      const on = q.length >= 2 && fold(sp.textContent).includes(q);
      sp.classList.toggle('lp-hit', on);
      if (on && !first) first = sp;
    }
    if (scroll && first) {
      const top = v.el.offsetTop + (first.getBoundingClientRect().top - v.el.getBoundingClientRect().top) - ui.pages.clientHeight / 3;
      ui.pages.scrollTop = Math.max(0, top);
    }
  }

  // ----- lista de anotaciones
  const KIND = { hl: 'Resaltado', ul: 'Subrayado', note: 'Nota', ink: 'Dibujo', txt: 'Texto', sig: 'Firma' };
  function renderNotesPanel() {
    if (panel !== 'notas' || !ui.side) return;
    const rows = [];
    plan.forEach((it, i) => {
      for (const a of annots[pageKey(it)] || []) {
        const t = texts.get(pageKey(it));
        const detail = a.text || (a.t === 'hl' || a.t === 'ul' ? '' : '');
        rows.push(h('li', { class: 'lp-ann' }, [
          h('button', { type: 'button', class: 'lp-ann-main', onclick: () => { if (mode === 'organizar') setMode('leer'); goTo(i); } }, [
            h('span', { class: 'lp-hit-page', text: `Pág. ${i + 1}` }), h('span', { text: KIND[a.t] || a.t }),
            detail ? h('span', { class: 'lp-muted', text: clip(detail, 80) }) : null,
          ]),
          locked() ? null : ibtn('trash', `Borrar ${KIND[a.t] || 'anotación'} de la página ${i + 1}`, () => removeAnnot(it, a.id)),
        ]));
        void t;
      }
    });
    const nForm = Object.keys(form).length;
    ui.side.replaceChildren(...[sideHead('Anotaciones', 'note'),
      rows.length ? h('ul', { class: 'lp-anns' }, rows) : h('p', { class: 'lp-muted', text: 'Aún no hay anotaciones. Ve a «Editar» para resaltar, subrayar, dibujar, escribir o firmar.' }),
      nForm ? h('p', { class: 'lp-muted lp-small', text: `${nForm} campo${nForm === 1 ? '' : 's'} del formulario rellenado${nForm === 1 ? '' : 's'}.` }) : null,
      h('p', { class: 'lp-muted lp-small', text: dirty ? 'Hay cambios sin guardar: se conservan como borrador en este equipo hasta que guardes una copia.' : 'Sin cambios pendientes.' })].filter(Boolean));
  }

  // ----- Iris
  let irisSig = '';
  let quizSize = 5;
  let notesShown = '';
  let notesForAprende = false; // si «Aprende con Iris» se abrió para recibirlos
  const loadingAns = new Set();
  const timedOut = new Set();

  async function ensureUpload(force = false) {
    if (!doc || !canCall()) return;
    const sig = `${doc.id}|${plan.map(pageKey).join(',')}`;
    if (!force && upload.sig === sig && ['preparando', 'subiendo', 'listo', 'vacio'].includes(upload.state)) return;
    const my = openGen;
    upload = { sig, state: 'preparando', parts: 0, total: 0, recortado: false, chars: 0, progress: '' };
    renderIris();
    let pages;
    try {
      pages = await planTexts((a, b) => { if (upload.sig === sig) { upload.progress = `${a}/${b}`; renderIrisUpload(); } });
    } catch { return; }
    if (my !== openGen || upload.sig !== sig) return;
    const { parts, recortado, chars } = makeParts(pages);
    if (!parts.length) { upload.state = 'vacio'; renderIris(); return; }
    upload.state = 'subiendo';
    upload.total = parts.length;
    renderIrisUpload();
    try {
      for (let k = 0; k < parts.length; k++) {
        const p = parts[k];
        await call('subir_texto', { doc: doc.id, nombre: doc.nombre, paginas: plan.length, parte: k, total: parts.length, desde: p.desde, hasta: p.hasta, texto: p.texto, recortado });
        if (my !== openGen || upload.sig !== sig) return;
        upload.parts = k + 1;
        renderIrisUpload();
      }
      Object.assign(upload, { state: 'listo', recortado, chars });
    } catch (e) {
      Object.assign(upload, { state: 'error', error: e.message });
    }
    renderIris();
    sendBrief();
  }

  function uploadText() {
    switch (upload.state) {
      case 'preparando': return `Preparando el texto del PDF… ${upload.progress || ''}`;
      case 'subiendo': return `Pasando el texto a Iris… ${upload.parts}/${upload.total}`;
      case 'listo': return `Iris puede leer este PDF (${paginas(plan.length)}${upload.recortado ? ', recortado por ser muy largo' : ''}).`;
      case 'vacio': return 'Este PDF no tiene texto seleccionable (¿es un escaneo?). Iris no puede leerlo; «Explícame esto» tampoco funcionará.';
      case 'error': return `No se pudo pasar el texto a Iris: ${upload.error}`;
      default: return 'El texto del PDF se pasa a Iris al abrir este panel.';
    }
  }
  function renderIrisUpload() {
    if (ui.irisUpload) { ui.irisUpload.textContent = uploadText(); ui.irisUpload.dataset.state = upload.state; }
    for (const b of ui.side?.querySelectorAll('[data-needs-text]') || []) b.disabled = upload.state !== 'listo' || !canAsk();
  }
  function renderIrisSel() {
    if (!ui.irisSel) return;
    ui.irisSel.textContent = lastSel ? `«${clip(lastSel.text.replace(/\s+/g, ' '), 140)}» (pág. ${lastSel.page})` : 'Selecciona un fragmento del PDF y pulsa «Explícame esto».';
    if (ui.explainBtn) ui.explainBtn.disabled = !lastSel || !canAsk();
  }

  function myPedidos() {
    return (state?.pedidos || []).filter((p) => doc && p.doc === doc.id).sort((a, b) => b.creado_ms - a.creado_ms);
  }

  function renderIris(force = false) {
    if (panel !== 'iris' || !ui.side || !doc) return;
    const peds = myPedidos();
    const sig = JSON.stringify([peds.map((p) => [p.id, p.estado]), [...answers.keys()], [...timedOut], notesShown, canAsk(), upload.state === 'listo']);
    if (!force && sig === irisSig) { renderIrisUpload(); return; }
    irisSig = sig;
    for (const p of peds) if (p.estado === 'listo' && !answers.has(p.id) && !loadingAns.has(p.id)) void loadAnswer(p.id);
    const status = ui.irisStatus?.textContent || '';
    const kind = ui.irisStatus?.dataset.kind || 'info';
    ui.irisStatus = h('p', { class: 'lp-iris-status', role: 'status', 'aria-live': 'polite', dataset: { kind }, text: status });
    ui.irisUpload = h('p', { class: 'lp-muted lp-small lp-upload' });
    ui.irisSel = h('p', { class: 'lp-sel-prev lp-small' });
    ui.explainBtn = btn('Explícame esto', () => askExplain(), { icon: 'iris' });
    const sizeSel = h('select', { class: 'lp-select', 'aria-label': 'Número de preguntas', onchange: () => { quizSize = Number(sizeSel.value); } },
      QUIZ_SIZES.map((n) => h('option', { value: String(n), text: `${n} preguntas` })));
    sizeSel.value = String(quizSize);
    const kids = [
      sideHead('Iris', 'iris'),
      canAsk() ? null : h('p', { class: 'lp-warnbox', text: 'Esta versión de IRIS no deja que las apps escriban a Iris. Actualiza IRIS para usar estas funciones.' }),
      ui.irisUpload,
      h('div', { class: 'lp-iris-actions' }, [
        btn('Resúmelo', () => ask('resumen'), { icon: 'sum', class: 'lp-primary', 'data-needs-text': '' }),
        h('div', { class: 'lp-row' }, [sizeSel, btn('Hazme un quiz', () => ask('quiz', { cantidad: quizSize }), { icon: 'quiz', 'data-needs-text': '' })]),
        h('div', { class: 'lp-explain' }, [ui.irisSel, ui.explainBtn]),
      ]),
      ui.irisStatus,
      upload.state === 'error' ? btn('Reintentar', () => ensureUpload(true)) : null,
      notesShown ? notesBox(notesShown) : null,
      h('h3', { class: 'lp-h3', text: peds.length ? 'Respuestas' : '' }),
      h('ul', { class: 'lp-answers' }, peds.map((p) => answerItem(p))),
      h('p', { class: 'lp-muted lp-small', text: 'Iris lee el texto del PDF que se pasa desde aquí (no el archivo). Las respuestas se guardan en este equipo.' }),
    ];
    ui.side.replaceChildren(...kids.filter((k) => k != null && k !== false));
    renderIrisUpload();
    renderIrisSel();
  }

  function answerItem(p) {
    const full = answers.get(p.id);
    const del = ibtn('trash', 'Borrar esta respuesta', () => deletePedido(p.id));
    const head = h('div', { class: 'lp-ans-head' }, [h('strong', { text: TIPO_LABEL[p.tipo] || p.tipo }), h('span', { class: 'lp-muted lp-small', text: timeAgo(p.creado_ms) }), del]);
    if (p.estado !== 'listo') {
      const late = timedOut.has(p.id);
      return h('li', { class: 'lp-ans', dataset: { estado: 'esperando' } }, [head,
        h('p', { class: 'lp-muted', text: late ? 'Iris aún no ha respondido. Revisa el chat de Iris.' : 'Esperando a Iris…' }),
        late ? btn('Comprobar otra vez', () => { timedOut.delete(p.id); waits.set(p.id, { since: Date.now(), tipo: p.tipo }); schedulePoll(true); renderIris(true); }) : null]);
    }
    if (!full) return h('li', { class: 'lp-ans' }, [head, h('p', { class: 'lp-muted', text: 'Cargando…' })]);
    if (p.tipo === 'quiz') return h('li', { class: 'lp-ans', dataset: { tipo: 'quiz' } }, [head, quizBox(full)]);
    return h('li', { class: 'lp-ans', dataset: { tipo: p.tipo } }, [head,
      full.detalle ? h('blockquote', { class: 'lp-quote', text: clip(full.detalle, 200) }) : null,
      h('div', { class: 'lp-ans-text', text: full.texto || '' }),
      h('div', { class: 'lp-row' }, [btn('Copiar', async () => banner(await copyText(full.texto || '') ? 'Copiado.' : 'No se pudo copiar.', 'ok', 2500), { icon: 'copy' })]),
    ]);
  }

  function quizBox(full) {
    const qs = full.preguntas || [];
    const resp = quizAns.get(full.id) || [];
    const sc = quizScore(qs, resp);
    const box = h('div', { class: 'lp-quiz' }, [
      full.tema ? h('p', { class: 'lp-muted lp-small', text: `Tema: ${full.tema}` }) : null,
      h('ol', { class: 'lp-qs' }, qs.map((q, i) => {
        const r = resp[i];
        return h('li', { class: 'lp-q' }, [
          h('p', { class: 'lp-q-text', text: q.enunciado }),
          h('div', { class: 'lp-opts', role: 'group', 'aria-label': `Opciones de la pregunta ${i + 1}` }, q.opciones.map((o, k) => h('button', {
            type: 'button', class: 'lp-opt', disabled: r != null,
            dataset: { state: r == null ? '' : k === q.correcta ? 'ok' : k === r ? 'bad' : '' },
            onclick: () => { const arr = [...(quizAns.get(full.id) || [])]; arr[i] = k; quizAns.set(full.id, arr); irisSig = ''; renderIris(true); },
          }, [h('span', { class: 'lp-opt-l', text: 'ABCD'[k] }), h('span', { text: o })]))),
          r != null ? h('p', { class: `lp-small ${r === q.correcta ? 'lp-good' : 'lp-bad'}`, text: `${r === q.correcta ? '¡Bien!' : `Era «${q.opciones[q.correcta]}».`}${q.explicacion ? ` ${q.explicacion}` : ''}` }) : null,
        ]);
      })),
      h('p', { class: 'lp-score', text: sc.done ? `${sc.ok} de ${sc.done} bien${sc.done < sc.total ? ` (quedan ${sc.total - sc.done})` : ''}` : `${sc.total} preguntas` }),
      h('div', { class: 'lp-row lp-wrap' }, [
        sc.done ? btn('Repetir', () => { quizAns.delete(full.id); irisSig = ''; renderIris(true); }) : null,
        btn('Llevar a Aprende con Iris', () => toAprende(full), { icon: 'learn' }),
        btn('Descargar apuntes', () => download(`${copyName(doc?.nombre || full.nombre, 'apuntes').replace(/\.pdf$/, '')}.txt`, new TextEncoder().encode(buildNotes(full)), 'text/plain;charset=utf-8')),
      ]),
    ]);
    return box;
  }

  function buildNotes(full) {
    const resumen = myPedidos().filter((p) => p.tipo === 'resumen' && answers.get(p.id)?.texto).map((p) => answers.get(p.id).texto)[0] || '';
    return notesBlock({ nombre: doc?.nombre || full.nombre, resumen, preguntas: full.preguntas || [] });
  }

  function notesBox(text) {
    const ta = h('textarea', { class: 'lp-input lp-notes-box', readonly: true, rows: '6', 'aria-label': 'Apuntes para Aprende con Iris' });
    ta.value = text;
    return h('div', { class: 'lp-notes-wrap' }, [h('p', { class: 'lp-small', text: notesForAprende ? 'Apuntes para pegar en Aprende con Iris → «Desde mis apuntes»:' : 'Tus apuntes, para pegarlos donde quieras:' }), ta,
      h('div', { class: 'lp-row' }, [btn('Copiar', async () => { const ok = await copyText(text); irisStatus(ok ? 'Apuntes copiados.' : 'Selecciona el texto y cópialo con Ctrl+C.', ok ? 'ok' : 'info'); }, { icon: 'copy' }),
        btn('Ocultar', () => { notesShown = ''; renderIris(true); })])]);
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* sin permiso */ }
    try {
      const ta = h('textarea', { class: 'lp-offscreen' });
      ta.value = text;
      ui.root.append(ta);
      ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      return ok;
    } catch { return false; }
  }

  async function toAprende(full) {
    const notes = buildNotes(full);
    lastNotes = notes;
    const copied = await copyText(notes);
    let opened = false;
    if (typeof context.openApp === 'function') {
      try { await context.openApp(APRENDE_ID, { tab: 'aprender', tema: topicFromName(doc?.nombre || full.nombre, full.tema) }); opened = true; } catch { opened = false; }
    }
    notesShown = notes;
    notesForAprende = opened;
    irisStatus(opened
      ? (copied ? 'Abrí Aprende con Iris y copié tus apuntes: pégalos en «Desde mis apuntes».' : 'Abrí Aprende con Iris. Copia los apuntes de abajo y pégalos en «Desde mis apuntes».')
      : `Aprende con Iris es otra app y no está instalada. ${copied ? 'Copié tus apuntes; también están abajo' : 'Tus apuntes están abajo'} para copiarlos o descargarlos.`, opened ? 'ok' : 'info');
    renderIris(true);
  }

  async function loadAnswer(id) {
    loadingAns.add(id);
    try {
      const res = await call('ver_pedido', { pedido: id });
      if (res?.pedido && !disposed) { answers.set(id, res.pedido); renderIris(); }
    } catch { /* se reintenta en el siguiente sondeo */ } finally { loadingAns.delete(id); }
  }

  async function deletePedido(id) {
    try {
      const s = await call('borrar_pedido', { pedido: id });
      answers.delete(id); waits.delete(id); quizAns.delete(id); timedOut.delete(id);
      setState(s);
    } catch (e) { irisStatus(e.message, 'error'); }
  }

  /** Clic: askIris se llama YA, sin await antes (el gesto dura 3 s). */
  function ask(tipo, extra = {}) {
    if (!doc) return;
    if (!canAsk()) { irisStatus('Esta versión de IRIS no deja que las apps escriban a Iris.', 'error'); return; }
    if (tipo !== 'explicacion' && upload.state !== 'listo') { irisStatus('Espera a que el texto del PDF esté listo.', 'info'); return; }
    const pedido = newPedido();
    const req = buildAsk(tipo, { pedido, doc: doc.id, nombre: doc.nombre, paginas: plan.length, pagina: extra.pagina, seleccion: extra.seleccion, cantidad: extra.cantidad, recortado: upload.recortado });
    if (!req) { irisStatus('No se pudo preparar el mensaje para Iris.', 'error'); return; }
    let p;
    try { p = context.askIris({ text: req.text, data: req.data }); } catch (e) { const o = askErrorOutcome(e); irisStatus(o.text, o.kind); return; }
    irisStatus('Enviando a Iris…', 'info');
    const docId = doc.id;
    Promise.resolve(p).then(async (res) => {
      const o = askOutcome(res);
      irisStatus(o.text, o.kind);
      if (o.kind !== 'sent' || disposed) return;
      try {
        await call('nuevo_pedido', { pedido, tipo, doc: docId, detalle: tipo === 'explicacion' ? clip(String(extra.seleccion || ''), 300) : '', pagina: extra.pagina || 0 });
      } catch (e) { irisStatus(`Enviado, pero no se pudo apuntar el pedido: ${e.message}`, 'warn'); }
      waits.set(pedido, { since: Date.now(), tipo });
      await refreshState();
      schedulePoll();
    }, (e) => { const o = askErrorOutcome(e); irisStatus(o.text, o.kind); });
  }

  function askExplain() {
    hideSelbar();
    if (!lastSel) { irisStatus('Selecciona primero un fragmento del PDF.', 'info'); return; }
    if (panel !== 'iris') { panel = 'iris'; syncChrome(); renderSide(); requestAnimationFrame(onResize); void ensureUpload(); }
    ask('explicacion', { seleccion: lastSel.text, pagina: lastSel.page });
  }

  async function refreshState() {
    if (!canCall() || disposed) return;
    try { const s = await call('get_state', {}); if (!disposed) setState(s); } catch { /* sin conexión */ }
  }

  function schedulePoll(soon = false) {
    clearTimeout(pollTimer);
    pollTimer = null;
    if (disposed || !visible || !waits.size) return;
    pollTimer = setTimeout(async () => {
      pollTimer = null;
      await poll();
      schedulePoll();
    }, soon ? 300 : POLL_MS);
  }

  async function poll() {
    if (disposed || !canCall()) return;
    let s;
    try { s = await call('get_state', {}); } catch { return; }
    if (disposed) return;
    const listos = new Set((s.pedidos || []).filter((p) => p.estado === 'listo').map((p) => p.id));
    const ids = new Set((s.pedidos || []).map((p) => p.id));
    for (const [id, w] of [...waits]) {
      if (listos.has(id) || !ids.has(id)) waits.delete(id);
      else if (Date.now() - w.since > WAIT_MAX_MS) { waits.delete(id); timedOut.add(id); }
    }
    setState(s);
  }

  function resumeWaits() {
    const now = Date.now();
    for (const p of state?.pedidos || []) {
      if (p.estado === 'esperando' && now - p.creado_ms < WAIT_MAX_MS && !waits.has(p.id)) waits.set(p.id, { since: p.creado_ms, tipo: p.tipo });
    }
    schedulePoll(true);
  }

  // ------------------------------------------------------- teclado y soltar
  function onKey(e) {
    if (overlayKey && !ui.overlay.hidden) { overlayKey(e); return; }
    const inField = e.target.closest?.('input, textarea, select, [contenteditable]');
    const mod = e.ctrlKey || e.metaKey;
    if (e.key === 'Escape') { closePops(); hideSelbar(); if (!ui.overlay.hidden) closeOverlay(); return; }
    if (!doc) return;
    if (mod && e.key.toLowerCase() === 'f') { e.preventDefault(); togglePanel('buscar', 'buscar'); return; }
    if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); void onSaveCopy(); return; }
    if (inField) return;
    if (mod && !e.shiftKey && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); return; }
    if (mod && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) { e.preventDefault(); redo(); return; }
    if (mod && (e.key === '+' || e.key === '=')) { e.preventDefault(); setZoom(stepZoom(zoom, 1)); return; }
    if (mod && e.key === '-') { e.preventDefault(); setZoom(stepZoom(zoom, -1)); return; }
    if (mode !== 'organizar' && (e.key === 'ArrowRight' || e.key === 'ArrowLeft') && !e.target.closest?.('[role=tablist]')) {
      e.preventDefault();
      goTo(cur + (e.key === 'ArrowRight' ? 1 : -1));
    }
    if (mode === 'organizar' && (e.key === 'Delete')) { e.preventDefault(); orgDelete(); }
  }

  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
  function onDragOver(e) { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; ui.root.dataset.drag = 'true'; }
  function onDragLeave(e) { if (e.target === ui.root || !ui.root.contains(e.relatedTarget)) delete ui.root.dataset.drag; }
  async function onDrop(e) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    delete ui.root.dataset.drag;
    const f = [...e.dataTransfer.files].find((x) => /\.pdf$/i.test(x.name) || x.type === 'application/pdf');
    if (!f) { banner('Suelta un archivo PDF.', 'warn', 4000); return; }
    if (doc && mode === 'organizar' && !locked()) { await onMerge(f); return; }
    if (!(await leaveOk())) return;
    await openFile(f, null);
  }

  // ---------------------------------------------------------- navegar
  function applyNavigate(nav) {
    if (!nav || disposed || !ui.root) return false;
    if (nav.doc && (!doc || doc.id !== nav.doc)) {
      pendingNav = nav;
      renderEmpty();
      const r = state?.recientes?.find((x) => x.doc === nav.doc);
      if (r && !doc) banner(`Pulsa «${r.nombre}» en Recientes para seguir por la página ${r.pagina}.`, 'info', 8000);
    }
    if (nav.panel && doc) togglePanel(nav.panel, nav.panel);
    return true;
  }

  function onAbort() { controller.dispose(); }

  const controller = {
    mount(node) {
      if (disposed || root) return;
      root = node;
      root.append(build());
      applyTheme();
      visible = typeof context.isVisible === 'function' ? Boolean(context.isVisible()) : true;
      ro = new ResizeObserver(() => { if (!disposed) onResize(); });
      ro.observe(ui.pages);
      ui.pages.addEventListener('pointerup', () => setTimeout(() => { if (!disposed) onPagesPointerUp(); }, 0));
      ui.pages.addEventListener('keyup', (e) => { if (e.shiftKey) onPagesPointerUp(); });
      context.signal?.addEventListener?.('abort', onAbort, { once: true });
      syncChrome();
      renderEmpty();
      sendBrief();
      void loadState().then(() => { if (disposed) return; resumeWaits(); if (pendingNav) applyNavigate(pendingNav); });
    },
    navigate(payload) {
      if (disposed) return false;
      const nav = parseNavigate(payload);
      if (!nav) { if (ui.root) banner('No se pudo abrir ese lugar de la app.', 'error', 5000); return false; }
      if (!root || !state) { pendingNav = nav; return true; }
      return applyNavigate(nav);
    },
    refresh() {
      if (disposed) return Promise.resolve();
      applyTheme();
      return loadState();
    },
    setVisibility(v) {
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      if (visible) { applyTheme(); void refreshState(); schedulePoll(true); } else { clearTimeout(pollTimer); pollTimer = null; }
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      ui.dataTools?.dispose();
      ui.readingFocus?.dispose();
      releaseDownloads();
      visible = false;
      openGen += 1;
      closeDoc();
      clearTimeout(pollTimer); pollTimer = null;
      clearTimeout(progressTimer); progressTimer = null;
      clearTimeout(draftTimer); draftTimer = null;
      clearTimeout(bannerTimer); bannerTimer = null;
      if (scrollRaf) cancelAnimationFrame(scrollRaf);
      scrollRaf = 0;
      ro?.disconnect(); ro = null;
      context.signal?.removeEventListener?.('abort', onAbort);
      pendingNav = null;
      if (root) root.replaceChildren();
      root = null;
      for (const k of Object.keys(ui)) delete ui[k];
      state = null;
      waits.clear(); answers.clear(); texts.clear();
    },
    // Solo para pruebas locales (no forma parte del contrato de IRIS).
    _debug: {
      get renders() { return renders; },
      get sources() { return sources.map((x) => ({ name: x.name, pages: x.pdf?.numPages, bytes: x.bytes?.length })); },
      get doc() { return doc && { ...doc, handle: Boolean(doc.handle) }; },
      get plan() { return plan.map((p) => ({ ...p })); },
      get annots() { return JSON.parse(JSON.stringify(annots)); },
      get form() { return { ...form }; },
      get mode() { return mode; },
      get tool() { return tool; },
      get zoom() { return zoom; },
      get cur() { return cur; },
      get dirty() { return dirty; },
      get upload() { return { ...upload }; },
      get waits() { return [...waits.keys()]; },
      get rendered() { return rendered.size; },
      get search() { return { q: search.q, n: search.hits.length, idx: search.idx }; },
      get timers() { return { poll: Boolean(pollTimer), progress: Boolean(progressTimer), draft: Boolean(draftTimer) }; },
      get lastNotes() { return lastNotes; },
      get state() { return state; },
      openBytes: (bytes, name = 'prueba.pdf') => openBytes(bytes, { name }),
      exportBytes: () => exportWith(plan),
      exportPlan: (p) => exportWith(p),
      select: (text, page) => { lastSel = { text, page }; renderIrisSel(); },
      setTool: (t) => setTool(t),
      setMode: (m) => setMode(m),
      fromSelection: (t) => fromSelection(t),
      viewOf: (i) => views[i] && { state: views[i].state, w: views[i].el.offsetWidth, h: views[i].el.offsetHeight },
    },
  };
  return controller;
}
