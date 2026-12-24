function clean(value = '') {
    return String(value ?? '').trim();
}

export function formatCronSchedule(job = {}) {
    const explicit = clean(job.schedule_display);
    if (explicit) return explicit;

    const schedule = job.schedule;
    if (schedule && typeof schedule === 'object' && !Array.isArray(schedule)) {
        const display = clean(schedule.display);
        if (display) return display;
        const kind = clean(schedule.kind);
        const runAt = clean(schedule.run_at || schedule.runAt || schedule.at);
        if (kind && runAt) return `${kind} · ${runAt}`;
        if (runAt) return runAt;
        const expression = clean(schedule.expression || schedule.cron || schedule.value);
        if (expression) return expression;
        if (kind) return kind;
    }

    for (const candidate of [schedule, job.cron, job.when, job.repeat, job.next_run]) {
        if (candidate === null || candidate === undefined || candidate === '') continue;
        if (typeof candidate === 'string' || typeof candidate === 'number') {
            const value = clean(candidate);
            if (value) return value;
        }
        if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) {
            const value = clean(candidate.display || candidate.expression || candidate.value);
            if (value) return value;
        }
    }
    return 'schedule pendiente';
}

/** The engine explains a schedule it did not understand in English; the person needs one example to copy. */
export function routineErrorText(message = '') {
    const text = clean(message);
    if (/^(invalid|unknown|unsupported|missing)\b.*\b(schedule|duration|interval|cron)\b/i.test(text)) {
        const wrote = /'([^']{1,60})'/.exec(text)?.[1];
        return `No entendí cuándo debe ejecutarse${wrote ? ` («${wrote}»)` : ''}. Escríbelo en inglés, por ejemplo: `
            + 'every 1h (cada hora), every day at 9:00 (todos los días a las 9) o in 30m (una vez, en 30 minutos).';
    }
    return text;
}

/** A date as the person reads it, in this computer's time zone; any other text stays as it is. */
export function routineTimeText(value = '') {
    const text = clean(value);
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(text)) return text;
    const date = new Date(text);
    return Number.isNaN(date.getTime()) ? text : date.toLocaleString([], { dateStyle: 'short', timeStyle: 'short' });
}
