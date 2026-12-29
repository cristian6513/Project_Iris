import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { errorText } from '../../face/js/error_text.js';
import { CAMERA_ERROR_MESSAGES, attachCameraPreview, cameraErrorReason, hasLiveCameraStream } from '../../face/js/camera_preview.js';

const sources = Object.fromEntries(['panel', 'hermes_activity', 'app'].map(name =>
    [name, fs.readFileSync(new URL('../../face/js/' + name + '.js', import.meta.url), 'utf8')]));
function method(file, name, dependencies = {}) {
    const block = sources[file].match(new RegExp('^    (?:async )?' + name + '\\([^]*?^    \\}', 'm'))?.[0];
    assert.ok(block, name);
    return new Function(...Object.keys(dependencies), 'return ({' + block.trim() + '})')(...Object.values(dependencies))[name];
}
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
const tick = () => new Promise(resolve => setImmediate(resolve));
function stream() {
    const track = Object.assign(new EventTarget(), { readyState: 'live', stops: 0,
        stop() { this.readyState = 'ended'; this.stops++; } });
    return { getTracks: () => [track], getVideoTracks: () => [track], track };
}
function video() {
    return { srcObject: null, paused: true, readyState: 0, plays: 0,
        play() { this.paused = false; this.readyState = 2; this.plays++; return Promise.resolve(); },
        pause() { this.paused = true; } };
}
function panelHarness() {
    const requests = [], events = [], button = {}, document = { visibilityState: 'visible', getElementById: () => button };
    const deps = { document, attachCameraPreview, hasLiveCameraStream, CustomEvent, CAMERA_ERROR_MESSAGES, cameraErrorReason,
        navigator: { mediaDevices: { getUserMedia() { const d = deferred(); requests.push(d); return d.promise; } } },
        window: { dispatchEvent: e => events.push({ type: e.type, detail: e.detail }) } };
    const state = { videoEl: video(), camStream: null, camActive: false, camStarting: false,
        _cameraConsumers: new Set(), _cameraRequestToken: 0, releases: 0, kills: 0,
        requestCameraLease: async () => true, releaseCameraLease() { this.releases++; },
        onCameraKillSwitch() { this.kills++; }, _setModuleStatus() {}, messages: [], cameraError: '',
        addMessage(role, text) { this.messages.push(text); } };
    for (const name of ['showCamera', 'toggleCamera', 'acquireCamera', 'releaseCamera', '_startCamera', '_stopCamera', '_syncCameraControls',
        '_isPhotoOnlyConsumer', 'wantsCameraAnalysis']) state[name] = method('panel', name, deps);
    return { state, requests, events, document, button };
}

test('reopening a paused preview resumes the same stream', async () => {
    const v = video(), s = stream();
    assert.equal(await attachCameraPreview(v, s), true);
    v.pause();
    assert.equal(await attachCameraPreview(v, s), true);
    assert.equal(v.plays, 2); assert.equal(v.srcObject, s); assert.equal(s.track.stops, 0);
    await attachCameraPreview(v, null);
    assert.equal(v.srcObject, null); assert.equal(s.track.stops, 0);
});

test('aborted video playback leaves capture owned by its consumers', async () => {
    const v = video(), s = stream(); v.play = async () => { throw new Error('AbortError'); };
    assert.equal(await attachCameraPreview(v, s), false);
    assert.equal(hasLiveCameraStream(s), true);
});

test('camera launcher opens an existing view without disabling Vision Assistant', async () => {
    const h = panelHarness(), s = stream();
    const start = h.state.showCamera(); await tick(); h.requests[0].resolve(s); await start;
    h.state.videoEl.pause(); await h.state.showCamera();
    assert.equal(h.requests.length, 1); assert.equal(h.state.kills, 0);
    assert.equal(h.state.videoEl.paused, false); assert.equal(h.state.camStream, s);
    await h.state.toggleCamera();
    assert.equal(h.state.kills, 1); assert.equal(s.track.stops, 1);
});

test('panel and assistant share one pending hardware request', async () => {
    const h = panelHarness(), s = stream();
    const a = h.state.acquireCamera('panel'), b = h.state.acquireCamera('vision-assistant');
    await tick(); assert.equal(h.requests.length, 1);
    h.requests[0].resolve(s); assert.deepEqual(await Promise.all([a, b]), [s, s]);
    h.state.releaseCamera('panel'); assert.equal(s.track.stops, 0);
    h.state.releaseCamera('vision-assistant'); assert.equal(s.track.stops, 1);
});

test('a late permission result cannot replace or stop a newer capture', async () => {
    const h = panelHarness(), old = stream(), current = stream();
    const first = h.state.acquireCamera('panel'); await tick();
    h.state._stopCamera();
    const second = h.state.acquireCamera('panel'); await tick();
    h.requests[1].resolve(current); await second;
    h.requests[0].resolve(old); assert.equal(await first, null);
    assert.equal(h.state.camStream, current); assert.equal(h.state.videoEl.srcObject, current);
    assert.equal(current.track.stops, 0); assert.equal(old.track.stops, 1);
    assert.equal(h.state.releases, 1); assert.ok(h.state._cameraConsumers.has('panel'));
});

test('permission accepted after the browser hides does not retain a camera', async () => {
    const h = panelHarness(), s = stream(); const start = h.state.acquireCamera('panel');
    await tick(); h.document.visibilityState = 'hidden'; h.requests[0].resolve(s); await start;
    assert.equal(s.track.stops, 1); assert.equal(h.state.camActive, false);
});

test('closing a camera preview leaves capture alive; explicit close releases its consumer', () => {
    const s = stream(), v = video(); v.srcObject = s;
    const state = { _cameraStream: s, panel: { querySelector: () => v }, released: [], releaseCamera(k) { this.released.push(k); } };
    const stop = method('hermes_activity', '_stopCameraPreview', { attachCameraPreview });
    stop.call(state); assert.deepEqual(state.released, []); assert.equal(s.track.stops, 0);
    assert.equal(v.srcObject, null);
    stop.call(state, { release: true }); assert.deepEqual(state.released, ['os-camera']);
});

function settingsHarness() {
    const requests = [], notified = [];
    const fetch = (url, options) => { const d = deferred(); requests.push({ ...d, url, options }); return d.promise; };
    const state = { _visionSettings: { enabled: false }, _visionEvents: [], _renderVisionAssistant() {},
        onVisionSettingsChanged: x => notified.push(x), _responseError: async () => 'save denied' };
    for (const name of ['applyVisionAssistantState', 'loadVisionAssistant', '_saveVisionSettings']) state[name] = method('hermes_activity', name, { fetch, errorText });
    const reply = data => ({ ok: true, json: async () => data });
    return { state, requests, notified, reply };
}

test('late settings reads cannot turn off a freshly enabled assistant', async () => {
    const h = settingsHarness(), reading = h.state.loadVisionAssistant();
    h.state.applyVisionAssistantState({ enabled: true });
    h.requests[0].resolve(h.reply({ enabled: false })); h.requests[1].resolve(h.reply({ events: [] }));
    await reading; assert.equal(h.state._visionSettings.enabled, true); assert.equal(h.notified.length, 1);
});

test('save keeps the selected checkbox and an older GET cannot end its loading state', async () => {
    const h = settingsHarness(), reading = h.state.loadVisionAssistant(), saving = h.state._saveVisionSettings({ enabled: true });
    assert.equal(h.state._visionSettings.enabled, true); assert.equal(h.notified.length, 0);
    h.requests[0].resolve(h.reply({ enabled: false })); h.requests[1].resolve(h.reply({ events: [] }));
    await reading; assert.equal(h.state._visionLoading, true);
    h.requests[2].resolve(h.reply({ enabled: true, camera_confirmation_granted: true })); await saving;
    assert.equal(h.state._visionLoading, false); assert.equal(h.state._visionSettings.enabled, true);
    assert.equal(h.notified[0].camera_confirmation_granted, true);
    assert.equal(h.state._visionSettings.camera_confirmation_granted, undefined);
    h.state.applyVisionAssistantState({ state: 'observing' });
    assert.equal(h.notified[1].camera_confirmation_granted, undefined);
});

test('a rejected save restores the last confirmed setting', async () => {
    const h = settingsHarness(), saving = h.state._saveVisionSettings({ enabled: true });
    h.requests[0].resolve({ ok: false }); await saving;
    assert.equal(h.state._visionSettings.enabled, false); assert.equal(h.state._visionError, 'save denied');
    assert.equal(h.notified.length, 0);
});

test('mirror controls and rig writes are absent from both runtime surfaces', () => {
    const companion = fs.readFileSync(new URL('../../face/companion/companion.js', import.meta.url), 'utf8');
    const html = fs.readFileSync(new URL('../../face/index.html', import.meta.url), 'utf8');
    assert.doesNotMatch(sources.app + sources.panel + companion + html, /MocapRigger|mocapRigger|IRIS:mirror-mode|mirror-toggle|mirrorMode/);
});

// ── F03: transitions of the shared camera ───────────────────────────────

test('each failure to open the camera keeps its own reason and message', async () => {
    for (const [name, reason] of [['NotAllowedError', 'denied'], ['NotReadableError', 'busy'],
        ['NotFoundError', 'missing'], ['OverconstrainedError', 'missing'], ['TypeError', 'error']]) {
        const h = panelHarness();
        const start = h.state.acquireCamera('panel'); await tick();
        h.requests[0].reject(Object.assign(new Error('x'), { name }));
        assert.equal(await start, null);
        assert.equal(h.state.cameraError, reason, name);
        assert.deepEqual(h.state.messages, [CAMERA_ERROR_MESSAGES[reason]]);
        assert.equal(h.state.camActive, false); assert.equal(h.state._cameraConsumers.size, 0);
        assert.equal(h.state.releases, 1); // the lease granted for this attempt is returned
    }
    assert.equal(cameraErrorReason(null), 'error');
});

test('a refused lease and a camera that ends are told apart, and success clears the reason', async () => {
    const h = panelHarness(); h.state.requestCameraLease = async () => false;
    assert.equal(await h.state.acquireCamera('panel'), null);
    assert.equal(h.state.cameraError, 'lease'); assert.equal(h.requests.length, 0); // no hardware request
    h.state.requestCameraLease = async () => true;
    const s = stream(); const start = h.state.acquireCamera('panel'); await tick();
    h.requests[0].resolve(s); await start;
    assert.equal(h.state.cameraError, '');
    s.track.dispatchEvent(new Event('ended')); // unplugged, or the PC suspended
    assert.equal(h.state.cameraError, 'ended'); assert.equal(h.state.camActive, false);
    assert.equal(h.state.messages.at(-1), CAMERA_ERROR_MESSAGES.ended);
});

test('closing the Camera window releases its consumer; Vision Assistant keeps its own', async () => {
    const h = panelHarness(), s = stream();
    const view = h.state.acquireCamera('os-camera'), assistant = h.state.acquireCamera('vision-assistant');
    await tick(); h.requests[0].resolve(s); await Promise.all([view, assistant]);
    const shell = { _osWindows: new Map([['camera', { el: { remove() {} }, view: { classList: { remove() {} } } }]]),
        _windowViewAnchors: new Map(), _windowLayout: {}, _captureWindowLayout() {}, _saveWindowLayout() {},
        _restoreDesktopFocus() {}, _renderDesktopHome() {}, _syncAppPolling() {},
        panel: { querySelector: () => video() }, releaseCamera: (consumer) => h.state.releaseCamera(consumer) };
    shell._stopCameraPreview = method('hermes_activity', '_stopCameraPreview', { attachCameraPreview });
    method('hermes_activity', '_closeWindow').call(shell, 'camera');
    assert.equal(s.track.stops, 0); // the assistant still uses it
    assert.deepEqual([...h.state._cameraConsumers], ['vision-assistant']);
    h.state.releaseCamera('vision-assistant');
    assert.equal(s.track.stops, 1); // nobody else: the camera turns off
});

test('closing the Camera window with only its own view turns the camera off', async () => {
    const h = panelHarness(), s = stream();
    const view = h.state.acquireCamera('os-camera'); await tick(); h.requests[0].resolve(s); await view;
    const shell = { _osWindows: new Map([['camera', { el: { remove() {} }, view: { classList: { remove() {} } } }]]),
        _windowViewAnchors: new Map(), _windowLayout: {}, _captureWindowLayout() {}, _saveWindowLayout() {},
        _restoreDesktopFocus() {}, _renderDesktopHome() {}, _syncAppPolling() {},
        panel: { querySelector: () => video() }, releaseCamera: (consumer) => h.state.releaseCamera(consumer) };
    shell._stopCameraPreview = method('hermes_activity', '_stopCameraPreview', { attachCameraPreview });
    method('hermes_activity', '_closeWindow').call(shell, 'camera');
    assert.equal(s.track.stops, 1); assert.equal(h.state.camActive, false);
});

// 2026-12-01: a photo Iris asked for (or the chat's camera button) opened the camera, the
// local analysis started too and its failure showed «La cámara sigue activa; no se pudo
// preparar el análisis local.» A one-shot photo now never asks for the analysis.

test('a camera opened only for a photo does not ask for the local analysis', async () => {
    const { snapshotConsumer } = await import('../../face/js/vision_snapshot.js');
    const h = panelHarness(), s = stream();
    const photo = h.state.acquireCamera(snapshotConsumer('r1')); await tick();
    h.requests[0].resolve(s); assert.equal(await photo, s);
    const started = h.events.find(({ type }) => type === 'IRIS:camera-started');
    assert.equal(started.detail.analysis, false);
    assert.equal(h.events.some(({ type }) => type === 'IRIS:camera-analysis-wanted'), false);
    assert.equal(h.state.wantsCameraAnalysis(), false);
    h.state.releaseCamera(snapshotConsumer('r1'));
    assert.equal(s.track.stops, 1); // the photo was the only consumer
});

test('the panel, Vision Assistant and the Camera window keep their local analysis', async () => {
    for (const consumer of ['panel', 'vision-assistant', 'os-camera']) {
        const h = panelHarness(), s = stream();
        const start = h.state.acquireCamera(consumer); await tick();
        h.requests[0].resolve(s); await start;
        assert.equal(h.events.find(({ type }) => type === 'IRIS:camera-started').detail.analysis, true, consumer);
    }
});

test('a feature that joins a camera a photo opened asks for the analysis then', async () => {
    const h = panelHarness(), s = stream();
    const photo = h.state.acquireCamera('snapshot:r2'); await tick();
    h.requests[0].resolve(s); await photo;
    await h.state.acquireCamera('vision-assistant');
    assert.equal(h.requests.length, 1); // same stream, no second hardware request
    const wanted = h.events.filter(({ type }) => type === 'IRIS:camera-analysis-wanted');
    assert.equal(wanted.length, 1);
    assert.equal(wanted[0].detail.stream, s);
    assert.equal(wanted[0].detail.videoEl, h.state.videoEl);
    h.state.releaseCamera('snapshot:r2');
    assert.equal(s.track.stops, 0); // Vision Assistant still uses it
});

function analysisHarness({ assistant = false, start = async () => {} } = {}) {
    const shown = [], warnings = [];
    const indicator = { hidden: true, dataset: {}, title: '', querySelector: () => ({ textContent: '' }),
        removeAttribute(name) { if (name === 'title') this.title = ''; } };
    const document = { getElementById: (id) => (id === 'vision-privacy-indicator' ? indicator : null) };
    class CameraMocap { constructor() { this.running = false; } async start(v) { await start(v); this.running = true; } }
    const deps = { document, CameraMocap, console: { warn: (...a) => warnings.push(a) } };
    const app = { panel: { camActive: true }, visionAssistant: { enabled: assistant, paused_until: 0 },
        _visionAnalyzerState: 'off', _visionAnalyzerError: '', _cameraAnalysisGeneration: 0,
        _cameraAnalysisNoticeShown: false, mocap: null, subtitles: { show: (text) => shown.push(text) } };
    for (const name of ['_startCameraAnalysis', '_noticeCameraAnalysisFailure', '_renderVisionPrivacyIndicator']) {
        app[name] = method('app', name, deps);
    }
    return { app, shown, warnings, indicator };
}

test('a failed analysis stays quiet unless Vision Assistant needs it', async () => {
    const fail = async () => { throw new Error('MediaPipe failed with both GPU and CPU delegates'); };
    const quiet = analysisHarness({ start: fail });
    await quiet.app._startCameraAnalysis(video());
    assert.equal(quiet.app._visionAnalyzerState, 'error');
    assert.deepEqual(quiet.shown, []);
    assert.equal(quiet.warnings.length, 1); // still in the console

    const needed = analysisHarness({ assistant: true, start: fail });
    await needed.app._startCameraAnalysis(video());
    await needed.app._startCameraAnalysis(video()); // a later consumer: no retry, no second notice
    assert.deepEqual(needed.shown, ['La cámara funciona, pero el asistente de visión no pudo arrancar en este equipo. '
        + 'Puedes seguir usando la cámara y las fotos.']);
    assert.doesNotMatch(needed.shown[0], /análisis local|Hermes/);
    assert.equal(needed.indicator.dataset.state, 'error');
    assert.match(needed.indicator.title, /both GPU and CPU delegates/);
});

test('the analysis starts once per camera and reaches ready', async () => {
    let starts = 0;
    const h = analysisHarness({ start: async () => { starts++; } });
    await Promise.all([h.app._startCameraAnalysis(video()), h.app._startCameraAnalysis(video())]);
    await h.app._startCameraAnalysis(video());
    assert.equal(starts, 1);
    assert.equal(h.app._visionAnalyzerState, 'ready');
    assert.equal(h.indicator.title, '');
});
