import test from 'node:test';
import assert from 'node:assert/strict';

import {
    commandCenterSummary,
    gatewayViewFromProbe,
    moduleStateView,
} from '../../face/js/command_center_state.js';

test('Gateway requires a healthy /health response before showing online', () => {
    const healthy = gatewayViewFromProbe({ running: true, healthy: true });
    const occupied = gatewayViewFromProbe({ running: true, healthy: false, health_error: 'invalid service' });
    const stopped = gatewayViewFromProbe({ running: false, healthy: false });
    const remote = gatewayViewFromProbe({ managed: false, running: true, healthy: true });

    assert.equal(healthy.state, 'online');
    assert.equal(healthy.action, 'restart');
    assert.equal(occupied.state, 'attention');
    assert.equal(occupied.action, 'probe');
    assert.equal(stopped.state, 'offline');
    assert.equal(stopped.action, 'start');
    assert.equal(remote.state, 'online');
    assert.equal(remote.action, 'probe');
});

test('while the engine starts by itself nothing asks to start it', () => {
    for (const engineState of ['starting', 'restarting']) {
        for (const report of [{ running: false, healthy: false }, { running: true, healthy: false }]) {
            const view = gatewayViewFromProbe(report, { engineState });
            assert.equal(view.state, 'starting');
            assert.equal(view.action, 'probe');
            assert.match(view.label, /Preparando la IA/);
        }
        assert.equal(gatewayViewFromProbe({ running: true, healthy: true }, { engineState }).state, 'online');
    }
    // Needs the person, or nobody supervises it: as before.
    for (const engineState of ['', 'off', 'failed', 'setup', 'ai']) {
        assert.equal(gatewayViewFromProbe({ running: false, healthy: false }, { engineState }).action, 'start');
    }
    // Alive but slow to answer (its first reply): at work, not stopped. A real silence is the supervisor's to tell.
    for (const running of [true, false]) {  // an installed IRIS says running: false for it
        const view = gatewayViewFromProbe({ running, healthy: false }, { engineState: 'ready' });
        assert.deepEqual([view.state, view.action], ['busy', 'probe']);
    }
    assert.equal(gatewayViewFromProbe({ running: true, healthy: false }, { engineState: 'unresponsive' }).state, 'attention');
    assert.equal(commandCenterSummary({ runtimeConnected: true, gatewayState: 'busy' }).label, 'La IA está ocupada');
    assert.deepEqual(moduleStateView('gateway', 'busy'), { word: 'Ocupada', tone: 'busy' });
    assert.equal(commandCenterSummary({ runtimeConnected: true, gatewayState: 'starting' }).label, 'Preparando la IA…');
    assert.deepEqual(moduleStateView('gateway', 'starting'), { word: 'Preparando', tone: 'busy' });
});

test('Command Center never claims to be live while Core is disconnected', () => {
    assert.deepEqual(
        commandCenterSummary({ runtimeConnected: false, gatewayState: 'online' }),
        { state: 'offline', label: 'Reconectando' },
    );
    assert.deepEqual(
        commandCenterSummary({ runtimeConnected: true, gatewayState: 'online' }),
        { state: 'online', label: 'Todo listo' },
    );
    assert.deepEqual(
        commandCenterSummary({ runtimeConnected: true, gatewayState: 'offline' }),
        { state: 'ready', label: 'IRIS OS abierto · IA sin conexión' },
    );
});

test('a section says how it stands in plain words, and only real problems ask for a look', () => {
    assert.deepEqual(moduleStateView('chat', 'online'), { word: 'Conectado', tone: 'ok' });
    assert.deepEqual(moduleStateView('chat', 'offline'), { word: 'Sin conexión', tone: 'error' });
    // The window closed or not installed and the camera off are choices of the person.
    for (const [key, state] of [['companion', 'ready'], ['companion', 'optional'], ['camera', 'optional'], ['devices', 'optional']]) {
        assert.equal(moduleStateView(key, state).tone, 'idle', `${key} ${state}`);
        assert.ok(moduleStateView(key, state).word, `${key} ${state}`);
    }
    // What has no state (Accesos rápidos, Configuración rápida) shows none.
    assert.deepEqual(moduleStateView('settings', 'local'), { word: '', tone: 'idle' });
    assert.deepEqual(moduleStateView('chat', 'algo-nuevo'), { word: '', tone: 'idle' });
});
