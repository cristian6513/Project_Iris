import assert from 'node:assert/strict';
import test from 'node:test';

import { readFileSync } from 'node:fs';

import { formatCronSchedule, routineErrorText, routineTimeText } from '../../face/js/routines_state.js';

test('Routines prefers the display text returned by current Hermes cron jobs', () => {
    assert.equal(formatCronSchedule({
        schedule: { kind: 'once', run_at: '2026-08-27T17:40:00-05:00', display: 'once at 2026-08-27 17:40' },
        schedule_display: 'once at 2026-08-27 17:40',
    }), 'once at 2026-08-27 17:40');
});

test('Routines never renders a structured schedule as object Object', () => {
    assert.equal(formatCronSchedule({
        schedule: { kind: 'interval', run_at: '2026-09-01T09:00:00Z' },
    }), 'interval · 2026-09-01T09:00:00Z');
    assert.notEqual(formatCronSchedule({ schedule: { times: 2 } }), '[object Object]');
});

test('Routines keeps legacy scalar schedules compatible', () => {
    assert.equal(formatCronSchedule({ cron: '0 9 * * 1-5' }), '0 9 * * 1-5');
    assert.equal(formatCronSchedule({}), 'schedule pendiente');
});

test('a time the engine did not understand is explained in Spanish, with what the person wrote', () => {
    const engine = "Invalid schedule 'mañana a las 8'. Use:\n  - Interval: '30m', 'every 30m', 'every 2h' (recurring)";
    const text = routineErrorText(engine);
    assert.match(text, /No entendí cuándo.*«mañana a las 8».*every day at 9:00/);
    assert.doesNotMatch(text, /Invalid|Interval/);
    const zero = 'Esa rutina se repetiría sin parar y gastaría tu IA. Escribe cada cuánto debe repetirse.'; // core/hermes_cron.py
    for (const other of ['No pude crear la rutina. Vuelve a intentarlo.', zero, '']) assert.equal(routineErrorText(other), other);
});

test('the next run is a date a person reads, never microseconds', () => {
    const iso = '2026-12-22T15:12:12.109046-05:00';
    assert.equal(routineTimeText(iso), new Date(iso).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' }));
    assert.doesNotMatch(routineTimeText(iso), /109046|T15/);
    for (const other of ['mañana', '2026-99-99T99:99', '']) assert.equal(routineTimeText(other), other);
});

test('a failed action keeps its reason after the list reloads, and the list stays', () => {
    // loadRoutines() clears its own error; the action's reason lives apart (2026-12-22: the form closed in silence).
    const source = readFileSync(new URL('../../face/js/hermes_activity.js', import.meta.url), 'utf8');
    const method = (name, next) => source.slice(source.indexOf(`    async ${name}(`), source.indexOf(`    ${next}(`));
    const load = method('loadRoutines', 'async loadCronOutputs');
    const run = method('_runCronAction', 'async _speakCronOutput');
    assert.ok(load.length > 500 && run.length > 2000);
    assert.doesNotMatch(load, /_cronActionError/);
    assert.doesNotMatch(run, /_cronError/);
    assert.equal(run.match(/_cronActionError = (?:routineErrorText\()?errorText\(/g)?.length, 4);
});
