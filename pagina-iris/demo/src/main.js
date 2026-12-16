/**
 * IRIS web demo (pagina-iris/demo/): Iris in her room, in the browser, without AI.
 *
 * Loads the compressed web copy of IRIS' avatar with a progress screen, the room's first theme,
 * two rest clips, and nothing else until the visitor asks for it (poses, other rooms, voice
 * lines). Never opens a WebSocket and never calls IRIS' core: there is none behind this page.
 */
import './trusted_types.js';
import '../css/demo.css';

import { DefaultLoadingManager } from 'three';
import { touchSoundsEnabled, setTouchSoundsEnabled } from '../../../face/js/touch_sounds.js';
import licenceText from '../../../face/animations/LICENSE-IRIS-VRM.txt?raw';
import { AVATAR } from 'virtual:iris-demo/avatar';
import { CLIP_URLS, DEMO_MANIFEST } from 'virtual:iris-demo/clips';
import { VOICE_LINES } from 'virtual:iris-demo/voice';
import content from '../content.json';

import { FULL_APP_FORMATS, LocalAvatarError, assertVrmFile, loadFailureMessage, rejectReason } from './local_avatar.js';
import { PoseLibrary } from './poses.js';
import { DemoStage } from './stage.js';
import { VoiceLines } from './voice.js';
import { isPhone, maxPixelRatioFor, qualityFor } from './device.js';

const $ = (selector) => document.querySelector(selector);
const state = { stage: null, poses: null, voice: null, irisBlob: null, ownAvatar: false, loading: false };

// ── Small DOM helpers (no HTML strings anywhere) ────────────────────────────

function button(label, { action, value, pressed } = {}) {
    const element = document.createElement('button');
    element.type = 'button';
    element.textContent = label;
    if (action) element.dataset.action = action;
    if (value) element.dataset.value = value;
    if (pressed !== undefined) element.setAttribute('aria-pressed', String(pressed));
    return element;
}

let toastTimer = 0;
function toast(message, ms = 3800) {
    const element = $('#toast');
    element.textContent = message;
    element.hidden = !message;
    clearTimeout(toastTimer);
    if (message) toastTimer = setTimeout(() => { element.hidden = true; }, ms);
}

function setCaption(text) {
    const element = $('#caption');
    element.textContent = text;
    element.hidden = !text;
}

// ── Progress screen ─────────────────────────────────────────────────────────

const progress = { avatar: 0, room: 0, roomItems: [0, 0] };
function showProgress(text) {
    if (text) $('#loader-text').textContent = text;
    const share = 0.75 * progress.avatar + 0.25 * progress.room;
    $('#loader-fill').style.transform = `scaleX(${Math.max(0.02, Math.min(1, share)).toFixed(3)})`;
}

function showFatal(message) {
    $('#loader-text').textContent = 'No se pudo abrir la demo';
    $('#loader-error-text').textContent = message;
    $('#loader-error').hidden = false;
    $('#loader').classList.add('failed');
}

const mb = (bytes) => (bytes / 1048576).toLocaleString('es', { maximumFractionDigits: 1 });

/** IRIS' web avatar, with a progress bar; the bytes stay in memory for «Volver a Iris». */
async function downloadAvatar() {
    const response = await fetch(AVATAR.url);
    if (!response.ok) throw new Error(`avatar ${response.status}`);
    const total = AVATAR.bytes;
    if (!response.body?.getReader) {
        const blob = await response.blob();
        progress.avatar = 1;
        return blob;
    }
    const reader = response.body.getReader();
    const chunks = [];
    let received = 0;
    for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        chunks.push(value);
        received += value.length;
        progress.avatar = Math.min(1, received / total);
        $('#loader-detail').textContent = `Iris: ${mb(received)} de ${mb(total)} MB`;
        showProgress();
    }
    progress.avatar = 1;
    return new Blob(chunks, { type: 'model/gltf-binary' });
}

function webglAvailable() {
    try {
        return Boolean(document.createElement('canvas').getContext('webgl2'));
    } catch {
        return false;
    }
}

// ── Panels and dock ─────────────────────────────────────────────────────────

function closePanels(except = null) {
    for (const panel of document.querySelectorAll('.panel')) {
        if (panel.id !== except) panel.hidden = true;
    }
    for (const opener of document.querySelectorAll('.dock [data-panel]')) {
        opener.setAttribute('aria-expanded', String(`panel-${opener.dataset.panel}` === except));
    }
}

/** On a phone the panel covers her: once a choice is made it closes, so the visitor sees it. */
function closeOnPhone() {
    if (document.documentElement.dataset.device === 'phone') closePanels();
}

function openPanel(name) {
    closePanels(`panel-${name}`);
    $(`#panel-${name}`).hidden = false;
    // A hint over the panel would hide its buttons (on a phone, the twelve emotions, 2026-12-04).
    toast('');
}

function togglePanel(name) {
    const panel = $(`#panel-${name}`);
    const open = panel.hidden;
    closePanels(open ? panel.id : null);
    panel.hidden = !open;
    if (open) toast('');
    if (name === 'explore') setExplore(open);
}

function setMimos(on) {
    const stage = state.stage;
    if (!stage) return;
    on = stage.setTouchMode(on);
    $('.dock [data-action="mimos"]').setAttribute('aria-pressed', String(on));
    $('#mimos-bar').hidden = !on;
    if (on) {
        toast('');
        closePanels();
        syncExploreButton();
    }
}

function setExplore(on) {
    const stage = state.stage;
    if (!stage) return;
    if (on) setMimos(false);
    stage.setInspector(on);
    syncExploreButton();
}

function syncExploreButton() {
    const on = Boolean(state.stage?.inspectorMode);
    const opener = $('.dock [data-panel="explore"]');
    opener.classList.toggle('active', on);
    if (!on && !$('#panel-explore').hidden) $('#panel-explore').hidden = true;
}

function buildLists() {
    const poses = $('#list-poses');
    for (const pose of content.poses) poses.append(button(pose.label, { action: 'pose', value: pose.name }));
    const emotions = $('#list-emotions');
    for (const emotion of content.emotions) {
        emotions.append(button(emotion.label, { action: 'emotion', value: emotion.name, pressed: emotion.name === 'neutral' }));
    }
    const views = $('#list-views');
    for (const view of content.views) views.append(button(view.label, { action: 'view', value: view.name }));
    const rooms = $('#list-rooms');
    for (const room of content.rooms) rooms.append(button(room.label, { action: 'room', value: room.name, pressed: room.name === 'cyber' }));
    const voice = $('#list-voice');
    for (const line of VOICE_LINES) {
        const item = button('', { action: 'voice', value: line.id, pressed: false });
        const label = document.createElement('b');
        label.textContent = line.label;
        const words = document.createElement('span');
        words.textContent = `«${line.text}»`;
        item.append(label, words);
        voice.append(item);
    }
    $('#avatar-formats').textContent = `Hasta ${content.local_avatar_max_mb} MB. ${FULL_APP_FORMATS}`;
    $('#licence-text').textContent = licenceText.trim();
}

function markPressed(list, value) {
    for (const item of $(list).querySelectorAll('button')) item.setAttribute('aria-pressed', String(item.dataset.value === value));
}

async function playPose(target) {
    const name = target.dataset.value;
    target.setAttribute('aria-busy', 'true');
    try {
        if (await state.poses.play(name)) closeOnPhone();
        else toast('Esa pose no está disponible ahora mismo.');
    } catch (error) {
        console.warn('[demo] pose failed:', error);
        toast('No pude descargar esa pose. Revisa tu conexión.');
    } finally {
        target.removeAttribute('aria-busy');
    }
}

// ── «Usa tu propio avatar» (local only) ─────────────────────────────────────

function avatarStatus(message) {
    $('#avatar-status').textContent = message;
}

/**
 * Shows the visitor's .vrm. It is read through a blob: URL that only this tab can open; nothing
 * sends it anywhere. The URL is freed as soon as the model has been read, and the previous
 * model's GPU memory once the new one is on stage.
 */
async function openOwnAvatar(file) {
    if (state.loading) return;
    const reason = rejectReason(file, { maxMB: content.local_avatar_max_mb });
    if (reason) {
        avatarStatus(reason);
        toast(reason, 6000);
        return;
    }
    state.loading = true;
    avatarStatus(`Abriendo «${file.name}» en tu navegador…`);
    let url = '';
    try {
        await assertVrmFile(file);
        url = URL.createObjectURL(file);
        const replaced = await state.stage.replaceAvatar(url, { releaseUrl: () => URL.revokeObjectURL(url) });
        if (replaced) {
            state.ownAvatar = true;
            $('#back-to-iris').hidden = false;
            avatarStatus(`Listo: «${file.name}» está en la habitación. Solo existe en esta pestaña.`);
        }
    } catch (error) {
        if (!(error instanceof LocalAvatarError)) console.warn('[demo] local avatar failed:', error);
        const message = loadFailureMessage(file, error);
        avatarStatus(message);
        toast(message, 6000);
    } finally {
        state.loading = false;
        $('#avatar-file').value = '';
    }
}

async function backToIris() {
    if (state.loading || !state.irisBlob) return;
    state.loading = true;
    avatarStatus('Volviendo a Iris…');
    const url = URL.createObjectURL(state.irisBlob);
    try {
        await state.stage.replaceAvatar(url, { releaseUrl: () => URL.revokeObjectURL(url) });
        state.ownAvatar = false;
        $('#back-to-iris').hidden = true;
        avatarStatus('');
    } catch (error) {
        console.warn('[demo] back to Iris failed:', error);
        avatarStatus('No pude volver a cargar a Iris. Recarga la página.');
    } finally {
        state.loading = false;
    }
}

function wireDrop() {
    const hint = $('#drop-hint');
    let depth = 0;
    const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes('Files');
    addEventListener('dragenter', (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        depth += 1;
        hint.hidden = false;
    });
    addEventListener('dragover', (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
    });
    addEventListener('dragleave', () => {
        depth = Math.max(0, depth - 1);
        if (!depth) hint.hidden = true;
    });
    addEventListener('drop', (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        depth = 0;
        hint.hidden = true;
        const file = event.dataTransfer.files?.[0];
        if (file) {
            openPanel('avatar');
            void openOwnAvatar(file);
        }
    });
}

// ── Controls ────────────────────────────────────────────────────────────────

function wireControls() {
    document.addEventListener('click', (event) => {
        const target = event.target.closest('button');
        if (!target || !state.stage) return;
        const { panel, action, value } = target.dataset;
        if (panel) return togglePanel(panel);
        switch (action) {
        case 'pose': return void playPose(target);
        case 'emotion':
            state.stage.setEmotion(value);
            markPressed('#list-emotions', value);
            return closeOnPhone();
        case 'mimos': return setMimos(!state.stage.touchMode);
        case 'mimos-off': return setMimos(false);
        case 'view':
            state.stage.goToView(value);
            return syncExploreButton();
        case 'explore-off':
            setExplore(false);
            return closePanels();
        case 'room':
            state.stage.setTheme(value);
            markPressed('#list-rooms', value);
            return closeOnPhone();
        case 'voice': {
            state.voice.play(value);
            return markPressed('#list-voice', state.voice.current || '');
        }
        case 'pick-avatar': return $('#avatar-file').click();
        case 'iris-avatar': return void backToIris();
        case 'credits':
            closePanels();
            return $('#credits').showModal();
        case 'credits-close': return $('#credits').close();
        default:
        }
    });
    $('#avatar-file').addEventListener('change', (event) => {
        const file = event.target.files?.[0];
        if (file) void openOwnAvatar(file);
    });
    const sound = $('#mimos-sound');
    sound.checked = touchSoundsEnabled();
    sound.addEventListener('change', () => setTouchSoundsEnabled(sound.checked));
    addEventListener('keydown', (event) => {
        if (event.key !== 'Escape' || $('#credits').open) return;
        if (state.stage?.touchMode) setMimos(false);
        else if (state.stage?.inspectorMode) setExplore(false);
        closePanels();
    });
    wireDrop();
}

// ── Boot ────────────────────────────────────────────────────────────────────

async function boot() {
    buildLists();
    if (!webglAvailable()) {
        showFatal('Tu navegador no puede mostrar gráficos 3D (WebGL 2). Prueba con una versión reciente de Chrome, Edge, Firefox o Safari.');
        return;
    }
    const phone = isPhone();
    document.documentElement.dataset.device = phone ? 'phone' : 'desktop';
    let stage;
    try {
        stage = new DemoStage({
            canvas: $('#stage'),
            quality: qualityFor({ phone }),
            maxPixelRatio: maxPixelRatioFor({ phone }),
            onMood: () => {},
        });
    } catch (error) {
        console.error('[demo] WebGL failed:', error);
        showFatal('No pude iniciar los gráficos 3D en este equipo.');
        return;
    }
    state.stage = stage;
    state.poses = new PoseLibrary({
        getIdle: () => stage.idle, startClips: content.start_clips, urls: CLIP_URLS, manifest: DEMO_MANIFEST,
    });
    wireControls();

    showProgress('Descargando a Iris…');
    DefaultLoadingManager.onProgress = (_url, loaded, total) => {
        progress.roomItems = [loaded, total];
        progress.room = total ? loaded / total : 0;
        showProgress();
    };
    // The room's shaders compile while Iris is still downloading; hers, once she is in the scene.
    let roomShaders = Promise.resolve();
    try {
        const [blob] = await Promise.all([
            downloadAvatar(),
            stage.loadRoom('cyber').then(() => { roomShaders = stage.warmUp().then(() => stage.renderOnce()); }),
        ]);
        state.irisBlob = blob;
        showProgress('Despertando a Iris…');
        $('#loader-detail').textContent = ' ';
        const url = URL.createObjectURL(blob);
        try {
            await stage.loadAvatar(url, { pose: state.poses });
        } finally {
            URL.revokeObjectURL(url);
        }
    } catch (error) {
        console.error('[demo] loading failed:', error);
        showFatal('No pude descargar a Iris o su habitación. Revisa tu conexión y vuelve a intentarlo.');
        return;
    }
    DefaultLoadingManager.onProgress = () => {};
    state.voice = new VoiceLines({
        lines: VOICE_LINES,
        getLipSync: () => stage.lipSync,
        presentation: stage.presentation,
        onCaption: (text) => {
            setCaption(text);
            if (!text) markPressed('#list-voice', '');
        },
    });
    stage.voiceStop = () => state.voice.stop();
    showProgress('Preparando los gráficos…');
    await roomShaders;
    await stage.warmUp();
    stage.start();
    const shown = await stage.firstFrameShown;
    const loader = $('#loader');
    loader.classList.add('done');
    setTimeout(() => { loader.hidden = true; }, 450);
    document.documentElement.dataset.irisReady = 'true';
    // Milliseconds from the start of the navigation to the first frame with Iris on stage.
    document.documentElement.dataset.timeToIris = String(Math.round(shown));
    if (phone) toast('Pulsa «Mimos» para acercarte a su cara.', 4500);
}

void boot();
