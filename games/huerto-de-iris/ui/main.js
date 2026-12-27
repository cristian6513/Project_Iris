import { createDataTools } from './data-tools.js';
/**
 * Huerto de Iris — ventana principal (SDK 2).
 *
 * createApp(context) → { mount(root), refresh(), setVisibility({visible}), navigate(datos), dispose() }
 *
 * - El crecimiento lo calcula el backend con fechas guardadas: la ventana solo muestra.
 * - Iris nunca actúa sola: «Cuidar con Iris» llama a context.askIris únicamente desde un clic.
 * - Los avisos «ya maduró» los programa el backend (iris_notices) para que también
 *   funcionen cuando Iris siembra; aquí solo se consultan con scheduledNotices().
 * - En un Iris anterior (sin askIris/notify) el botón se oculta y no hay avisos.
 */
import {
  APP_ID, PLOTS, CROP_IDS, STAGE_LABEL, SECTIONS,
  cropName, formatRemaining, formatGrow, clockTime, liveRemaining, liveProgress,
  parseNavigate, buildAsk, counts,
  askOutcome, askErrorOutcome, missingNotices, missingNoticeText,
} from './model.js';
import { plantSvg, cropIcon, uiIcon } from './plants.js';

const TICK_MS = 1000;
const POLL_MS = 30000;
const BURST_POLL_MS = 4000;     // tras pedir ayuda a Iris, mirar más seguido un rato
const BURST_MS = 120000;
const SECTION_LABEL = { parcela: 'Parcela', tienda: 'Tienda', cesta: 'Cesta', mejoras: 'Mejoras', metas: 'Metas' };

function h(tag, props = {}, kids = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k === 'dataset') Object.assign(n.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else if (k === 'hidden' || k === 'disabled') n[k] = Boolean(v);
    else n.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of [].concat(kids)) if (c != null && c !== false) n.append(c);
  return n;
}

export function createApp(context = {}) {
  let root = null;
  let disposed = false;
  let visible = true;
  let state = null;
  let offset = 0;              // now_ms del backend − Date.now() al recibir
  let gen = 0;
  let busy = false;
  let askBusy = false;
  let selected = 1;
  let section = 'parcela';
  let pendingNav = null;
  let tickTimer = null;
  let pollTimer = null;
  let burstUntil = 0;
  let lastPoll = 0;
  let notices = new Map();     // key → at (ms) de scheduledNotices()
  let stateSeq = 0;            // sube con cada estado nuevo
  let noticesSeq = -1;         // estado con el que se leyó scheduledNotices()
  let renders = 0;
  const plotView = [];         // por parcela: { card, scene, name, stage, bar, time, badges, action, artKey }
  const ui = {};

  const canAsk = () => typeof context.askIris === 'function';
  const canCall = () => typeof context.call === 'function';
  const canListNotices = () => typeof context.scheduledNotices === 'function';
  // notify existe solo en un Iris con la ampliación de avisos; el backend
  // decide con context.caller, que llega en esa misma ampliación.
  const hasNotices = () => typeof context.notify === 'function' || canListNotices();

  // ------------------------------------------------------------ construcción

  function build() {
    ui.coins = h('span', { class: 'hi-coins-n', text: '…' });
    ui.ask = h('button', {
      type: 'button', class: 'hi-btn hi-btn-primary hi-ask', hidden: !canAsk(), disabled: true,
      onclick: onAsk,
    }, [uiIcon('spark'), h('span', { text: 'Cuidar con Iris' })]);
    ui.askStatus = h('span', { class: 'hi-ask-status', role: 'status', 'aria-live': 'polite' });
    ui.banner = h('div', { class: 'hi-banner', role: 'status', 'aria-live': 'polite', hidden: true });
    ui.notesLine = h('div', { class: 'hi-iris-line', hidden: true });
    ui.grid = h('div', { class: 'hi-grid', role: 'group', 'aria-label': 'Parcelas del huerto' });
    for (let i = 1; i <= PLOTS; i++) ui.grid.append(buildPlot(i));
    ui.status = h('p', { class: 'hi-foot' });
    ui.overview = h('p', { class: 'hi-overview-count', text: 'Preparando tus parcelas…' });
    ui.nextHarvest = h('p', { class: 'hi-muted hi-next-harvest' });
    ui.waterAll = h('button', { type: 'button', class: 'hi-btn', disabled: true,
      onclick: () => act('water', { plot: 0, by: 'persona' }), 'aria-label': 'Regar todas las parcelas que necesitan agua' }, [uiIcon('drop'), 'Regar todo']);
    ui.harvestAll = h('button', { type: 'button', class: 'hi-btn hi-btn-primary', disabled: true,
      onclick: () => act('harvest', { plot: 0, by: 'persona' }) }, 'Cosechar todo');
    ui.overviewCard = h('section', { class: 'hi-overview', 'aria-label': 'Resumen del huerto' }, [
      h('div', { class: 'hi-overview-copy' }, [h('span', { class: 'hi-eyebrow', text: 'TU PEQUEÑO RINCÓN VERDE' }),
        h('h2', { text: 'Un poco de calma, parcela a parcela.' }), ui.overview, ui.nextHarvest]),
      h('div', { class: 'hi-bulk' }, [ui.waterAll, ui.harvestAll]),
    ]);
    ui.noticeHint = h('p', { class: 'hi-notice-hint', role: 'status', 'aria-live': 'polite', hidden: true });
    ui.tabs = h('div', { class: 'hi-tabs', role: 'tablist', 'aria-label': 'Secciones' },
      SECTIONS.map((s) => h('button', {
        type: 'button', role: 'tab', class: 'hi-tab', id: `hi-tab-${s}`, dataset: { section: s, fk: `tab-${s}` },
        'aria-controls': 'hi-panel', onclick: () => setSection(s), onkeydown: onTabKey,
      }, [h('span', { text: SECTION_LABEL[s] }), h('span', { class: 'hi-tab-n', 'aria-hidden': 'true' })])));
    ui.panel = h('div', { class: 'hi-panel', id: 'hi-panel', role: 'tabpanel' });
    ui.reset = h('button', { type: 'button', class: 'hi-link', onclick: onReset, dataset: { fk: 'reset' } }, 'Empezar un huerto nuevo');
    ui.root = h('div', { class: 'hi-root', dataset: { visible: 'true' } }, [
      h('header', { class: 'hi-top' }, [
        h('div', { class: 'hi-brand' }, [uiIcon('leaf'), h('h1', { text: 'Huerto de Iris' })]),
        h('div', { class: 'hi-coins', title: 'Monedas' }, [uiIcon('coin'), ui.coins, h('span', { class: 'hi-sr', text: ' monedas' })]),
        h('div', { class: 'hi-top-end' }, [ui.askStatus, ui.ask]),
      ]),
      ui.banner,
      h('div', { class: 'hi-body' }, [
        h('section', { class: 'hi-garden', 'aria-label': 'Huerto' }, [ui.overviewCard, ui.notesLine, ui.grid, ui.noticeHint, ui.status]),
        h('aside', { class: 'hi-side' }, [ui.tabs, ui.panel, h('div', { class: 'hi-side-foot' }, [ui.reset])]),
      ]),
    ]);
    ui.dataTools = createDataTools({ context, app: 'huerto-de-iris', afterRestore: async () => { await refresh(); }, });
    ui.root.querySelector('.hi-top-end').append(ui.dataTools.element);
    return ui.root;
  }

  function buildPlot(n) {
    const v = {};
    v.scene = h('div', { class: 'hi-scene' }, [h('div', { class: 'hi-soil' })]);
    v.name = h('span', { class: 'hi-plot-name' });
    v.stage = h('span', { class: 'hi-plot-stage' });
    v.barFill = h('span', { class: 'hi-bar-fill' });
    v.bar = h('span', { class: 'hi-bar', 'aria-hidden': 'true' }, [v.barFill]);
    v.time = h('span', { class: 'hi-plot-time' });
    v.badges = h('span', { class: 'hi-badges' });
    v.main = h('button', {
      type: 'button', class: 'hi-plot-main', dataset: { fk: `plot-${n}` },
      onclick: () => selectPlot(n, true), onkeydown: (e) => onPlotKey(e, n),
    }, [h('span', { class: 'hi-plot-n', text: String(n), 'aria-hidden': 'true' }), v.badges, v.scene, v.name, v.stage, v.bar, v.time]);
    v.action = h('button', { type: 'button', class: 'hi-btn hi-plot-act', dataset: { fk: `act-${n}` }, onclick: () => plotAction(n) });
    v.card = h('div', { class: 'hi-plot', dataset: { plot: String(n), stage: 'vacia' } }, [v.main, v.action]);
    v.artKey = null;
    plotView[n] = v;
    return v.card;
  }

  // -------------------------------------------------------------- dibujo

  function plotLabel(p, rem) {
    if (!p.crop) return `Parcela ${p.plot}: vacía`;
    const what = `Parcela ${p.plot}: ${cropName(p.crop)}`;
    if (p.ready || rem <= 0) return `${what}, lista para cosechar`;
    return `${what}, ${STAGE_LABEL[p.stage].toLowerCase()}, faltan ${formatRemaining(rem)}${p.watered ? ', regada' : ''}`;
  }

  function renderPlot(p, now) {
    const v = plotView[p.plot];
    if (!v) return;
    const rem = liveRemaining(p, offset, now);
    const ready = Boolean(p.crop) && (p.ready || rem <= 0);
    const stage = ready ? 'lista' : p.stage;
    const artKey = `${p.crop}:${stage}`;
    if (artKey !== v.artKey) {
      v.artKey = artKey;
      v.scene.replaceChildren(h('div', { class: 'hi-soil' }), plantSvg(p.crop, stage));
    }
    v.card.dataset.stage = stage;
    v.card.dataset.selected = String(p.plot === selected);
    v.name.textContent = p.crop ? cropName(p.crop) : 'Parcela vacía';
    v.stage.textContent = p.crop ? STAGE_LABEL[stage] : 'Lista para sembrar';
    const prog = ready ? 1 : liveProgress(p, offset, now);
    v.barFill.style.width = `${Math.round(prog * 100)}%`;
    v.bar.hidden = !p.crop;
    let time = '';
    if (p.crop && !ready) {
      time = `Faltan ${formatRemaining(rem)}`;
      const at = notices.get(`parcela_${p.plot}`);
      if (at) time += ` · aviso ${clockTime(at)}`;
      else if (p.notice && noticesSeq === stateSeq && rem > 5) time += ' · sin aviso';
    }
    v.time.textContent = time;
    v.main.setAttribute('aria-label', plotLabel(p, rem));
    v.main.setAttribute('aria-pressed', String(p.plot === selected));
    const badges = [];
    if (p.crop && p.watered) badges.push(h('span', { class: 'hi-badge', title: 'Regada' }, [uiIcon('drop')]));
    if (p.crop && p.iris) badges.push(h('span', { class: 'hi-badge hi-badge-iris', title: 'Cuidada por Iris' }, [uiIcon('spark')]));
    const sig = badges.map((b) => b.title).join();
    if (v.badges.dataset.sig !== sig) { v.badges.dataset.sig = sig; v.badges.replaceChildren(...badges); }
    // Acción principal de la tarjeta
    let label, kind;
    if (!p.crop) { label = 'Sembrar'; kind = 'plant'; }
    else if (ready) { label = 'Cosechar'; kind = 'harvest'; }
    else if (!p.watered) { label = 'Regar'; kind = 'water'; }
    else { label = 'Ver'; kind = 'view'; }
    if (v.action.dataset.kind !== kind) {
      v.action.dataset.kind = kind;
      v.action.textContent = label;
      v.action.className = `hi-btn hi-plot-act${kind === 'harvest' ? ' hi-btn-primary' : ''}`;
    }
    v.action.setAttribute('aria-label', `${label} en la parcela ${p.plot}`);
    v.action.disabled = !canCall();
    return ready && !p.ready; // maduró en este cliente: conviene leer el backend
  }

  function renderOverview(now) {
    if (!state || !ui.root || disposed) return;
    const growing = state.plots.filter((p) => p.crop && liveRemaining(p, offset, now) > 0);
    const ready = state.plots.filter((p) => p.crop && liveRemaining(p, offset, now) <= 0);
    const empty = state.plots.filter((p) => !p.crop).length;
    ui.overview.textContent = `${ready.length} listas · ${growing.length} creciendo · ${empty} libres`;
    const next = growing.reduce((best, p) => Math.min(best, liveRemaining(p, offset, now)), Infinity);
    ui.nextHarvest.textContent = ready.length ? 'Tu próxima cosecha ya te está esperando.'
      : Number.isFinite(next) ? `Próxima cosecha en ${formatRemaining(next)}. Puedes cerrar la ventana: seguirá creciendo.`
      : 'Elige una parcela y siembra algo. El tiempo se encarga del resto.';
    ui.harvestAll.disabled = busy || !canCall() || !ready.length;
    ui.harvestAll.textContent = ready.length ? `Cosechar todo (${ready.length})` : 'Cosechar todo';
    ui.waterAll.disabled = busy || !canCall() || !growing.some((p) => !p.watered);
  }

  function render() {
    if (!state || !ui.root || disposed) return;
    renders++;
    const now = Date.now();
    ui.coins.textContent = String(state.coins);
    for (const p of state.plots) renderPlot(p, now);
    const c = counts(state);
    renderOverview(now);
    const tabsN = { metas: String((state.goals || []).filter((g) => !g.claimed && g.progress >= g.target).length || ''), parcela: '', tienda: '', cesta: String(sumValues(state.basket) || ''), mejoras: String(Object.values(state.upgrades).filter(Boolean).length || '') };
    for (const b of ui.tabs.children) {
      const s = b.dataset.section;
      const on = s === section;
      b.setAttribute('aria-selected', String(on));
      b.tabIndex = on ? 0 : -1;
      b.lastChild.textContent = tabsN[s];
    }
    ui.panel.setAttribute('aria-labelledby', `hi-tab-${section}`);
    renderPanel();
    // Línea de pie: avisos y ritmo
    const parts = [];
    parts.push(c.ready ? `${c.ready} ${c.ready === 1 ? 'lista' : 'listas'} para cosechar` : 'Nada listo todavía');
    if (state.upgrades.cesta) parts.push('la Cesta paciente recoge sola');
    else if (hasNotices()) parts.push('te aviso cuando madure algo de 30 min o más, aunque cierres la ventana');
    else parts.push('esta versión de Iris no programa avisos: vuelve a mirar cuando quieras');
    ui.status.textContent = parts.join(' · ') + '.';
    // Avisos que IRIS no aceptó (cuota o desactivados): solo lo sabe la ventana.
    const missing = noticesSeq === stateSeq ? missingNotices(state, notices, offset) : [];
    const hint = missingNoticeText(missing);
    if (ui.noticeHint.textContent !== hint) ui.noticeHint.textContent = hint;
    ui.noticeHint.hidden = !hint;
    // Nota más reciente de Iris
    const note = state.iris.notes[state.iris.notes.length - 1];
    ui.notesLine.hidden = !note;
    if (note) ui.notesLine.replaceChildren(uiIcon('spark'), h('span', { text: `Iris: ${note.text}` }));
    ui.ask.disabled = askBusy || !buildAsk(state);
    ui.root.setAttribute('aria-busy', String(busy));
  }

  function sumValues(obj) { return Object.values(obj || {}).reduce((a, b) => a + (Number(b) || 0), 0); }

  // El panel lateral se rehace entero; se conserva el foco por data-fk.
  function renderPanel() {
    const active = document.activeElement;
    const fk = active && ui.panel.contains(active) ? active.dataset.fk : null;
    const body = section === 'metas' ? panelGoals() : section === 'tienda' ? panelShop() : section === 'cesta' ? panelBasket() : section === 'mejoras' ? panelUpgrades() : panelPlot();
    ui.panel.replaceChildren(...body);
    if (fk) {
      const again = ui.panel.querySelector(`[data-fk="${fk}"]`);
      if (again && !again.disabled) again.focus();
      else ui.tabs.querySelector('[aria-selected="true"]')?.focus();
    }
  }

  function btn(text, onclick, fk, extra = {}) {
    // No se desactiva mientras hay una llamada en curso (act() ya ignora repeticiones):
    // así el foco no salta a las pestañas cada vez que se compra o vende.
    return h('button', { type: 'button', class: `hi-btn ${extra.cls || ''}`.trim(), onclick, dataset: { fk }, disabled: extra.disabled || !canCall(), 'aria-label': extra.label }, text);
  }

  function panelPlot() {
    const p = state.plots[selected - 1];
    const now = Date.now();
    const rem = liveRemaining(p, offset, now);
    const ready = p.crop && (p.ready || rem <= 0);
    const out = [h('h2', { class: 'hi-h2', text: `Parcela ${selected}` })];
    if (!p.crop) {
      out.push(h('p', { class: 'hi-muted', text: 'Elige qué sembrar. Solo puedes usar semillas que ya tienes.' }));
      const list = h('div', { class: 'hi-list' });
      for (const c of state.crops) {
        const have = state.seeds[c.id] || 0;
        list.append(h('div', { class: 'hi-row' }, [
          cropIcon(c.id),
          h('div', { class: 'hi-row-text' }, [h('strong', { text: c.name }), h('span', { class: 'hi-muted', text: `${have} ${have === 1 ? 'semilla' : 'semillas'} · crece en ${formatGrow(c.grow_s)}` })]),
          btn('Sembrar', () => act('plant', { plot: selected, crop: c.id, by: 'persona' }), `plant-${c.id}`, { disabled: have < 1, label: `Sembrar ${c.name}` }),
        ]));
      }
      out.push(list);
      if (!sumValues(state.seeds)) out.push(h('p', { class: 'hi-hint' }, ['No te quedan semillas. ', h('button', { type: 'button', class: 'hi-link', dataset: { fk: 'go-shop' }, onclick: () => setSection('tienda', true) }, 'Ir a la tienda')]));
      return out;
    }
    out.push(h('div', { class: 'hi-detail' }, [
      h('div', { class: 'hi-detail-art' }, [plantSvg(p.crop, ready ? 'lista' : p.stage)]),
      h('div', {}, [
        h('strong', { text: cropName(p.crop) }),
        h('p', { class: 'hi-muted', text: ready ? '¡Lista para cosechar!' : `${STAGE_LABEL[p.stage]} · faltan ${formatRemaining(rem)}` }),
        h('p', { class: 'hi-muted', text: [p.watered ? 'Regada' : 'Sin regar', p.iris ? 'cuidada por Iris' : ''].filter(Boolean).join(' · ') }),
      ]),
    ]));
    const actions = h('div', { class: 'hi-actions' });
    if (ready) actions.append(btn('Cosechar', () => act('harvest', { plot: selected, by: 'persona' }), 'harvest-one', { cls: 'hi-btn-primary' }));
    else actions.append(btn(p.watered ? 'Ya regada' : 'Regar', () => act('water', { plot: selected, by: 'persona' }), 'water-one', { disabled: p.watered }));
    out.push(actions);
    if (!ready && !p.watered) out.push(h('p', { class: 'hi-hint', text: 'Regar hace que lo que falta pase más rápido (una vez por siembra).' }));
    return out;
  }


  function panelGoals() {
    const goals = state?.goals || [];
    return [h('h2', { text: 'Pequeñas metas' }), h('p', { class: 'hi-hint', text: 'A tu ritmo. Todas las metas se calculan aquí, sin IA.' }),
      ...goals.map((g) => h('section', { class: 'hi-goal' }, [h('strong', { text: g.name }),
        h('p', { class: 'hi-muted', text: g.text }),
        h('progress', { value: String(g.progress), max: String(g.target), 'aria-label': `${g.name}: ${g.progress} de ${g.target}` }),
        h('p', { text: `${g.progress}/${g.target} · ${g.reward} monedas` }),
        btn(g.claimed ? 'Recogida' : 'Recoger recompensa', () => act('gestionar_datos', { command: 'claim_goal', data: { id: g.id } }), `goal-${g.id}`, { disabled: busy || g.claimed || g.progress < g.target }),
      ]))];
  }

  function panelShop() {
    const out = [h('h2', { class: 'hi-h2', text: 'Tienda de semillas' }), h('p', { class: 'hi-muted', text: 'Las semillas se pagan con monedas. Vende tus cosechas en la cesta para ganar más.' })];
    const list = h('div', { class: 'hi-list' });
    for (const c of state.crops) {
      const afford1 = state.coins >= c.seed;
      list.append(h('div', { class: 'hi-row' }, [
        cropIcon(c.id),
        h('div', { class: 'hi-row-text' }, [
          h('strong', { text: c.name }),
          h('span', { class: 'hi-muted', text: `${c.seed} monedas · crece en ${formatGrow(c.grow_s)} · se vende a ${c.sell}` }),
          h('span', { class: 'hi-muted', text: `Tienes ${state.seeds[c.id] || 0}` }),
        ]),
        h('div', { class: 'hi-row-btns' }, [
          btn('+1', () => act('buy_seeds', { crop: c.id, amount: 1 }), `buy1-${c.id}`, { disabled: !afford1, label: `Comprar 1 semilla de ${c.name}` }),
          btn('+5', () => act('buy_seeds', { crop: c.id, amount: 5 }), `buy5-${c.id}`, { disabled: state.coins < c.seed * 5, label: `Comprar 5 semillas de ${c.name}` }),
        ]),
      ]));
    }
    out.push(list);
    return out;
  }

  function panelBasket() {
    const out = [h('h2', { class: 'hi-h2', text: 'Cesta' })];
    const have = state.crops.filter((c) => (state.basket[c.id] || 0) > 0);
    if (!have.length) {
      out.push(h('p', { class: 'hi-muted', text: 'Aún no hay cosechas. Cuando coseches, aparecerán aquí para vender o para pagar mejoras.' }));
    } else {
      const list = h('div', { class: 'hi-list' });
      for (const c of have) {
        const n = state.basket[c.id];
        list.append(h('div', { class: 'hi-row' }, [
          cropIcon(c.id),
          h('div', { class: 'hi-row-text' }, [h('strong', { text: `${c.name} × ${n}` }), h('span', { class: 'hi-muted', text: `${c.sell} monedas cada una` })]),
          h('div', { class: 'hi-row-btns' }, [
            btn('Vender 1', () => act('sell', { crop: c.id, amount: 1 }), `sell1-${c.id}`, { label: `Vender 1 ${c.name}` }),
            btn('Todo', () => act('sell', { crop: c.id, amount: n }), `sellall-${c.id}`, { label: `Vender todas las ${c.name}` }),
          ]),
        ]));
      }
      out.push(list);
    }
    const auto = sumValues(state.auto_collected);
    if (auto) out.push(h('p', { class: 'hi-hint', text: `Mientras no mirabas se recogieron solas ${auto} cosechas.` }));
    const total = sumValues(state.harvested);
    out.push(h('p', { class: 'hi-muted', text: `Cosechas en total: ${total}. Iris ha ayudado ${state.iris.helps} ${state.iris.helps === 1 ? 'vez' : 'veces'}.` }));
    return out;
  }

  function panelUpgrades() {
    const out = [h('h2', { class: 'hi-h2', text: 'Mejoras' }), h('p', { class: 'hi-muted', text: 'Se pagan con cosechas de la cesta y hacen que el huerto se cuide un poco solo.' })];
    const list = h('div', { class: 'hi-list' });
    for (const u of state.upgrade_catalog) {
      const owned = Boolean(state.upgrades[u.id]);
      const missingReq = u.requires && !state.upgrades[u.requires];
      const enough = Object.entries(u.cost).every(([k, n]) => (state.basket[k] || 0) >= n);
      const cost = Object.entries(u.cost).map(([k, n]) => `${n} ${cropName(k)} (tienes ${state.basket[k] || 0})`).join(' · ');
      const reqName = missingReq ? state.upgrade_catalog.find((x) => x.id === u.requires)?.name : '';
      list.append(h('div', { class: `hi-upgrade${owned ? ' hi-owned' : ''}` }, [
        h('strong', { text: u.name }),
        h('p', { class: 'hi-muted', text: u.text }),
        owned ? h('p', { class: 'hi-owned-tag', text: 'Activa' }) : h('p', { class: 'hi-cost', text: `Cuesta: ${cost}` }),
        missingReq ? h('p', { class: 'hi-hint', text: `Primero necesitas «${reqName}».` }) : null,
        owned ? null : btn('Conseguir', () => act('buy_upgrade', { upgrade: u.id }), `up-${u.id}`, { disabled: !enough || missingReq, cls: 'hi-btn-primary', label: `Conseguir ${u.name}` }),
      ]));
    }
    out.push(list);
    return out;
  }

  // ------------------------------------------------------------ interacción

  function showBanner(text, kind = 'ok') {
    if (!ui.banner) return;
    ui.banner.hidden = !text;
    ui.banner.textContent = text || '';
    ui.banner.dataset.kind = kind;
  }

  function selectPlot(n, openPanel) {
    selected = n;
    if (openPanel) section = 'parcela';
    render();
  }

  function setSection(s, focus) {
    if (!SECTIONS.includes(s)) return;
    section = s;
    render();
    if (focus) ui.tabs.querySelector(`[data-section="${s}"]`)?.focus();
  }

  function onTabKey(e) {
    const i = SECTIONS.indexOf(e.currentTarget.dataset.section);
    let j = -1;
    if (e.key === 'ArrowRight') j = (i + 1) % SECTIONS.length;
    else if (e.key === 'ArrowLeft') j = (i - 1 + SECTIONS.length) % SECTIONS.length;
    else if (e.key === 'Home') j = 0;
    else if (e.key === 'End') j = SECTIONS.length - 1;
    if (j < 0) return;
    e.preventDefault();
    setSection(SECTIONS[j], true);
  }

  function onPlotKey(e, n) {
    const col = (n - 1) % 3, row = Math.floor((n - 1) / 3);
    let t = 0;
    if (e.key === 'ArrowRight' && col < 2) t = n + 1;
    else if (e.key === 'ArrowLeft' && col > 0) t = n - 1;
    else if (e.key === 'ArrowDown' && row < 1) t = n + 3;
    else if (e.key === 'ArrowUp' && row > 0) t = n - 3;
    if (!t) return;
    e.preventDefault();
    plotView[t].main.focus();
    selectPlot(t, true);
  }

  function plotAction(n) {
    const v = plotView[n];
    const kind = v?.action.dataset.kind;
    selected = n;
    if (kind === 'harvest') return act('harvest', { plot: n, by: 'persona' });
    if (kind === 'water') return act('water', { plot: n, by: 'persona' });
    section = 'parcela';
    render();
    const first = ui.panel.querySelector('button:not([disabled])');
    first?.focus();
  }

  async function act(action, args) {
    if (busy || disposed || !canCall()) return null;
    busy = true;
    render();
    const my = ++gen;
    try {
      const res = await context.call(action, args);
      if (disposed) return null;
      if (res && Array.isArray(res.plots)) setState(res);
      if (res && res.ok === false) showBanner(res.message || 'No se pudo hacer eso.', 'error');
      else showBanner(res?.message || '', 'ok');
      if (my === gen) void syncNotices();
      return res;
    } catch (err) {
      if (disposed) return null;
      showBanner(`No se pudo completar: ${String(err?.message || err).slice(0, 160)}`, 'error');
      return null;
    } finally {
      busy = false;
      if (!disposed) render();
    }
  }

  async function onReset() {
    if (busy || disposed) return;
    const opts = {
      title: 'Empezar un huerto nuevo',
      message: 'Se borran las parcelas, semillas, cesta, monedas y mejoras.',
      question: '¿Empezar de nuevo?',
      confirmLabel: 'Empezar de nuevo',
      cancelLabel: 'Conservar mi huerto',
    };
    let ok = false;
    try {
      ok = typeof context.confirm === 'function'
        ? Boolean(await context.confirm(opts))
        : Boolean(globalThis.confirm?.(`${opts.message}\n\n${opts.question}`));
    } catch { ok = false; }
    if (disposed) return;
    if (ok) {
      selected = 1;
      section = 'parcela';
      await act('reset', {});
    }
  }

  // Solo se llama desde el «click» del botón: nunca desde timers, avisos ni respuestas.
  async function onAsk() {
    if (disposed || askBusy || !canAsk()) return;
    const payload = buildAsk(state); // síncrono: el gesto sigue vigente
    if (!payload) return;
    askBusy = true;
    ui.ask.disabled = true;
    setAskStatus('Enviando…', 'pending');
    try {
      const result = await context.askIris(payload);
      if (disposed) return;
      const out = askOutcome(result);
      setAskStatus(out.text, out.kind);
      if (out.kind === 'sent') {
        burstUntil = Date.now() + BURST_MS;
        syncLoops();
      }
    } catch (error) {
      if (disposed) return;
      const out = askErrorOutcome(error);
      setAskStatus(out.text, out.kind);
    } finally {
      askBusy = false;
      if (ui.ask) ui.ask.disabled = !buildAsk(state);
    }
  }

  function setAskStatus(text, kind) {
    if (!ui.askStatus) return;
    ui.askStatus.textContent = text;
    ui.askStatus.dataset.kind = kind;
  }

  // ------------------------------------------------------------ datos

  function setState(next) {
    const prevAuto = state ? sumValues(state.auto_collected) : 0;
    state = next;
    stateSeq++;
    offset = (Number(next.now_ms) || Date.now()) - Date.now();
    const auto = sumValues(next.auto_collected);
    if (auto > prevAuto && !busy) {
      showBanner(`La Cesta paciente recogió ${auto} ${auto === 1 ? 'cosecha' : 'cosechas'} mientras no mirabas.`, 'ok');
    }
    context.setBrief?.(briefText(next));
  }

  function briefText(s) {
    const c = counts(s);
    return `Huerto: ${c.ready} listas, ${c.growing} creciendo, ${c.empty} vacías, ${s.coins} monedas`;
  }

  async function syncNotices() {
    if (!canListNotices() || disposed) return;
    const seq = stateSeq;
    try {
      const list = await context.scheduledNotices();
      if (disposed) return;
      const next = new Map();
      if (Array.isArray(list)) for (const n of list) if (n && typeof n.key === 'string' && Number.isFinite(n.at)) next.set(n.key, n.at);
      notices = next;
      if (seq === stateSeq) noticesSeq = seq;
      render();
    } catch { /* sin lista: solo no se muestra la hora del aviso */ }
  }

  async function refresh() {
    if (disposed || !ui.root) return;
    if (!canCall()) {
      showBanner('Esta versión de IRIS es antigua para esta app. Actualiza IRIS para usar el huerto.', 'error');
      return;
    }
    const my = ++gen;
    lastPoll = Date.now();
    try {
      const res = await context.call('get_state', {});
      if (disposed || my !== gen) return;
      if (!res || !Array.isArray(res.plots)) throw new Error('respuesta inesperada');
      const first = !state;
      if (first) { ui.root.dataset.loaded = 'true'; showBanner(''); }
      setState(res);
      render();
      if (pendingNav) { const nav = pendingNav; pendingNav = null; applyNavigate(nav); }
      void syncNotices();
    } catch (err) {
      if (disposed || my !== gen) return;
      if (!state) {
        ui.banner.hidden = false;
        ui.banner.dataset.kind = 'error';
        ui.banner.replaceChildren(
          h('span', { text: `No se pudo abrir el huerto: ${String(err?.message || err).slice(0, 140)}. ` }),
          h('button', { type: 'button', class: 'hi-link', onclick: () => void refresh() }, 'Reintentar'),
        );
      }
    }
  }

  function tick() {
    if (disposed || !visible || !state) return;
    const now = Date.now();
    renderOverview(now);
    let matured = false;
    for (const p of state.plots) if (renderPlot(p, now)) matured = true;
    if (section === 'parcela') {
      const p = state.plots[selected - 1];
      if (p.crop && !p.ready) {
        const sel = ui.panel.querySelector('.hi-detail .hi-muted');
        const rem = liveRemaining(p, offset, now);
        if (sel && rem > 0) sel.textContent = `${STAGE_LABEL[p.stage]} · faltan ${formatRemaining(rem)}`;
      }
    }
    const every = now < burstUntil ? BURST_POLL_MS : POLL_MS;
    if (!busy && (matured || now - lastPoll >= every)) void refresh();
  }

  function syncLoops() {
    const on = visible && !disposed && Boolean(root);
    if (ui.root) ui.root.dataset.visible = String(visible);
    if (on && !tickTimer) tickTimer = setInterval(tick, TICK_MS);
    if (!on && tickTimer) { clearInterval(tickTimer); tickTimer = null; }
    // El sondeo vive dentro del tick (un solo temporizador).
    pollTimer = null;
  }

  function applyNavigate(nav) {
    if (!nav || disposed || !ui.root) return false;
    if (nav.plot) { selected = nav.plot; section = 'parcela'; }
    if (nav.section) section = nav.section;
    render();
    if (nav.plot) plotView[nav.plot]?.main.focus();
    else if (nav.section) ui.tabs.querySelector(`[data-section="${section}"]`)?.focus();
    if (!state) void refresh();
    return true;
  }

  function onAbort() { controller.dispose(); }

  const controller = {
    mount(node) {
      if (disposed || root) return;
      root = node;
      root.append(build());
      showBanner('Cargando el huerto…', 'info');
      visible = typeof context.isVisible === 'function' ? Boolean(context.isVisible()) : true;
      syncLoops();
      context.signal?.addEventListener?.('abort', onAbort, { once: true });
      // navigate() puede llegar antes de mount o mientras carga: se aplica al tener estado.
      void refresh();
    },
    navigate(payload) {
      // openApp('huerto-de-iris', { plot }) entrega una copia cuando la ventana carga.
      if (disposed) return false;
      const nav = parseNavigate(payload);
      if (!nav) {
        if (ui.root) showBanner('No se pudo abrir ese lugar del huerto.', 'error');
        return false;
      }
      if (!root || !state) { pendingNav = nav; return true; }
      return applyNavigate(nav);
    },
    refresh() {
      if (disposed) return Promise.resolve();
      return refresh();
    },
    setVisibility(v) {
      const next = Boolean(v && typeof v === 'object' ? v.visible : v);
      if (next === visible || disposed) return;
      visible = next;
      syncLoops();
      if (visible) void refresh();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      ui.dataTools?.dispose();
      visible = false;
      gen += 1;
      if (tickTimer) clearInterval(tickTimer);
      tickTimer = null;
      pollTimer = null;
      context.signal?.removeEventListener?.('abort', onAbort);
      pendingNav = null;
      if (root) root.replaceChildren();
      root = null;
      for (const k of Object.keys(ui)) delete ui[k];
      plotView.length = 0;
      state = null;
    },
    // Solo para pruebas locales (no forma parte del contrato de IRIS).
    _debug: {
      get renders() { return renders; },
      get selected() { return selected; },
      get section() { return section; },
      get timers() { return Number(Boolean(tickTimer)) + Number(Boolean(pollTimer)); },
      get state() { return state; },
      get appId() { return APP_ID; },
      get crops() { return CROP_IDS.slice(); },
    },
  };
  return controller;
}
