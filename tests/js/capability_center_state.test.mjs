import assert from 'node:assert/strict';
import test from 'node:test';

import {
    ENFORCEMENT_LABELS,
    capabilityCounts,
    groupCapabilities,
    normalizeCapabilitySnapshot,
} from '../../face/js/capability_center_state.js';

test('normalizes permission modes and runtime truth without inventing state', () => {
    const snapshot = normalizeCapabilitySnapshot({
        policy: {
            capabilities: [
                { id: 'camera.capture', label: 'Cámara', category: 'sensors', category_label: 'Sensores', mode: 'deny', runtime_enabled: true, tool_gate: { mapped: 1, enabled: 1, status: 'active' } },
                { id: 'files.read', label: 'Leer', category: 'data', category_label: 'Datos', mode: 'invalid' },
            ],
        },
        tools: [{ name: 'vision', enabled: true, source: 'builtin' }],
    });

    assert.equal(snapshot.capabilities[0].runtimeEnabled, true);
    assert.deepEqual(snapshot.capabilities[0].toolGate, { mapped: 1, enabled: 1, status: 'active' });
    assert.equal(snapshot.capabilities[1].runtimeEnabled, null);
    assert.equal(snapshot.capabilities[1].mode, 'ask');
    assert.deepEqual(snapshot.counts, { deny: 1, ask: 1, allow: 0 });
    assert.equal(snapshot.toolSummary.enabled, 1);
});

test('counts and groups preserve backend order', () => {
    const rows = [
        { id: 'one', category: 'sensors', categoryLabel: 'Sensores', mode: 'allow' },
        { id: 'two', category: 'data', categoryLabel: 'Datos', mode: 'ask' },
        { id: 'three', category: 'sensors', categoryLabel: 'Sensores', mode: 'deny' },
    ];

    assert.deepEqual(capabilityCounts(rows), { deny: 1, ask: 1, allow: 1 });
    assert.deepEqual(groupCapabilities(rows).map((group) => [group.id, group.items.length]), [
        ['sensors', 2],
        ['data', 1],
    ]);
});

test('offers only the modes Core lists and says who applies each permission', () => {
    const snapshot = normalizeCapabilitySnapshot({
        policy: {
            capabilities: [
                { id: 'terminal.execute', mode: 'allow', modes: ['allow', 'deny'], enforcement: 'engine' },
                { id: 'agents.delegate', mode: 'ask', modes: ['deny', 'ask', 'allow'], enforcement: 'both' },
                { id: 'engine.only', mode: 'allow', modes: [], enforcement: 'info' },
                { id: 'old.core', mode: 'deny' },
                { id: 'odd.values', mode: 'deny', modes: ['deny', 'maybe'], enforcement: 'somebody' },
            ],
        },
    });
    const byId = Object.fromEntries(snapshot.capabilities.map(row => [row.id, row]));

    assert.deepEqual(byId['terminal.execute'].modes, ['deny', 'allow']);  // display order, never «Preguntar»
    assert.equal(byId['terminal.execute'].enforcement, 'engine');
    assert.deepEqual(byId['agents.delegate'].modes, ['deny', 'ask', 'allow']);
    assert.equal(byId['agents.delegate'].enforcement, 'both');
    assert.deepEqual(byId['engine.only'].modes, []);  // informative: no selector
    assert.equal(byId['engine.only'].enforcement, 'info');
    assert.deepEqual(byId['old.core'].modes, ['deny', 'ask', 'allow']);  // a Core that does not say
    assert.equal(byId['old.core'].enforcement, 'iris');
    assert.deepEqual(byId['odd.values'].modes, ['deny']);
    assert.equal(byId['odd.values'].enforcement, 'iris');
    assert.equal(ENFORCEMENT_LABELS.engine.label, 'Motor de IA');
    for (const meta of Object.values(ENFORCEMENT_LABELS)) assert.doesNotMatch(`${meta.label} ${meta.title}`, /hermes/i);
});

test('carries the notice Core gives for «Permitir», and none when Core gives none', async () => {
    const snapshot = normalizeCapabilitySnapshot({
        policy: {
            capabilities: [
                { id: 'connectors.cloud', mode: 'deny', modes: ['deny', 'allow'], enforcement: 'engine',
                  allow_notice: '  Tus datos pasan por Nous.  ' },
                { id: 'files.read', mode: 'allow' },
            ],
        },
    });
    assert.equal(snapshot.capabilities[0].allowNotice, 'Tus datos pasan por Nous.');
    assert.equal(snapshot.capabilities[1].allowNotice, '');

    // The window says it when the person picks «Permitir»; the generic sentence stays otherwise.
    const { readFile } = await import('node:fs/promises');
    const source = await readFile(new URL('../../face/js/capability_center.js', import.meta.url), 'utf8');
    assert.match(source, /row\.allowNotice \|\| `Permitir \$\{row\.label\} no activa sensores/);
});
