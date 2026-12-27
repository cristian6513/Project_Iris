import { documentContents } from './contents.js';
import { createDataTools } from './data-tools.js';
/**
 * Lector de documentos — ventana principal (IRIS SDK 2). SOLO LECTURA.
 * Abre Word, Excel, PowerPoint, OpenDocument, RTF, TXT, CSV y Markdown con
 * lectores propios (sin bibliotecas de terceros ni red). Dibuja con
 * createElement/textContent; las imágenes del archivo van por URL blob:.
 * El archivo nunca sale del equipo: el backend guarda recientes (sin contenido),
 * ajustes y el texto que se pasa a Iris cuando se abre su panel.
 */
import {
  APRENDE_ID, QUIZ_SIZES, MAX_SELECCION, askOutcome, askErrorOutcome, baseName, briefText, buildAsk, clip,
  docDetail, docSections, findMatches, fold, formatBytes, formatLabel, makeParts, newPedido, notesBlock,
  quizScore, runsPlain, searchUnits, sectionCount, stepZoom, themeFromTokens, timeAgo, topicFromName,
  whereText, isPlainObject,
} from './model.js';
import { canPickNative, fingerprint, idbDel, idbSet, pickDoc, reopenHandle, EXTENSIONS } from './files.js';
import { icon } from './icons.js';
import { createReadingFocus } from './reading-focus.js';
import {
  h, createMediaUrls, renderBlock, renderSlide, mergeIndex, sheetHead, sheetRows, paintHits, clearHits, textRanges, canHighlight,
} from './render.js';

const POLL_MS = 2500;
const WAIT_MAX_MS = 10 * 60 * 1000;
const BLOCK_BATCH = 300;
const ROW_BATCH = 300;
const SLIDE_BATCH = 8;
const DOC_RE = /^[A-Za-z0-9_-]{1,64}$/;
const TIPO_LABEL = { resumen: 'Resumen', explicacion: 'Explicación', quiz: 'Quiz' };
const KIND_ICON = { texto: 'word', hoja: 'sheet', diapos: 'slides' };

function ibtn(name, label, onclick, extra = {}) {
  return h('button', { type: 'button', title: label, 'aria-label': label, onclick, ...extra, class: `ld-btn ld-ibtn ${extra.class || ''}`.trim() }, [icon(name)]);
}
function btn(label, onclick, extra = {}) {
  const kids = extra.icon ? [icon(extra.icon), h('span', { text: label })] : [label];
  const props = { type: 'button', onclick, ...extra, class: `ld-btn ${extra.class || ''}`.trim() };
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
    else if (k === 'panel' && ['iris', 'buscar', 'indice'].includes(v)) out.panel = v;
    else return null;
  }
  return out;
}

let parsersP = null;
const loadParsers = () => (parsersP ||= import('./formats/detect.js').catch((e) => { parsersP = null; throw e; }));

export function createApp(context = {}) {
  let root = null;
  let disposed = false;
  let visible = true;
  let state = null;          // estado público del backend
  let doc = null;            // {id, nombre, formato, tipo, tamano, handle}
  let model = null;          // documento analizado (modelo neutro)
  let urls = null;           // URL blob de imágenes
  let activeSheet = 0;
  let units = null;          // caché de searchUnits
  let shown = 0;             // unidades dibujadas (bloques, filas de la hoja activa o diapositivas)
  let cur = 0;               // unidad actual
  let zoom = 1;
  let papel = false;         // papel oscuro
  let letra = 'normal';
  let panel = null;          // null | iris | buscar
  let lastSel = null;        // {text, donde}
  let search = { q: '', hits: [], idx: -1 };
  let upload = { sig: '', state: 'none', parts: 0, total: 0, recortado: false, chars: 0 };
  const waits = new Map();   // pedido → {since, tipo}
  const answers = new Map(); // pedido → pedido completo
  const quizAns = new Map(); // pedido → [respuesta]
  let pollTimer = null;
  let progressTimer = null;
  let scrollRaf = 0;
  let io = null;
  let openGen = 0;
  let pendingNav = null;
  let lastNotes = '';
  let renders = 0;
  const ui = {};

  const canCall = () => typeof context.call === 'function';
  const canAsk = () => typeof context.askIris === 'function';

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
    ui.file = h('input', { type: 'file', accept: EXTENSIONS.join(','), class: 'ld-file', tabindex: '-1', 'aria-hidden': 'true' });
    ui.bannerText = h('span', { class: 'ld-banner-text' });
    ui.banner = h('div', { class: 'ld-banner', role: 'status', 'aria-live': 'polite', hidden: true }, [
      ui.bannerText, ibtn('close', 'Cerrar aviso', () => banner(''), { class: 'ld-banner-x' }),
    ]);
    ui.docName = h('span', { class: 'ld-docname' });
    ui.kind = h('span', { class: 'ld-kind' });
    ui.posLabel = h('span', { class: 'ld-pos ld-muted' });
    ui.prevBtn = ibtn('prev', 'Anterior', () => step(-1));
    ui.nextBtn = ibtn('next', 'Siguiente', () => step(1));
    ui.zoomLabel = h('span', { class: 'ld-zoom', text: '100 %' });
    ui.nav = h('div', { class: 'ld-nav' }, [
      ui.prevBtn, ui.posLabel, ui.nextBtn, h('span', { class: 'ld-sep' }),
      ibtn('minus', 'Alejar (Ctrl+−)', () => setZoom(stepZoom(zoom, -1))), ui.zoomLabel, ibtn('plus', 'Acercar (Ctrl++)', () => setZoom(stepZoom(zoom, 1))),
    ]);
    ui.letraBtn = ibtn('letra', 'Letra grande', () => setLetra(letra === 'grande' ? 'normal' : 'grande'), { 'aria-pressed': 'false' });
    ui.papelBtn = ibtn('moon', 'Papel oscuro', () => setPapel(!papel), { 'aria-pressed': 'false' });
    ui.indexBtn = btn('Índice', () => togglePanel('indice'), { 'aria-pressed': 'false' });
    ui.searchBtn = ibtn('search', 'Buscar (Ctrl+F)', () => togglePanel('buscar'), { 'aria-pressed': 'false' });
    ui.irisBtn = btn('Iris', () => togglePanel('iris'), { icon: 'iris', class: 'ld-iris-btn', 'aria-pressed': 'false' });
    ui.top = h('header', { class: 'ld-top' }, [
      h('div', { class: 'ld-brand' }, [icon('logo', 'ld-ic ld-logo'), h('h1', { text: 'Lector de documentos' })]),
      btn('Abrir', () => onOpen(), { icon: 'open' }),
      h('div', { class: 'ld-title' }, [ui.kind, ui.docName]),
      ui.nav,
      h('div', { class: 'ld-top-end' }, [ui.letraBtn, ui.papelBtn, ui.indexBtn, ui.searchBtn, ui.irisBtn]),
    ]);
    ui.tabs = h('div', { class: 'ld-sheettabs', role: 'tablist', 'aria-label': 'Hojas', hidden: true });
    ui.slist = h('nav', { class: 'ld-slist', 'aria-label': 'Diapositivas', hidden: true });
    ui.paper = h('div', { class: 'ld-paper' });
    ui.view = h('div', { class: 'ld-view', tabindex: '0', 'aria-label': 'Documento', onscroll: onScroll }, [ui.paper]);
    ui.selbar = h('div', { class: 'ld-selbar', hidden: true, role: 'toolbar', 'aria-label': 'Texto seleccionado' }, [
      btn('Explícame esto', () => askExplain(), { icon: 'iris', class: 'ld-primary' }),
      btn('Copiar', async () => { const ok = await copyText(lastSel?.text || ''); hideSelbar(); banner(ok ? 'Copiado.' : 'No se pudo copiar.', ok ? 'ok' : 'warn', 2500); }, { icon: 'copy' }),
    ]);
    ui.side = h('aside', { class: 'ld-side', hidden: true });
    ui.empty = h('div', { class: 'ld-empty' });
    ui.center = h('div', { class: 'ld-center' }, [ui.tabs, ui.view, ui.selbar]);
    ui.body = h('div', { class: 'ld-body', hidden: true }, [ui.slist, ui.center, ui.side]);
    ui.root = h('div', {
      class: 'ld-root', dataset: { theme: 'dark', hasdoc: 'false', papel: 'claro', letra: 'normal', tipo: '' },
      ondragover: onDragOver, ondragleave: onDragLeave, ondrop: onDrop, onkeydown: onKey,
    }, [ui.top, ui.banner, ui.empty, ui.body, ui.file]);
    ui.readingFocus = createReadingFocus(ui.root, { prefix: 'ld', target: ui.view, onEnter: () => { hideSelbar(); } });
    ui.dataTools = createDataTools({ context, app: 'lector-documentos', beforeBackup: async () => { clearTimeout(progressTimer); progressTimer = null; await saveProgress(); },
      beforeRestore: async () => { openGen++; clearTimeout(progressTimer); progressTimer = null; closeDoc(); waits.clear(); answers.clear(); clearTimeout(pollTimer); pollTimer = null; },
      afterRestore: async () => { await loadState(); syncChrome(); renderEmpty(); }, });
    ui.top.append(ui.dataTools.element);
    return ui.root;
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
      papel = Boolean(s.ajustes.papel_oscuro);
      letra = s.ajustes.letra === 'grande' ? 'grande' : 'normal';
      syncChrome();
    }
    if (!doc) renderEmpty();
    renderIris();
  }

  async function saveAjustes(cambios) {
    if (!canCall()) return;
    try { await call('ajustes', { cambios }); } catch { /* no es grave */ }
  }

  function total() {
    if (!model) return 0;
    if (model.tipo === 'hoja') return model.hojas[activeSheet]?.nrows || 0;
    if (model.tipo === 'diapos') return model.diapos.length;
    return model.blocks.length;
  }

  function posText() {
    if (!model) return '';
    if (model.tipo === 'diapos') return `${Math.min(cur + 1, total())} / ${total()}`;
    if (model.tipo === 'hoja') return `Hoja ${activeSheet + 1} de ${model.hojas.length}`;
    const n = total();
    return n ? `${Math.min(100, Math.round(((cur + 1) / n) * 100))} %` : '';
  }

  function syncChrome() {
    if (!ui.root) return;
    ui.root.dataset.hasdoc = String(Boolean(model));
    ui.root.dataset.papel = papel ? 'oscuro' : 'claro';
    ui.root.dataset.letra = letra;
    ui.root.dataset.panel = panel || '';
    ui.root.dataset.tipo = model?.tipo || '';
    ui.root.style.setProperty('--ld-z', String(zoom));
    ui.papelBtn.setAttribute('aria-pressed', String(papel));
    ui.letraBtn.setAttribute('aria-pressed', String(letra === 'grande'));
    ui.indexBtn.disabled = !doc;
    ui.indexBtn.setAttribute('aria-pressed', String(panel === 'indice'));
    ui.searchBtn.setAttribute('aria-pressed', String(panel === 'buscar'));
    ui.irisBtn.setAttribute('aria-pressed', String(panel === 'iris'));
    ui.zoomLabel.textContent = `${Math.round(zoom * 100)} %`;
    ui.empty.hidden = Boolean(model);
    ui.body.hidden = !model;
    ui.side.hidden = !panel || !model;
    ui.docName.textContent = doc ? doc.nombre : '';
    ui.docName.title = doc ? doc.nombre : '';
    ui.kind.replaceChildren(...(doc ? [icon(KIND_ICON[doc.tipo] || 'file'), h('span', { text: formatLabel(doc.formato) })] : []));
    ui.kind.hidden = !doc;
    ui.posLabel.textContent = posText();
    const stepable = model && model.tipo !== 'texto';
    ui.prevBtn.hidden = ui.nextBtn.hidden = !stepable;
    ui.prevBtn.setAttribute('aria-label', model?.tipo === 'hoja' ? 'Hoja anterior' : 'Diapositiva anterior');
    ui.nextBtn.setAttribute('aria-label', model?.tipo === 'hoja' ? 'Hoja siguiente' : 'Diapositiva siguiente');
    ui.prevBtn.title = ui.prevBtn.getAttribute('aria-label');
    ui.nextBtn.title = ui.nextBtn.getAttribute('aria-label');
    for (const b of ui.nav.querySelectorAll('button')) b.disabled = !model;
    for (const b of [ui.searchBtn, ui.irisBtn, ui.letraBtn, ui.papelBtn]) b.disabled = !model;
    ui.slist.hidden = model?.tipo !== 'diapos';
    ui.tabs.hidden = model?.tipo !== 'hoja';
  }

  // ------------------------------------------------------- pantalla vacía
  function renderEmpty() {
    if (!ui.empty || model) return;
    const rec = state?.recientes || [];
    const chips = [['word', 'Word (.docx)'], ['sheet', 'Excel (.xlsx)'], ['slides', 'PowerPoint (.pptx)'], ['file', 'OpenDocument (.odt, .ods, .odp)'], ['text', 'RTF, TXT, CSV, Markdown']];
    const kids = [
      h('div', { class: 'ld-drop' }, [
        icon('logo', 'ld-ic ld-drop-ic'),
        h('h2', { text: 'Abre un documento para leerlo y estudiarlo con Iris' }),
        h('p', { class: 'ld-muted', text: 'Pulsa «Abrir documento» o arrastra el archivo aquí. Solo se lee: el archivo no se modifica ni sale de tu equipo.' }),
        h('ul', { class: 'ld-chips', 'aria-label': 'Formatos compatibles' }, chips.map(([ic, t]) => h('li', { class: 'ld-chip' }, [icon(ic), h('span', { text: t })]))),
        h('div', { class: 'ld-row ld-center-row' }, [
          btn('Abrir documento', () => onOpen(), { icon: 'open', class: 'ld-primary ld-big' }),
          btn('Probar con un ejemplo', () => onSample(), { icon: 'sample', class: 'ld-big' }),
        ]),
        h('p', { class: 'ld-note', text: 'Los formatos antiguos (.doc, .xls, .ppt de Office 97-2003) no se abren: guárdalos antes como .docx, .xlsx o .pptx.' }),
      ]),
    ];
    if (rec.length) {
      kids.push(h('section', { class: 'ld-recents', 'aria-label': 'Recientes' }, [
        h('div', { class: 'ld-row ld-between' }, [h('h3', { text: 'Recientes' }), btn('Vaciar lista', () => forgetDoc(''), { class: 'ld-link' })]),
        h('ul', { class: 'ld-reclist' }, rec.map((r) => h('li', { class: 'ld-rec', dataset: { doc: r.doc, target: String(pendingNav?.doc === r.doc) } }, [
          h('button', { type: 'button', class: 'ld-rec-main', onclick: () => onRecent(r) }, [
            icon(KIND_ICON[r.tipo] || 'file'),
            h('span', { class: 'ld-rec-text' }, [
              h('span', { class: 'ld-rec-name', text: r.nombre }),
              h('span', { class: 'ld-muted', text: [formatLabel(r.formato), whereText(r), formatBytes(r.tamano), timeAgo(r.abierto_ms)].filter(Boolean).join(' · ') }),
            ]),
          ]),
          ibtn('close', `Quitar «${r.nombre}» de recientes`, () => forgetDoc(r.doc), { class: 'ld-rec-x' }),
        ]))),
        h('p', { class: 'ld-muted ld-small', text: canPickNative()
          ? 'Al elegir un reciente se vuelve a abrir el archivo (si el sistema lo permite) o se te pide elegirlo otra vez.'
          : 'Por seguridad, al elegir un reciente tendrás que volver a elegir el archivo; se abrirá donde lo dejaste.' }),
      ]));
    }
    ui.empty.replaceChildren(...kids);
  }

  async function forgetDoc(id) {
    if (id === '' && !(await confirmDlg({ title: 'Vaciar recientes', message: 'Se olvidarán todos los documentos recientes y el texto que pasaste a Iris. Tus archivos no se tocan.', confirmLabel: 'Vaciar' }))) return;
    try {
      const s = await call('olvidar_documento', { doc: id });
      await idbDel('handles', id || null);
      setState(s);
    } catch (e) { banner(e.message, 'error'); }
  }

  async function onRecent(r) {
    let got = canPickNative() ? await reopenHandle(r.doc) : null;
    if (!got) {
      banner(`Elige otra vez «${r.nombre}».`, 'info');
      got = await pickDoc(ui.file);
    }
    if (got) await openFile(got.file, got.handle);
  }

  // --------------------------------------------------------------- abrir
  async function onOpen() {
    const got = await pickDoc(ui.file);
    if (got) await openFile(got.file, got.handle);
  }

  async function onSample() {
    try {
      const { sample, SAMPLE_NAME } = await import('./sample.js');
      await openBytes(sample(), { name: SAMPLE_NAME, handle: null });
    } catch (e) { banner(`No se pudo crear el ejemplo: ${e.message}`, 'error'); }
  }

  async function openFile(file, handle) {
    if (!file) return false;
    if (file.size > 100 * 1024 * 1024) { banner(`«${baseName(file.name)}» pasa de 100 MB: es demasiado grande para abrirlo aquí.`, 'error'); return false; }
    let bytes;
    try { bytes = new Uint8Array(await file.arrayBuffer()); } catch { banner('No se pudo leer el archivo.', 'error'); return false; }
    return openBytes(bytes, { name: file.name, handle });
  }

  async function openBytes(bytes, { name, handle = null }) {
    const my = ++openGen;
    const nombre = baseName(name);
    banner(`Abriendo «${nombre}»…`, 'info');
    let parsed;
    try {
      const { openDocument } = await loadParsers();
      parsed = await openDocument(bytes, nombre);
    } catch (e) {
      if (my !== openGen || disposed) return false;
      const kind = e?.code === 'legacy' || e?.code === 'cifrado' ? 'warn' : 'error';
      const msg = e?.code ? e.message : `No se pudo abrir «${nombre}»: ${clip(e?.message || String(e), 140)}`;
      banner(`«${clip(nombre, 60)}»: ${msg}`, kind);
      return false;
    }
    const id = await fingerprint(bytes);
    if (my !== openGen || disposed) return false;
    // Primero el backend (recientes, posición): así el documento anterior sigue entero mientras tanto.
    let start = null;
    let fresh = null;
    if (canCall()) {
      try {
        fresh = await call('abrir_documento', { doc: id, nombre, formato: parsed.formato, tipo: parsed.tipo, secciones: sectionCount(parsed), tamano: bytes.length });
        if (fresh?.documento) start = fresh.documento;
      } catch { /* sin backend: seguimos */ }
    }
    if (my !== openGen || disposed) return false;
    closeDoc();
    model = parsed;
    doc = { id, nombre, formato: parsed.formato, tipo: parsed.tipo, tamano: bytes.length, handle };
    urls = createMediaUrls(parsed.media);
    activeSheet = Math.max(0, parsed.tipo === 'hoja' ? parsed.hojas.findIndex((x) => !x.oculta) : 0);
    upload = { sig: '', state: 'none', parts: 0, total: 0, recortado: false, chars: 0 };
    search = { q: '', hits: [], idx: -1 };
    units = null;
    lastSel = null;
    if (fresh) setState(fresh);
    if (handle) void idbSet('handles', id, handle);
    if (start?.zoom) zoom = Math.min(3, Math.max(0.5, Number(start.zoom) || 1));
    let unit = 0;
    if (start && model.tipo === 'hoja') {
      const byName = model.hojas.findIndex((x) => x.nombre === start.hoja);
      if (byName >= 0) activeSheet = byName;
      else if (start.posicion > 0 && start.posicion < model.hojas.length) activeSheet = start.posicion;
    } else if (start && model.tipo === 'diapos') unit = Math.min(model.diapos.length - 1, start.posicion || 0);
    else if (start) unit = Math.min(model.blocks.length - 1, Math.round(((start.posicion || 0) / 1000) * model.blocks.length));
    syncChrome();
    renderDoc();
    if (unit > 0) goTo(unit, false);
    const warn = [...(model.avisos || [])];
    banner(warn.length ? warn.join(' ') : (unit > 0 ? `Seguimos donde lo dejaste (${posText()}).` : ''), warn.length ? 'warn' : 'ok', warn.length ? 0 : 4000);
    sendBrief();
    if (panel === 'iris') { renderSide(); void ensureUpload(); } else if (panel) renderSide();
    ui.view.focus({ preventScroll: true });
    return true;
  }

  function closeDoc() {
    ui.readingFocus?.set(false);
    // lo pendiente de este documento se guarda antes de cambiar de documento
    if (progressTimer) { clearTimeout(progressTimer); progressTimer = null; void saveProgress(); }
    io?.disconnect(); io = null;
    clearHits(ui.paper);
    urls?.revoke(); urls = null;
    model = null;
    doc = null;
    shown = 0; cur = 0;
    ui.paper?.replaceChildren();
    ui.tabs?.replaceChildren();
    ui.slist?.replaceChildren();
    hideSelbar();
    // lo del panel de Iris era del documento anterior
    notesShown = '';
    if (ui.irisStatus) { ui.irisStatus.textContent = ''; ui.irisStatus.dataset.kind = 'info'; }
  }

  // ------------------------------------------------------------ dibujo
  function renderDoc() {
    io?.disconnect();
    io = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) renderMore(); }, { root: ui.view, rootMargin: '600px' });
    shown = 0; cur = 0;
    ui.view.scrollTop = 0;
    ui.paper.className = `ld-paper ld-paper-${model.tipo}`;
    if (model.tipo === 'hoja') {
      renderTabs();
      const sh = model.hojas[activeSheet];
      ui.sheetIdx = mergeIndex(sh?.merges);
      ui.tbody = h('tbody');
      const notes = [];
      if (sh?.recortada) notes.push(h('p', { class: 'ld-sheetnote', text: 'Hoja muy grande: solo se muestran las primeras filas y columnas.' }));
      ui.paper.replaceChildren(...notes, sh && sh.nrows ? h('div', { class: 'ld-gridwrap' }, [h('table', { class: 'ld-grid', 'aria-label': `Hoja ${sh.nombre}` }, [sheetHead(sh), ui.tbody])])
        : h('p', { class: 'ld-muted ld-pad', text: 'Esta hoja está vacía.' }));
    } else if (model.tipo === 'diapos') {
      renderSlideList();
      ui.paper.replaceChildren();
      if (!model.diapos.length) ui.paper.append(h('p', { class: 'ld-muted ld-pad', text: 'Esta presentación no tiene diapositivas.' }));
    } else {
      ui.paper.replaceChildren();
      if (!model.blocks.length) ui.paper.append(h('p', { class: 'ld-muted ld-pad', text: 'Este documento no tiene texto.' }));
    }
    ui.more = h('div', { class: 'ld-more', hidden: true }, [btn('Mostrar más', () => renderMore())]);
    ui.paper.append(ui.more);
    renderMore();
    syncChrome();
  }

  function renderMore() {
    if (!model || !ui.more) return;
    const n = total();
    if (shown >= n) { ui.more.hidden = true; return; }
    let to;
    if (model.tipo === 'hoja') {
      to = Math.min(n, shown + ROW_BATCH);
      ui.tbody.append(...sheetRows(model.hojas[activeSheet], shown, to, ui.sheetIdx));
    } else if (model.tipo === 'diapos') {
      to = Math.min(n, shown + SLIDE_BATCH);
      const frag = [];
      for (let i = shown; i < to; i++) frag.push(renderSlide(model.diapos[i], i, { urls }));
      ui.more.before(...frag);
    } else {
      to = Math.min(n, shown + BLOCK_BATCH);
      const frag = [];
      for (let i = shown; i < to; i++) {
        const node = renderBlock(model.blocks[i], { urls });
        node.dataset.unit = String(i);
        frag.push(node);
      }
      ui.more.before(...frag);
    }
    shown = to;
    renders += 1;
    ui.more.hidden = shown >= n;
    io?.disconnect();
    if (!ui.more.hidden) io?.observe(ui.more);
    if (search.q) paintSearch(false);
  }

  function ensureUnit(i) { while (model && shown <= i && shown < total()) renderMore(); }

  function unitEl(i) { return ui.paper?.querySelector(`[data-unit="${i}"]`) || null; }

  function goTo(i, smooth = false) {
    if (!model) return;
    const n = total();
    if (!n) return;
    i = Math.max(0, Math.min(n - 1, i | 0));
    ensureUnit(i);
    const el = unitEl(i);
    if (el) {
      const top = el.getBoundingClientRect().top - ui.view.getBoundingClientRect().top + ui.view.scrollTop - 12;
      ui.view.scrollTo({ top: Math.max(0, top), behavior: smooth ? 'smooth' : 'auto' });
    }
    setCur(i);
  }

  function step(d) {
    if (!model) return;
    if (model.tipo === 'hoja') { const k = activeSheet + d; if (k >= 0 && k < model.hojas.length) switchSheet(k); return; }
    goTo(cur + d, true);
  }

  function setCur(i) {
    if (i === cur && ui.posLabel.textContent) return;
    cur = i;
    ui.posLabel.textContent = posText();
    if (model?.tipo === 'diapos') {
      for (const b of ui.slist.querySelectorAll('[aria-current]')) b.removeAttribute('aria-current');
      const b = ui.slist.querySelector(`[data-i="${i}"]`);
      if (b) { b.setAttribute('aria-current', 'true'); b.scrollIntoView?.({ block: 'nearest' }); }
    }
    scheduleProgress();
    sendBrief();
  }

  function onScroll() {
    if (scrollRaf || !model) return;
    scrollRaf = requestAnimationFrame(() => {
      scrollRaf = 0;
      if (!model || !ui.view) return;
      hideSelbar();
      const els = ui.paper.querySelectorAll('[data-unit]');
      if (!els.length) return;
      const top = ui.view.getBoundingClientRect().top + 24;
      let lo = 0, hi = els.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (els[mid].getBoundingClientRect().bottom < top) lo = mid + 1; else hi = mid;
      }
      let i = Number(els[lo].dataset.unit) || 0;
      // Al final del todo la última unidad no puede subir arriba: cuenta como «leída».
      const v = ui.view;
      if (shown >= total() && v.scrollTop > 0 && v.scrollTop + v.clientHeight >= v.scrollHeight - 2) {
        i = Math.max(i, Number(els[els.length - 1].dataset.unit) || 0);
      }
      if (model.tipo !== 'hoja') setCur(i);
    });
  }

  function renderTabs() {
    ui.tabs.replaceChildren(...model.hojas.map((sh, k) => h('button', {
      type: 'button', role: 'tab', class: 'ld-sheettab', 'aria-selected': String(k === activeSheet), dataset: { i: String(k), oculta: String(Boolean(sh.oculta)) },
      title: sh.oculta ? `${sh.nombre} (oculta)` : sh.nombre, onclick: () => switchSheet(k),
    }, [h('span', { text: clip(sh.nombre || `Hoja ${k + 1}`, 30) }), sh.oculta ? h('span', { class: 'ld-tag', text: 'oculta' }) : null])));
  }

  function switchSheet(k) {
    if (!model || model.tipo !== 'hoja' || k === activeSheet || !model.hojas[k]) return;
    activeSheet = k;
    hideSelbar();
    renderDoc();
    scheduleProgress();
    sendBrief();
    if (panel === 'iris') void ensureUpload();
    if (panel === 'indice') renderContents();
  }

  function renderSlideList() {
    ui.slist.replaceChildren(h('h2', { class: 'ld-slist-h', text: 'Diapositivas' }), h('ol', {}, model.diapos.map((s, i) => h('li', {}, [h('button', {
      type: 'button', class: 'ld-sbtn', dataset: { i: String(i), oculta: String(Boolean(s.oculta)) }, 'aria-current': i === 0 ? 'true' : null, onclick: () => goTo(i, true),
    }, [h('span', { class: 'ld-sbtn-n', text: String(i + 1) }), h('span', { class: 'ld-sbtn-t', text: clip(s.titulo || '(sin título)', 60) })])]))));
  }

  // --------------------------------------------------------- progreso / brief
  function scheduleProgress() {
    if (!doc || !canCall()) return;
    clearTimeout(progressTimer);
    progressTimer = setTimeout(() => { progressTimer = null; void saveProgress(); }, 1500);
  }
  async function saveProgress() {
    if (!doc || !model || !canCall()) return;
    const n = total();
    const posicion = model.tipo === 'texto' ? (n ? Math.round((cur / n) * 1000) : 0) : model.tipo === 'diapos' ? cur : activeSheet;
    const hoja = model.tipo === 'hoja' ? clip(model.hojas[activeSheet]?.nombre || '', 80) : '';
    try { await call('guardar_progreso', { doc: doc.id, posicion, hoja, zoom }); } catch { /* no es grave */ }
  }
  function sendBrief() {
    if (typeof context.setBrief !== 'function') return;
    try {
      const n = total();
      context.setBrief(briefText(doc && model ? {
        nombre: doc.nombre, formato: doc.formato, tipo: doc.tipo, secciones: sectionCount(model),
        posicion: model.tipo === 'texto' ? (n ? Math.round((cur / n) * 1000) : 0) : model.tipo === 'diapos' ? cur : activeSheet,
        hoja: model.tipo === 'hoja' ? model.hojas[activeSheet]?.nombre || '' : '', texto: upload.state === 'listo',
      } : null));
    } catch { /* opcional */ }
  }

  function setZoom(z) {
    zoom = Math.min(3, Math.max(0.5, z));
    syncChrome();
    if (model?.tipo !== 'hoja') goTo(cur);
    scheduleProgress();
  }
  function setPapel(v) { papel = v; syncChrome(); void saveAjustes({ papel_oscuro: v }); }
  function setLetra(v) { letra = v; syncChrome(); void saveAjustes({ letra: v }); if (model?.tipo === 'texto') goTo(cur); }

  // ------------------------------------------------------------ selección
  function whereOf(node) {
    const el = node?.nodeType === 1 ? node : node?.parentElement;
    const u = el?.closest?.('[data-unit]');
    if (!u || !model) return '';
    const i = Number(u.dataset.unit) || 0;
    if (model.tipo === 'diapos') return `diapositiva ${i + 1}`;
    if (model.tipo === 'hoja') return `hoja «${clip(model.hojas[activeSheet]?.nombre || '', 30)}», fila ${i + 1}`;
    for (let k = i; k >= 0; k--) {
      const b = model.blocks[k];
      if (b?.t === 'p' && b.lvl) { const t = runsPlain(b.runs).trim(); if (t) return `apartado «${clip(t, 40)}»`; }
    }
    return '';
  }

  function onViewPointerUp() {
    const sel = globalThis.getSelection?.();
    if (!sel || sel.isCollapsed || !sel.rangeCount) { hideSelbar(); return; }
    const range = sel.getRangeAt(0);
    if (!ui.paper.contains(range.commonAncestorContainer)) { hideSelbar(); return; }
    const text = sel.toString().replace(/\u00a0/g, ' ').trim();
    if (text.length < 2) { hideSelbar(); return; }
    lastSel = { text: clip(text, MAX_SELECCION), donde: whereOf(range.startContainer) };
    renderIrisSel();
    const r = range.getBoundingClientRect();
    const c = ui.center.getBoundingClientRect();
    ui.selbar.hidden = false;
    const w = ui.selbar.offsetWidth || 240;
    ui.selbar.style.left = `${Math.max(8, Math.min(c.width - w - 8, r.left - c.left + r.width / 2 - w / 2))}px`;
    ui.selbar.style.top = `${Math.max(8, r.top - c.top - 48 < 8 ? r.bottom - c.top + 8 : r.top - c.top - 48)}px`;
  }
  function hideSelbar() { if (ui.selbar) ui.selbar.hidden = true; }

  // ------------------------------------------------------------ paneles
  function togglePanel(p, force) {
    if (!model) return;
    panel = force || panel !== p ? p : null;
    syncChrome();
    renderSide();
    if (panel === 'iris') void ensureUpload();
    if (panel === 'buscar') ui.searchIn?.focus();
    if (panel !== 'buscar' && search.q) { clearHits(ui.paper); search = { q: '', hits: [], idx: -1 }; }
  }

  function renderSide() {
    if (!ui.side) return;
    irisSig = '';
    if (panel === 'indice') renderContents();
    else if (panel === 'buscar') renderSearchPanel();
    else if (panel === 'iris') renderIris(true);
    else ui.side.replaceChildren();
  }

  function sideHead(title, ic) {
    return h('div', { class: 'ld-side-head' }, [icon(ic), h('h2', { text: title }), ibtn('close', 'Cerrar panel', () => togglePanel(panel))]);
  }

  // ----- búsqueda

  function renderContents() {
    const entries = documentContents(model);
    const list = h('nav', { class: 'ld-contents', 'aria-label': 'Índice del documento' });
    for (const item of entries.slice(0, 1000)) {
      list.append(btn(item.label + (item.hidden ? ' · oculta' : ''), () => {
        if (model?.tipo === 'hoja') switchSheet(item.index); else goTo(item.index, true);
      }, { class: 'ld-index-item', style: `padding-left:${10 + (item.level - 1) * 12}px` }));
    }
    ui.side.replaceChildren(sideHead('Índice', 'word'),
      h('p', { class: 'ld-muted ld-pad', text: entries.length ? `${entries.length} secciones${entries.length > 1000 ? ' · se muestran las primeras 1000' : ''}` : 'Este archivo no tiene títulos. Puedes navegar con las flechas o buscar texto.' }), list);
  }

  function renderSearchPanel() {
    ui.searchIn = h('input', { type: 'search', class: 'ld-input', placeholder: 'Buscar en el documento', 'aria-label': 'Buscar en el documento', value: search.q });
    ui.searchIn.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const q = ui.searchIn.value.trim();
      if (q === search.q && search.hits.length) gotoHit((search.idx + (e.shiftKey ? -1 : 1) + search.hits.length) % search.hits.length);
      else runSearch(q);
    });
    ui.searchStatus = h('p', { class: 'ld-muted ld-small', role: 'status' });
    ui.searchList = h('ol', { class: 'ld-hits' });
    ui.side.replaceChildren(sideHead('Buscar', 'search'), h('div', { class: 'ld-row' }, [ui.searchIn, btn('Buscar', () => runSearch(ui.searchIn.value.trim()))]), ui.searchStatus, ui.searchList);
    renderHits();
  }

  function runSearch(q) {
    search = { q, hits: [], idx: -1 };
    clearHits(ui.paper);
    if (fold(q).length < 2) { if (ui.searchStatus) ui.searchStatus.textContent = 'Escribe al menos 2 letras.'; renderHits(); return; }
    units ||= searchUnits(model);
    search.hits = findMatches(units, q, 300);
    renderHits();
    if (search.hits.length) {
      const k = model.tipo === 'hoja' ? Math.max(0, search.hits.findIndex((x) => x.sheet === activeSheet)) : 0;
      gotoHit(k);
    }
  }

  function hitLabel(hit) {
    if (model.tipo === 'hoja') return `${clip(model.hojas[hit.sheet]?.nombre || '', 14)} · fila ${hit.unit + 1}`;
    if (model.tipo === 'diapos') return `Diap. ${hit.unit + 1}`;
    return `${Math.max(1, Math.round(((hit.unit + 1) / Math.max(1, model.blocks.length)) * 100))} %`;
  }

  function renderHits() {
    if (!ui.searchList) return;
    const n = search.hits.length;
    if (ui.searchStatus && search.q && fold(search.q).length >= 2) {
      ui.searchStatus.textContent = n ? `${n >= 300 ? 'Más de 300' : n} resultado${n === 1 ? '' : 's'}. Intro: siguiente · Mayús+Intro: anterior.` : 'Sin resultados.';
    }
    ui.searchList.replaceChildren(...search.hits.map((hit, k) => h('li', {}, [h('button', {
      type: 'button', class: 'ld-hit-btn', 'aria-current': k === search.idx ? 'true' : null, onclick: () => gotoHit(k),
    }, [h('span', { class: 'ld-hit-where', text: hitLabel(hit) }), h('span', {}, [hit.before, h('mark', { text: hit.match }), hit.after])])])));
  }

  function gotoHit(k) {
    const hit = search.hits[k];
    if (!hit || !model) return;
    search.idx = k;
    if (model.tipo === 'hoja' && hit.sheet !== activeSheet) switchSheet(hit.sheet);
    ensureUnit(hit.unit);
    for (const b of ui.searchList?.querySelectorAll('[aria-current]') || []) b.removeAttribute('aria-current');
    ui.searchList?.children[k]?.firstChild?.setAttribute('aria-current', 'true');
    const el = unitEl(hit.unit);
    paintSearch(true, el);
  }

  /** Pinta coincidencias en lo dibujado; la actual se centra. */
  function paintSearch(scroll, target = null) {
    if (!ui.paper) return;
    const hit = search.hits[search.idx];
    const el = target || (hit ? unitEl(hit.unit) : null);
    let currentRange = null;
    if (el) {
      const rs = textRanges(el, search.q);
      // n-ésima coincidencia dentro de la unidad
      const nth = hit ? search.hits.slice(0, search.idx).filter((x) => x.unit === hit.unit && x.sheet === hit.sheet).length : 0;
      currentRange = rs[Math.min(nth, rs.length - 1)] || null;
    }
    paintHits(ui.paper, search.q, currentRange);
    for (const x of ui.paper.querySelectorAll('.ld-hitunit')) x.classList.remove('ld-hitunit');
    if (el && (!canHighlight() || !currentRange)) el.classList.add('ld-hitunit');
    if (scroll && el) {
      const box = (currentRange || el).getBoundingClientRect();
      const vb = ui.view.getBoundingClientRect();
      ui.view.scrollTop = Math.max(0, ui.view.scrollTop + box.top - vb.top - ui.view.clientHeight / 3);
      if (box.left < vb.left || box.right > vb.right) ui.view.scrollLeft = Math.max(0, ui.view.scrollLeft + box.left - vb.left - 40);
      if (model.tipo !== 'hoja') setCur(hit ? hit.unit : cur);
    }
  }

  // ----- Iris
  let irisSig = '';
  let quizSize = 5;
  let notesShown = '';
  let notesForAprende = false; // si «Aprende con Iris» se abrió para recibirlos
  const loadingAns = new Set();
  const timedOut = new Set();

  async function ensureUpload(force = false) {
    if (!doc || !model || !canCall()) return;
    const sig = `${doc.id}|${model.tipo === 'hoja' ? activeSheet : ''}`;
    if (!force && upload.sig === sig && ['subiendo', 'listo', 'vacio'].includes(upload.state)) return;
    const my = openGen;
    upload = { sig, state: 'preparando', parts: 0, total: 0, recortado: false, chars: 0 };
    renderIris();
    let pack;
    try { pack = makeParts(docSections(model, activeSheet)); } catch (e) { upload = { ...upload, state: 'error', error: e.message }; renderIris(); return; }
    const { parts, recortado, chars } = pack;
    if (!parts.length) { upload.state = 'vacio'; renderIris(); return; }
    upload.state = 'subiendo';
    upload.total = parts.length;
    renderIrisUpload();
    const detalle = docDetail(model, activeSheet);
    try {
      for (let k = 0; k < parts.length; k++) {
        const p = parts[k];
        await call('subir_texto', { doc: doc.id, nombre: doc.nombre, formato: doc.formato, detalle, parte: k, total: parts.length, etiqueta: p.etiqueta, texto: p.texto, recortado });
        if (my !== openGen || upload.sig !== sig || disposed) return;
        upload.parts = k + 1;
        renderIrisUpload();
      }
      Object.assign(upload, { state: 'listo', recortado, chars });
    } catch (e) {
      if (my !== openGen || upload.sig !== sig || disposed) return;
      Object.assign(upload, { state: 'error', error: e.message });
    }
    renderIris();
    sendBrief();
  }

  function uploadText() {
    const que = model?.tipo === 'hoja' ? `la hoja «${clip(model.hojas[activeSheet]?.nombre || '', 30)}» (y las demás)` : model?.tipo === 'diapos' ? 'la presentación' : 'el documento';
    switch (upload.state) {
      case 'preparando': return 'Preparando el texto…';
      case 'subiendo': return `Pasando el texto a Iris… ${upload.parts}/${upload.total}`;
      case 'listo': return `Iris puede leer ${que}${upload.recortado ? ' (recortado por ser muy largo)' : ''}.`;
      case 'vacio': return 'Este documento no tiene texto que Iris pueda leer.';
      case 'error': return `No se pudo pasar el texto a Iris: ${upload.error}`;
      default: return canCall() ? 'El texto se pasa a Iris al abrir este panel.' : 'No se pudo conectar con la app. Ciérrala y vuelve a abrirla.';
    }
  }
  function renderIrisUpload() {
    if (ui.irisUpload) { ui.irisUpload.textContent = uploadText(); ui.irisUpload.dataset.state = upload.state; }
    for (const b of ui.side?.querySelectorAll('[data-needs-text]') || []) b.disabled = upload.state !== 'listo' || !canAsk();
  }
  function renderIrisSel() {
    if (!ui.irisSel) return;
    ui.irisSel.textContent = lastSel ? `«${clip(lastSel.text.replace(/\s+/g, ' '), 140)}»${lastSel.donde ? ` (${lastSel.donde})` : ''}` : 'Selecciona un fragmento del documento y pulsa «Explícame esto».';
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
    ui.irisStatus = h('p', { class: 'ld-iris-status', role: 'status', 'aria-live': 'polite', dataset: { kind }, text: status });
    ui.irisUpload = h('p', { class: 'ld-muted ld-small ld-upload' });
    ui.irisSel = h('p', { class: 'ld-sel-prev ld-small' });
    ui.explainBtn = btn('Explícame esto', () => askExplain(), { icon: 'iris' });
    const sizeSel = h('select', { class: 'ld-select', 'aria-label': 'Número de preguntas', onchange: () => { quizSize = Number(sizeSel.value); } },
      QUIZ_SIZES.map((n) => h('option', { value: String(n), text: `${n} preguntas` })));
    sizeSel.value = String(quizSize);
    const kids = [
      sideHead('Iris', 'iris'),
      canAsk() ? null : h('p', { class: 'ld-warnbox', text: 'Esta versión de IRIS no deja que las apps escriban a Iris. Actualiza IRIS para usar estas funciones.' }),
      ui.irisUpload,
      h('div', { class: 'ld-iris-actions' }, [
        btn('Resúmelo', () => ask('resumen'), { icon: 'sum', class: 'ld-primary', 'data-needs-text': '' }),
        h('div', { class: 'ld-row' }, [sizeSel, btn('Hazme un quiz', () => ask('quiz', { cantidad: quizSize }), { icon: 'quiz', 'data-needs-text': '' })]),
        h('div', { class: 'ld-explain' }, [ui.irisSel, ui.explainBtn]),
      ]),
      ui.irisStatus,
      upload.state === 'error' ? btn('Reintentar', () => ensureUpload(true)) : null,
      notesShown ? notesBox(notesShown) : null,
      peds.length ? h('h3', { class: 'ld-h3', text: 'Respuestas' }) : null,
      h('ul', { class: 'ld-answers' }, peds.map((p) => answerItem(p))),
      h('p', { class: 'ld-muted ld-small', text: 'Iris lee el texto que se pasa desde aquí (no el archivo). Las respuestas se guardan en este equipo.' }),
    ];
    ui.side.replaceChildren(...kids.filter((k) => k != null && k !== false));
    renderIrisUpload();
    renderIrisSel();
  }

  function answerItem(p) {
    const full = answers.get(p.id);
    const del = ibtn('trash', 'Borrar esta respuesta', () => deletePedido(p.id));
    const head = h('div', { class: 'ld-ans-head' }, [h('strong', { text: TIPO_LABEL[p.tipo] || p.tipo }), h('span', { class: 'ld-muted ld-small', text: timeAgo(p.creado_ms) }), del]);
    if (p.estado !== 'listo') {
      const late = timedOut.has(p.id);
      return h('li', { class: 'ld-ans', dataset: { estado: 'esperando' } }, [head,
        h('p', { class: 'ld-muted', text: late ? 'Iris aún no ha respondido. Revisa el chat de Iris.' : 'Esperando a Iris…' }),
        late ? btn('Comprobar otra vez', () => { timedOut.delete(p.id); waits.set(p.id, { since: Date.now(), tipo: p.tipo }); schedulePoll(true); renderIris(true); }) : null]);
    }
    if (!full) return h('li', { class: 'ld-ans' }, [head, h('p', { class: 'ld-muted', text: 'Cargando…' })]);
    if (p.tipo === 'quiz') return h('li', { class: 'ld-ans', dataset: { tipo: 'quiz' } }, [head, quizBox(full)]);
    return h('li', { class: 'ld-ans', dataset: { tipo: p.tipo } }, [head,
      full.detalle ? h('blockquote', { class: 'ld-quote-s', text: clip(full.detalle, 200) }) : null,
      h('div', { class: 'ld-ans-text', text: full.texto || '' }),
      h('div', { class: 'ld-row' }, [btn('Copiar', async () => banner(await copyText(full.texto || '') ? 'Copiado.' : 'No se pudo copiar.', 'ok', 2500), { icon: 'copy' })]),
    ]);
  }

  function quizBox(full) {
    const qs = full.preguntas || [];
    const resp = quizAns.get(full.id) || [];
    const sc = quizScore(qs, resp);
    return h('div', { class: 'ld-quiz' }, [
      full.tema ? h('p', { class: 'ld-muted ld-small', text: `Tema: ${full.tema}` }) : null,
      h('ol', { class: 'ld-qs' }, qs.map((q, i) => {
        const r = resp[i];
        return h('li', { class: 'ld-q' }, [
          h('p', { class: 'ld-q-text', text: q.enunciado }),
          h('div', { class: 'ld-opts', role: 'group', 'aria-label': `Opciones de la pregunta ${i + 1}` }, q.opciones.map((o, k) => h('button', {
            type: 'button', class: 'ld-opt', disabled: r != null,
            dataset: { state: r == null ? '' : k === q.correcta ? 'ok' : k === r ? 'bad' : '' },
            onclick: () => { const arr = [...(quizAns.get(full.id) || [])]; arr[i] = k; quizAns.set(full.id, arr); irisSig = ''; renderIris(true); },
          }, [h('span', { class: 'ld-opt-l', text: 'ABCD'[k] }), h('span', { text: o })]))),
          r != null ? h('p', { class: `ld-small ${r === q.correcta ? 'ld-good' : 'ld-bad'}`, text: `${r === q.correcta ? '¡Bien!' : `Era «${q.opciones[q.correcta]}».`}${q.explicacion ? ` ${q.explicacion}` : ''}` }) : null,
        ]);
      })),
      h('p', { class: 'ld-score', text: sc.done ? `${sc.ok} de ${sc.done} bien${sc.done < sc.total ? ` (quedan ${sc.total - sc.done})` : ''}` : `${sc.total} preguntas` }),
      h('div', { class: 'ld-row ld-wrap' }, [
        sc.done ? btn('Repetir', () => { quizAns.delete(full.id); irisSig = ''; renderIris(true); }) : null,
        btn('Llevar a Aprende con Iris', () => toAprende(full), { icon: 'learn' }),
      ]),
    ]);
  }

  function buildNotes(full) {
    const resumen = myPedidos().filter((p) => p.tipo === 'resumen' && answers.get(p.id)?.texto).map((p) => answers.get(p.id).texto)[0] || '';
    return notesBlock({ nombre: doc?.nombre || full.nombre, resumen, preguntas: full.preguntas || [] });
  }

  function notesBox(text) {
    const ta = h('textarea', { class: 'ld-input ld-notes-box', readonly: true, rows: '6', 'aria-label': 'Apuntes para Aprende con Iris' });
    ta.value = text;
    return h('div', { class: 'ld-notes-wrap' }, [h('p', { class: 'ld-small', text: notesForAprende ? 'Apuntes para pegar en Aprende con Iris → «Desde mis apuntes»:' : 'Tus apuntes, para pegarlos donde quieras:' }), ta,
      h('div', { class: 'ld-row' }, [btn('Copiar', async () => { const ok = await copyText(text); irisStatus(ok ? 'Apuntes copiados.' : 'Selecciona el texto y cópialo con Ctrl+C.', ok ? 'ok' : 'info'); }, { icon: 'copy' }),
        btn('Ocultar', () => { notesShown = ''; renderIris(true); })])]);
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* sin permiso */ }
    try {
      const ta = h('textarea', { class: 'ld-offscreen' });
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
      : `Aprende con Iris es otra app y no está instalada. ${copied ? 'Copié tus apuntes; también están abajo' : 'Tus apuntes están abajo'} para copiarlos.`, opened ? 'ok' : 'info');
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
    if (!doc || !model) return;
    if (!canAsk()) { irisStatus('Esta versión de IRIS no deja que las apps escriban a Iris.', 'error'); return; }
    if (tipo !== 'explicacion' && upload.state !== 'listo') { irisStatus('Espera a que el texto esté listo.', 'info'); return; }
    const pedido = newPedido();
    const req = buildAsk(tipo, { pedido, doc: doc.id, nombre: doc.nombre, formato: doc.formato, tipoDoc: model.tipo, donde: extra.donde, seleccion: extra.seleccion, cantidad: extra.cantidad, recortado: upload.recortado });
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
        await call('nuevo_pedido', { pedido, tipo, doc: docId, detalle: tipo === 'explicacion' ? clip(String(extra.seleccion || ''), 300) : '', donde: clip(String(extra.donde || ''), 80) });
      } catch (e) { irisStatus(`Enviado, pero no se pudo apuntar el pedido: ${e.message}`, 'warn'); }
      waits.set(pedido, { since: Date.now(), tipo });
      await refreshState();
      schedulePoll();
    }, (e) => { const o = askErrorOutcome(e); irisStatus(o.text, o.kind); });
  }

  function askExplain() {
    hideSelbar();
    if (!lastSel) { irisStatus('Selecciona primero un fragmento del documento.', 'info'); return; }
    const sel = lastSel;
    if (panel !== 'iris') { panel = 'iris'; syncChrome(); renderSide(); }
    ask('explicacion', { seleccion: sel.text, donde: sel.donde });
    void ensureUpload();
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
    const inField = e.target.closest?.('input, textarea, select, [contenteditable]');
    const mod = e.ctrlKey || e.metaKey;
    if (e.key === 'Escape') { hideSelbar(); return; }
    if (mod && e.key.toLowerCase() === 'o') { e.preventDefault(); void onOpen(); return; }
    if (!model) return;
    if (mod && e.key.toLowerCase() === 'f') { e.preventDefault(); togglePanel('buscar', 'buscar'); return; }
    if (inField) return;
    if (mod && (e.key === '+' || e.key === '=')) { e.preventDefault(); setZoom(stepZoom(zoom, 1)); return; }
    if (mod && e.key === '-') { e.preventDefault(); setZoom(stepZoom(zoom, -1)); return; }
    if (model.tipo === 'diapos' && ['PageDown', 'PageUp'].includes(e.key) && !e.target.closest?.('[role=tablist]')) {
      e.preventDefault();
      step(e.key === 'PageDown' ? 1 : -1);
    }
  }

  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
  function onDragOver(e) { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; ui.root.dataset.drag = 'true'; }
  function onDragLeave(e) { if (e.target === ui.root || !ui.root.contains(e.relatedTarget)) delete ui.root.dataset.drag; }
  async function onDrop(e) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    delete ui.root.dataset.drag;
    const f = e.dataTransfer.files?.[0];
    if (!f) return;
    await openFile(f, null);
  }

  // ---------------------------------------------------------- navegar
  function applyNavigate(nav) {
    if (!nav || disposed || !ui.root) return false;
    if (nav.doc && (!doc || doc.id !== nav.doc)) {
      pendingNav = nav;
      renderEmpty();
      const r = state?.recientes?.find((x) => x.doc === nav.doc);
      if (r && !doc) banner(`Pulsa «${r.nombre}» en Recientes para seguir donde lo dejaste.`, 'info', 8000);
    }
    if (nav.panel && doc) togglePanel(nav.panel, nav.panel);
    return true;
  }

  function onAbort() { controller.dispose(); }
  function onPointerUp() { setTimeout(() => { if (!disposed && ui.view) onViewPointerUp(); }, 0); }
  function onKeyUp(e) { if (e.shiftKey) onViewPointerUp(); }

  const controller = {
    mount(node) {
      if (disposed || root) return;
      root = node;
      root.append(build());
      applyTheme();
      visible = typeof context.isVisible === 'function' ? Boolean(context.isVisible()) : true;
      ui.view.addEventListener('pointerup', onPointerUp);
      ui.view.addEventListener('keyup', onKeyUp);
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
      visible = false;
      openGen += 1;
      closeDoc();
      clearTimeout(pollTimer); pollTimer = null;
      clearTimeout(progressTimer); progressTimer = null;
      clearTimeout(bannerTimer); bannerTimer = null;
      if (scrollRaf) cancelAnimationFrame(scrollRaf);
      scrollRaf = 0;
      ui.view?.removeEventListener('pointerup', onPointerUp);
      ui.view?.removeEventListener('keyup', onKeyUp);
      context.signal?.removeEventListener?.('abort', onAbort);
      pendingNav = null;
      if (root) root.replaceChildren();
      root = null;
      for (const k of Object.keys(ui)) delete ui[k];
      state = null;
      waits.clear(); answers.clear(); quizAns.clear();
    },
    // Solo para pruebas locales (no forma parte del contrato de IRIS).
    _debug: {
      get renders() { return renders; },
      get doc() { return doc && { ...doc, handle: Boolean(doc.handle) }; },
      get tipo() { return model?.tipo || ''; },
      get shown() { return shown; },
      get total() { return total(); },
      get cur() { return cur; },
      get sheet() { return activeSheet; },
      get zoom() { return zoom; },
      get blobs() { return urls ? urls.count : 0; },
      get upload() { return { ...upload }; },
      get waits() { return [...waits.keys()]; },
      get search() { return { q: search.q, n: search.hits.length, idx: search.idx }; },
      get timers() { return { poll: Boolean(pollTimer), progress: Boolean(progressTimer) }; },
      get lastNotes() { return lastNotes; },
      get state() { return state; },
      openBytes: (bytes, name = 'prueba.docx') => openBytes(bytes, { name }),
      select: (text, donde = '') => { lastSel = { text, donde }; renderIrisSel(); },
      goTo: (i) => goTo(i),
      switchSheet: (k) => switchSheet(k),
      find: (q) => { if (panel !== 'buscar') togglePanel('buscar', 'buscar'); if (ui.searchIn) ui.searchIn.value = q; runSearch(q); },
    },
  };
  return controller;
}
