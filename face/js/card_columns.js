/**
 * Cards of different heights in columns, without holes under the short ones (2026-12-26).
 *
 * CSS places a grid by rows: a short card leaves a hole until the next row, up to 400 px in Ajustes.
 * Here each card starts where the previous one of its column ends. A card with `data-card-wide`
 * takes the whole width and starts a new group. The cards stay where they are in the document, so
 * the keyboard and the screen reader keep the order of the markup.
 *
 * The columns are chosen when the window opens or changes width, and stay while the person uses it:
 * opening a detail pushes only the cards below. With one column, or without ResizeObserver, the
 * page's own CSS rules.
 */
const SETTLING_MS = 2500; // cards that fill in from Core just after the window opens
const FREE_CARDS = 9; // up to 3^9 arrangements are compared; beyond that, tallest first

/** The column of each card: the first ones side by side, the others where the columns end level. */
export function chooseColumns(heights, count, gap = 12) {
    const columns = heights.map((_, index) => (index < count ? index : -1));
    if (count < 2) return heights.map(() => 0);
    const totals = Array.from({ length: count }, (_, column) => (column < heights.length ? heights[column] + gap : 0));
    const free = heights.map((height, index) => index).slice(count);
    if (free.length > FREE_CARDS) {
        for (const index of [...free].sort((a, b) => heights[b] - heights[a] || a - b)) {
            const column = totals.indexOf(Math.min(...totals));
            columns[index] = column; totals[column] += heights[index] + gap;
        }
        return columns;
    }
    let best = null, tallest = Infinity;
    const current = [];
    const place = (position) => {
        const height = Math.max(...totals);
        if (height >= tallest) return;
        if (position === free.length) { best = [...current]; tallest = height; return; }
        for (let column = 0; column < count; column++) {
            totals[column] += heights[free[position]] + gap; current[position] = column;
            place(position + 1);
            totals[column] -= heights[free[position]] + gap;
        }
        current.length = position;
    };
    place(0);
    free.forEach((index, position) => { columns[index] = best[position]; });
    return columns;
}

export class CardColumns {
    constructor(grid, { minWidth = 340, max = 3, gap = 12, level = 90, now = () => performance.now(),
        Observer = globalThis.ResizeObserver, frame = (run) => requestAnimationFrame(run) } = {}) {
        Object.assign(this, { grid, minWidth, max, gap, level, now, frame });
        this.columns = new Map(); this.count = 0; this.shownAt = null; this.used = false; this.waiting = false;
        if (!grid || !Observer) return;
        const use = () => { this.used = true; };
        grid.addEventListener('pointerdown', use, true); grid.addEventListener('keydown', use, true);
        this.observer = new Observer(() => this.request());
        this.observer.observe(grid);
        for (const card of grid.children) this.observer.observe(card);
    }

    request() {
        if (this.waiting) return;
        this.waiting = true;
        this.frame(() => { this.waiting = false; this.layout(); });
    }

    layout() {
        const { grid, gap } = this, width = grid.clientWidth;
        if (!width) { this.shownAt = null; return; }
        if (this.shownAt === null) { this.shownAt = this.now(); this.used = false; this.columns.clear(); }
        const count = Math.max(1, Math.min(this.max, Math.floor((width + gap) / (this.minWidth + gap))));
        const cards = [...grid.children].filter((card) => card.offsetParent !== null || card.offsetHeight > 0);
        if (count !== this.count) { this.columns.clear(); this.count = count; }
        if (count === 1) {
            grid.classList.remove('is-card-columns');
            for (const card of cards) Object.assign(card.style, { gridColumn: '', gridRow: '', alignSelf: '' });
            return;
        }
        grid.classList.add('is-card-columns');
        grid.style.setProperty('--card-columns', String(count));
        const wide = (card) => card.hasAttribute('data-card-wide');
        for (const card of cards) { card.style.alignSelf = 'start'; if (wide(card)) card.style.gridColumn = '1 / -1'; }
        const heights = new Map(cards.map((card) => [card, Math.ceil(card.offsetHeight)]));
        const settling = !this.used && this.now() - this.shownAt < SETTLING_MS;
        let top = 1, group = [];
        const close = () => {
            if (!group.length) return;
            if (settling || group.some((card) => !this.columns.has(card))) {
                chooseColumns(group.map((card) => heights.get(card)), count, gap)
                    .forEach((column, index) => this.columns.set(group[index], column));
            }
            const ends = Array(count).fill(top), last = [];
            for (const card of group) {
                const column = this.columns.get(card), height = heights.get(card);
                card.style.gridColumn = String(column + 1);
                card.style.gridRow = `${ends[column]} / span ${height}`;
                last[column] = { card, start: ends[column] }; ends[column] += height + gap;
            }
            const end = Math.max(...ends);
            // Columns that end almost level end level.
            last.forEach((item, column) => {
                if (!item || ends[column] === end || end - ends[column] > this.level) return;
                item.card.style.alignSelf = 'stretch';
                item.card.style.gridRow = `${item.start} / span ${end - gap - item.start}`;
            });
            top = end; group = [];
        };
        for (const card of cards) {
            if (!wide(card)) { group.push(card); continue; }
            close();
            card.style.gridRow = `${top} / span ${heights.get(card)}`; top += heights.get(card) + gap;
        }
        close();
    }

    dispose() { this.observer?.disconnect(); }
}
