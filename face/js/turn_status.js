/**
 * «Pensando…» and «Detener» above the chat box, while Iris answers.
 *
 * A long reply showed no sign of life and could not be stopped: on 2026-12-02 she spent more than
 * fifteen minutes in the console inside one answer. Core says when each turn starts and ends
 * (`turn_started`, `turn_ended`), and `hello` brings the ones still open, so the bar cannot stay
 * behind after a reload or a lost connection. Turns run one at a time, in the order they came:
 * the oldest open one is the one she is on, and the rest wait.
 *
 * «Detener» stops that reply only. A background task has its own bar and its own «Cancelar»
 * (background_task_bar.js); this one never touches it.
 *
 * It is not a live region: a clock read aloud every second would drown everything else.
 * live_announcer.js says «está pensando», what she is doing, and that the reply was stopped.
 */

import { questionLine } from './chat_attachments.js?v=1';

const LONG_MS = 18000;       // from here on, say that she is still at it and for how long
const STOP_WAIT_MS = 12000;  // Core gives the AI engine a few seconds to stop
const SECOND_CLICK_MS = 800; // a double click must not stop the next message too

/** What each tool means for the person, with the words of the background tasks (core/background_tasks.py). */
const TOOL_STEPS = Object.freeze({
    terminal: 'Usando la consola',
    process: 'Revisando un proceso',
    process_manage: 'Revisando un proceso',
    execute_code: 'Ejecutando código',
    web_search: 'Buscando en la web',
    web_extract: 'Leyendo una página',
    browser_navigate: 'Abriendo una página',
    read_file: 'Leyendo un archivo',
    write_file: 'Escribiendo un archivo',
    patch: 'Editando un archivo',
    search_files: 'Buscando archivos',
    skill_view: 'Consultando una habilidad',
    skills_list: 'Consultando las habilidades',
    todo: 'Organizando los pasos',
    todo_list: 'Organizando los pasos',
    vision_analyze: 'Mirando una imagen',
    image_generate: 'Creando una imagen',
    computer_use: 'Usando el equipo',
    delegate_task: 'Trabajando con un ayudante',
    cronjob: 'Preparando una tarea programada',
    cronjob_manage: 'Preparando una tarea programada',
    memory: 'Consultando la memoria',
    session_search: 'Buscando en conversaciones anteriores',
});
const TOOL_RUNNING = new Set(['running', 'tool.started']);

/** «Usando la consola»; an unknown name means nothing to the person, so it is not shown. */
export function toolStep(tool) {
    const name = String(tool ?? '').trim();
    if (!name || name.startsWith('_')) return '';
    return TOOL_STEPS[name] || (name.startsWith('browser_') ? 'Usando el navegador' : 'Usando una herramienta');
}

/** 1:20, 12:05, 1:02:03. */
export function clockText(ms) {
    const seconds = Math.max(0, Math.floor(ms / 1000));
    const two = (value) => String(value).padStart(2, '0');
    const [hours, minutes] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60];
    return hours ? `${hours}:${two(minutes)}:${two(seconds % 60)}` : `${minutes}:${two(seconds % 60)}`;
}

/** What the chat says once Core confirms that the person stopped the reply; `asked` when others wait. */
export function stoppedNotice({ replied = false, acted = false } = {}, name = 'Iris', asked = '') {
    if (replied) return 'Detuviste la voz. La respuesta completa queda en el chat.';
    const what = asked ? `la respuesta a «${asked}»` : 'esta respuesta';
    return `Detuviste ${what}. Tu mensaje sigue en el chat${acted ? `; lo que ${name} ya hizo no se deshace` : ''}.`;
}

const excerpt = (text) => {
    const line = questionLine(text);
    return line.length > 40 ? `${line.slice(0, 40).trimEnd()}…` : line;
};

/** When a bar above the box takes height from the messages, the last one stays in view. Someone
 * reading further up is left where they are. */
export function keepLastInView(list, Observer = globalThis.ResizeObserver) {
    if (!list || typeof Observer !== 'function') return;
    let atEnd = true;
    list.addEventListener('scroll', () => { atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 24; });
    new Observer(() => { if (atEnd) list.scrollTop = list.scrollHeight; }).observe(list);
}

export class TurnStatusBar {
    /**
     * `host`, `before`: where it lives, as in BackgroundTaskBar. `onStop(turn)` returns false when
     * the order could not be sent. `onFocusLost`: the bar went away with the focus inside.
     */
    constructor({
        host, before = null, doc = globalThis.document, name = () => 'Iris',
        onStop = () => {}, onFocusLost = () => {}, now = () => Date.now(),
        setTimer = (fn, ms) => setTimeout(fn, ms), clearTimer = (id) => clearTimeout(id),
    } = {}) {
        Object.assign(this, { host, before, doc, name, onStop, onFocusLost, now, setTimer, clearTimer });
        this.turns = new Map();  // number → { since, tool, replied, stopping, failed }, oldest first
        this.node = null;
        this.timer = null;
        this.quietUntil = 0;
    }

    /** The turns Core has open (`hello`); none when the connection is lost. */
    reset(turns = []) {
        const stopping = new Map([...this.turns].filter(([, turn]) => turn.stopping));
        this.turns.clear();
        for (const row of Array.isArray(turns) ? turns : []) {
            if (!Number.isInteger(row?.turn)) continue;
            const before = stopping.get(row.turn);
            this.turns.set(row.turn, {
                since: this.now() - Math.max(0, Number(row.elapsed_ms) || 0),
                tool: String(row.tool || ''), replied: row.replied === true,
                stopping: before?.stopping || 0, failed: false,
            });
        }
        this.render();
    }

    started(turn) {
        if (!Number.isInteger(turn) || this.turns.has(turn)) return;
        this.turns.set(turn, { since: this.now(), tool: '', replied: false, stopping: 0, failed: false });
        this.render();
    }

    /** Core closed a turn. Returns the notice of a stopped one: `{ text, mine }`, or null. */
    ended(payload = {}) {
        const turn = this.turns.get(payload.turn);
        const current = this.current?.[0] === payload.turn;
        this.turns.delete(payload.turn);
        if (current && this.current) this.current[1].since = this.now();  // the next one starts now
        if (turn?.stopping) this.quietUntil = this.now() + SECOND_CLICK_MS;
        this.render();
        return payload.stopped === true && turn
            ? { text: stoppedNotice(payload, this.name(), this.current ? turn.asked : ''), mine: Boolean(turn.stopping) }
            : null;
    }

    /** What the person asked in a turn: with others waiting, the notice says which one was stopped. */
    asked(number, text) {
        const turn = this.turns.get(number);
        if (turn) turn.asked = excerpt(text);
    }

    /** A `tool_progress` of an open turn; returns the step to say, once it starts. */
    tool(payload = {}) {
        const turn = this.turns.get(payload.turn);
        const step = toolStep(payload.tool);
        if (!turn || !step) return '';
        const running = TOOL_RUNNING.has(payload.status);
        turn.tool = running ? String(payload.tool) : '';
        this.render();
        return running ? step : '';
    }

    /** Her answer is in the chat: only the voice is left. */
    replied(number) {
        const turn = this.turns.get(number);
        if (!turn) return;
        Object.assign(turn, { replied: true, tool: '' });
        this.render();
    }

    /** The turn she is on: `[number, turn]`. */
    get current() { return this.turns.entries().next().value; }

    stop() {
        const [number, turn] = this.current || [];
        if (!turn || turn.stopping || this.now() < this.quietUntil) return;
        const sent = this.onStop(number) !== false;
        Object.assign(turn, { stopping: sent ? this.now() : 0, failed: !sent });
        this.render();
    }

    /** The two lines, and whether «Detener» can be pressed. */
    view() {
        const [, turn] = this.current;
        const now = this.now();
        if (turn.stopping && now - turn.stopping >= STOP_WAIT_MS) Object.assign(turn, { stopping: 0, failed: true });
        const name = this.name();
        const step = toolStep(turn.tool);
        const elapsed = now - turn.since;
        let title = step ? `${step}…` : 'Pensando…';
        if (turn.replied) title = `${name} está hablando`;
        else if (elapsed >= LONG_MS) title = [`${name} sigue trabajando`, step, clockText(elapsed)].filter(Boolean).join(' ·\u00a0');
        const waiting = this.turns.size - 1;
        let hint = 'Lo que escribas ahora esperará a que termine.';
        if (waiting === 1) hint = 'Un mensaje espera a que termine.';
        else if (waiting > 1) hint = `${waiting} mensajes esperan a que termine.`;
        if (turn.stopping) return { state: 'stopping', title: 'Deteniendo…', hint };
        if (turn.failed) hint = 'Todavía no se detiene. Puedes volver a intentarlo.';
        return { state: turn.replied ? 'speaking' : 'running', title, hint };
    }

    render() {
        if (this.timer !== null) this.clearTimer(this.timer);
        this.timer = null;
        if (!this.current) { this._remove(); return; }
        this.node ??= this._build();
        const { state, title, hint } = this.view();
        this.node.dataset.state = state;
        write(this.title, title);
        write(this.hint, hint);
        // Not `disabled`: the focus would jump away from the button just pressed.
        this.button.setAttribute('aria-disabled', String(state === 'stopping'));
        if (!this.node.parentElement && this.host) {
            if (this.before && this.before.parentElement === this.host) this.host.insertBefore(this.node, this.before);
            else this.host.append(this.node);
        }
        this.timer = this.setTimer(() => { this.timer = null; this.render(); }, 1000);
    }

    _remove() {
        if (!this.node) return;
        const focused = this.node.contains(this.doc.activeElement);
        this.node.remove();
        this.node = null;
        if (focused) this.onFocusLost();
    }

    _build() {
        const make = (tag, className) => Object.assign(this.doc.createElement(tag), { className });
        const node = make('div', 'background-task-bar turn-status');
        node.setAttribute('role', 'group');
        node.setAttribute('aria-label', 'Respuesta en curso');
        const pulse = make('span', 'background-task-pulse');
        pulse.setAttribute('aria-hidden', 'true');
        const copy = make('div', 'background-task-copy');
        this.title = make('span', 'background-task-text');
        this.hint = make('span', 'background-task-step');
        copy.append(this.title, this.hint);
        this.button = make('button', 'background-task-cancel');
        this.button.type = 'button';
        this.button.textContent = 'Detener';
        this.button.setAttribute('aria-label', 'Detener esta respuesta');
        this.button.addEventListener('click', () => this.stop());
        node.append(pulse, copy, this.button);
        return node;
    }
}

const write = (node, text) => { if (node.textContent !== text) node.textContent = text; };
