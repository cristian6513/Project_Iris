import { AnimationLibrarySync } from './animation_library_sync.js';
/**
 * IRIS Face — Main Application (Full Implementation)
 *
 * Three.js scene with:
 * - PerspectiveCamera with subtle auto-orbit
 * - 3D Room environment with interactive furniture
 * - Gold + blue lighting rig with bloom post-processing
 * - AvatarManager: the person's VRM, or IRIS' (face/animations/iris.vrm)
 * - Room Actions: contextual animations (desk, bookshelf, effects)
 * - Idle System: natural resting animations
 * - Side Panel: camera feed, chat transcript, brain JSON
 * - ParticleSystem, LipSync, Subtitles, WebSocket
 * - Config received from backend at /api/config
 */

import { AvatarSwapCoordinator, commitAvatarReplacement } from './avatar_lifecycle.js?v=4';
import { publishDesktopFaceState, requestDesktopSetup } from './desktop_host.js?v=4';
import { LoadingProgress } from './loading_progress.js?v=1';
import { LostGraphics } from './lost_graphics.js?v=1';
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { guardBloom } from './bloom_guard.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

import { AvatarManager } from './avatar.js?v=60';
import { avatarUrl, IRIS_AVATAR_URL } from './avatar_state.js?v=9';
import { ParticleSystem } from './particles.js?v=6';
import { EmotionFx } from './emotion_fx.js?v=1';
import { TouchReactions } from './touch_reactions.js?v=3';
import { TouchSounds } from './touch_sounds.js?v=1';
import { WebSocketManager } from './websocket.js?v=4';
import { ManualVoiceController } from './manual_voice.js?v=10';
import { LiveAnnouncer } from './live_announcer.js?v=1';
import { SubtitleManager } from './subtitles.js?v=3';
import { applyTextSize } from './text_size.js?v=2';
import { LipSyncEngine } from './lipsync.js?v=5';

// ── New modules ──
import { RoomEnvironment } from './room.js?v=110';
import { bindRoomAtmosphereControls } from './room_atmosphere_controls.js?v=2';
import { ConversationCamera, ROOM_DETAIL_PRESETS, frameRoomPreset } from './room_framing.js?v=9';
import { RoomAvatarZoom } from './room_avatar_zoom.js?v=1';
import { RoomLife, RoomRoutines } from './room_routines.js?v=7';
import { PMX_FURNITURE_BOXES, addFurnitureColliders, pmxFurnitureWithout } from './furniture_colliders.js?v=6';
import { SceneActionManager } from './scene_actions.js?v=67';
import { prepareFirstFrame, requestClippedShaders, requestPassShaders, requestShaders } from './shader_warmup.js?v=1';
import { getRoomAction } from './room_actions.js?v=30';
import { FloatingBook, ThinkingCloud, DataStream, MemorySymbol } from './contextual_fx.js?v=2';
import { IdleSystem } from './idle_system.js?v=74';
import { SidePanel } from './panel.js?v=97';
import { RoomSurfaceVisibility } from './room_surface_visibility.js?v=2';
import { normalizeRoomText, ROOM_STATUS_LABELS } from './room_labels.js?v=3';
import { AmbientAudio } from './ambient_audio.js?v=2';
import { CameraMocap } from './camera_mocap.js?v=4';
import { applyVisionCalibration } from './vision_calibration_command.js?v=1';
import { buildVisionSignal } from './vision_signal_policy.js?v=2';
import { buildVisionActivity } from './vision_activity.js?v=1';
import { VisionPresentation } from './vision_presentation.js?v=2';
import { InboxNotice } from './inbox_notice.js?v=5';
import { InboxVoicePlayer } from './inbox_voice.js?v=5';
import { CalendarNotice } from './calendar_notice.js?v=9';
import { AppNotice } from './app_notice.js?v=5';
import { askIrisSender } from './app_ask_iris.js?v=4';
import { EmotionClassifier } from './emotion_classifier.js';
import { SpeechAnimator } from './speech_animator.js?v=5';
import { MicroLife } from './micro_life.js?v=14';
import { HermesActivityCanvas, refreshAppCatalog } from './hermes_activity.js?v=170';
import { EngineStatus } from './engine_status.js?v=3';
import { errorText } from './error_text.js?v=1';
import { isEngineWakePhrase, wakeListeningLabel, wakeSayText } from './wake_settings_state.js?v=2';
import { loadInstalledApps } from './os_app_sources.js?v=13';
import { openChatSurface } from './open_chat_surface.js?v=1';
import { SnapshotPrompt, SnapshotRequests } from './vision_snapshot.js?v=5';
import { ScreenSnapshotRequests } from './screen_snapshot.js?v=3';
import { DesktopActionRequests, desktopActionNotice } from './desktop_actions.js?v=2';
import { BackgroundApprovalRequests } from './background_task_bar.js?v=5';
import { FrameLimiter } from './frame_limiter.js?v=2';
import { GraphicsQuality, avatarTextureLimit } from './graphics_quality.js?v=3';
import { offerSaving, slowSuggestion, suggestSavingOnSoftwareRendering } from './software_rendering.js?v=3';
import { SlowRendering } from './slow_rendering.js?v=1';
import { irisConfirm } from './iris_dialog.js?v=10';
import { connectReportButtons } from './problem_report.js?v=2';
import { cachedNotice, checkForUpdates, createUpdateNoticeStorage, rememberSnapshot, showUpdateDot } from './update_notice.js?v=2';
import { prepareNotificationChatDraft } from './notification_chat_draft.js?v=1';
import { AnimationDirector } from './animation_director.js?v=7';
import { TtsAudioPlayer } from './tts_audio_player.js?v=6';
import { SpeechPresentation } from './speech_presentation.js?v=4';
import { EMOTIONS } from './emotions.js?v=3';
import {
    buildSurfaceReadyPayload,
    buildSurfaceStatePayload,
    getOrCreateSurfaceId,
} from './surface_protocol.js?v=10';

// ── Constants ──
// Avatars are fitted to 2.5 units tall around y = 0, so their soles start at
// -1.25; this lifts them onto the circular rug (y -1.185) with a few
// millimetres to spare for idle clips that dip the hips.
const AVATAR_STAGE_VISUAL_LIFT = 0.07;

const INSPECT_CAMERA_PRESETS = Object.freeze({
    frontView: {
        label: 'Front',
        position: [0.2, 1.55, 6.85],
        target: [0.0, 0.55, -0.55],
        fov: 45,
        duration: 720,
    },
    // Side and back cameras stay inside the walls (x ±5.04, window z -4.4);
    // from outside, the wall boxes filled the whole view with black.
    leftView: {
        label: 'Left',
        position: [-4.5, 1.7, 0.35],
        target: [0.4, 0.5, -0.6],
        fov: 52,
        duration: 760,
    },
    rightView: {
        label: 'Right',
        position: [4.5, 1.7, 0.4],
        target: [-0.4, 0.5, -0.6],
        fov: 52,
        duration: 760,
    },
    backView: {
        label: 'Back',
        position: [0.0, 1.9, -3.95],
        target: [0.0, 0.35, 0.8],
        fov: 52,
        duration: 760,
    },
    topView: {
        label: 'Top',
        position: [0.15, 8.9, -0.2],
        target: [0.0, -0.15, -0.45],
        fov: 50,
        duration: 820,
    },
    isometricView: ROOM_DETAIL_PRESETS.isometricView,
    avatarCloseUp: {
        label: 'Avatar',
        position: [0.35, 1.35, 3.15],
        target: [0.02, 0.82, 0.0],
        fov: 36,
        duration: 620,
    },
    deskView: {
        label: 'Desk',
        position: [4.35, 1.25, -0.4],
        target: [2.55, 0.42, -2.75],
        fov: 42,
        duration: 680,
    },
    sofaView: ROOM_DETAIL_PRESETS.sofaView,
    bedView: ROOM_DETAIL_PRESETS.bedView,
    windowView: {
        label: 'Window',
        position: [0.0, 1.45, 3.15],
        target: [0.0, 1.0, -4.55],
        fov: 46,
        duration: 700,
    },
});

const DEFAULT_INSPECT_PRESET = 'isometricView';

const INSPECT_ZONE_LABELS = Object.freeze({
    overview: 'Vista general',
    platform: 'Plataforma del avatar',
    pc: 'Escritorio del PC',
    sofa: 'Sofá',
    bed: 'Cama',
    window: 'Ventana',
    bookshelf: 'Librero',
});

const INSPECT_ZONE_BY_PRESET = Object.freeze({
    frontView: 'overview',
    leftView: 'overview',
    rightView: 'overview',
    backView: 'overview',
    topView: 'overview',
    isometricView: 'overview',
    avatarCloseUp: 'platform',
    deskView: 'pc',
    sofaView: 'sofa',
    bedView: 'bed',
    windowView: 'window',
});

const INSPECT_ZONE_BY_HOTSPOT = Object.freeze({
    centerSpot: 'platform',
    platformSpot: 'platform',
    pcSpot: 'pc',
    pcSeatSpot: 'pc',
    sofaSpot: 'sofa',
    sofaSeatSpot: 'sofa',
    deskSeatSpot: 'pc',
    bedSpot: 'bed',
    bedLieSpot: 'bed',
    bedSeatSpot: 'bed',
    windowSpot: 'window',
    bookshelfSpot: 'bookshelf',
    bookReadSpot: 'bookshelf',
});

class IrisApp {
    constructor() {
        this.canvas = document.getElementById('IRIS-canvas');
        this.loadingScreen = document.getElementById('loading-screen');
        this.loadingProgress = new LoadingProgress();
        this.clock = new THREE.Clock();

        // Three.js core
        this.scene = null;
        this.camera = null;
        this.renderer = null;
        this.composer = null;
        this.orbitControls = null;
        this.inspectorMode = false;
        this.avatarZoom = new RoomAvatarZoom();
        this.roomLife = new RoomLife();
        this.inspectPresetTransition = null;
        this.activeInspectPreset = null;

        // Hermes owns wake detection and command capture in its native runtime.
        this.hermesWakeActive = false;
        this._wakeTogglePromise = null;

        // Modules
        /** @type {AvatarManager} */
        this.avatarManager = null;
        this.particles = null;
        this.emotionFx = null;   // her emotions in light, at her feet (emotion_fx.js)
        this.ws = null;
        this.surfaceId = getOrCreateSurfaceId('face');
        this._surfaceProtocolBound = false;
        this._lastSurfaceActivityAt = 0;
        this._continuityHistoryFingerprint = '';
        this.visionAssistant = {
            enabled: false,
            paused_until: 0,
            state: 'off',
            cooldown_minutes: 25,
            retention_days: 7,
        };
        this._visionEmitAccum = 0;
        this.visionPresentation = new VisionPresentation();
        this.calendarNotice = new CalendarNotice({
            send: (receipt) => this.ws?.send?.('calendar_reminder_receipt', receipt),
            onOpenCalendar: (payload) => {
                this.activityCanvas?.openCalendar?.(payload);
            },
        });
        // Notices installed apps scheduled (core/app_notices.py), shown when due even with the app closed.
        this.appNotice = new AppNotice({
            send: (receipt) => this.ws?.send?.('app_notice_receipt', receipt),
            onOpenApp: (appId) => this.activityCanvas?.openApp?.(appId),
        });
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'hidden') { this.calendarNotice.close(); this.appNotice.close(); }
        });
        // F07: the silent notice on return; its receipt tells Core whether it was really shown.
        this.inboxNotice = new InboxNotice({
            send: (receipt) => this.ws?.send?.('inbox_presentation_receipt', receipt),
            onOpenInbox: () => this.activityCanvas?.openInbox?.(),
        });
        this.inboxVoice = new InboxVoicePlayer({
            send: (receipt) => this.ws?.send?.('inbox_voice_receipt', receipt),
            getLipSync: () => this.lipSync, getSpeechAnimator: () => this.speechAnimator,
            getContext: () => ({ connected: this.ws?.connected === true, surfaceId: this.surfaceId,
                documentLike: document, status: this.manualVoice?.state.busy || this.hermesWakeActive ? 'listening' : this._visionStatus,
                chatBusy: !!this.calendarNotice?.current }),
        });
        this._visionCameraPending = false;
        this._visionCameraRequestToken = 0;
        this._visionResumeTimer = null;
        this._visionAnalyzerState = 'off';
        this._visionAnalyzerError = '';
        this._cameraAnalysisNoticeShown = false;
        this.subtitles = null;
        this.announcer = null;
        this.lipSync = null;
        /** @type {TtsAudioPlayer} */
        this.ttsAudioPlayer = null;

        // New modules
        /** @type {RoomEnvironment} */
        this.room = null;
        /** @type {SceneActionManager} */
        this.sceneActions = null;
        /** @type {IdleSystem} */
        this.idle = null;
        /** @type {AnimationDirector} */
        this.animationDirector = null;
        /** @type {SidePanel} */
        this.panel = null;
        /** @type {AmbientAudio} */
        this.ambientAudio = null;

        // Local perception remains independent of the avatar pose.
        /** @type {CameraMocap|null} */
        this.mocap = null;
        this._cameraAnalysisGeneration = 0;

        // Contextual effects
        this.effects = {};

        // State
        this.currentEmotion = 'neutral';
        this.config = {
            render_fps_limit: 60,
            render_quality: 'balanced',
            avatar_vrm_path: '',
            room_enabled: true,
            room_theme: 'cyber',
        };
        this._frameLimiter = new FrameLimiter();
        // Settles when the room's first frame replaces the loading screen.
        this._firstFrameShown = new Promise((resolve) => { this._resolveFirstFrame = resolve; });
        this._historyShown = new Promise((resolve) => { this._resolveHistory = resolve; });
        this.graphicsQuality = new GraphicsQuality({
            getRenderer: () => this.renderer, getComposer: () => this.composer,
            getBloom: () => this._bloomPass, getRoom: () => this.room, updateStyle: true,
            getAvatarPhysics: () => this.avatarManager?.avatar?.vrm?.pmxPhysics,
        });
        this.speechPresentation = new SpeechPresentation({
            getIdle: () => this.idle,
            getLipSync: () => this.lipSync,
            getSpeechAnimator: () => this.speechAnimator,
            getAudioPlayer: () => this.ttsAudioPlayer,
            applyExpression: emotion => {
                this.avatarManager?.setEmotion(emotion);
                this.microLife?.setEmotion(emotion);
            },
            onMood: emotion => this._showEmotion(emotion),
            onSpeaking: speaking => this._setSpeakingVisuals(speaking),
        });
    }

    // ────────────────────────────────────────────────────────
    //  Boot sequence
    // ────────────────────────────────────────────────────────

    /**
     * Her hair and clothes rest on the room's furniture instead of falling through it: a VRM's
     * spring bones take the boxes as colliders, a PMX's MMD physics as static bodies.
     */
    /** Her head in the world, for the avatar zoom to close in on (room_framing.js); null at 1x. */
    _cameraFocus() {
        if (!((this.camera?.zoom || 1) > 1)) return null;
        const head = this.avatarManager?.avatar?.vrm?.humanoid?.getRawBoneNode?.('head');
        if (!head) return null;
        this._focusPoint ??= new THREE.Vector3();
        return head.getWorldPosition(this._focusPoint).toArray();
    }

    /**
     * How she is, for her emotions in light (emotion_fx.js): 'hidden' while she jumps in a line of
     * light, 'lying' or 'seated' on the bed, sofa or desk (only particles then), else 'standing'.
     * emotion_fx.js also checks her body: feet on the floor, head well above them.
     */
    _emotionFxPosture() {
        if (this.sceneActions?.teleportEffect?.active) return 'hidden';
        const pose = this.idle?.currentPose || '';
        if (/lying|prone/.test(pose)) return 'lying';
        if (/^(sofa|bed|desk)_/.test(pose)) return 'seated';
        return 'standing';
    }

    /** Her head in the world, written into `target`, for the sparkles to burst around (particles.js); null before she loads. */
    _sparkleAnchor(target) {
        const head = this.avatarManager?.avatar?.vrm?.humanoid?.getRawBoneNode?.('head');
        return head ? head.getWorldPosition(target) : null;
    }

    _furnishAvatar() {
        if (!this.room) return;
        const vrm = this.avatarManager?.avatar?.vrm;
        addFurnitureColliders(vrm);
        vrm?.pmxPhysics?.setFurniture?.(PMX_FURNITURE_BOXES);
        this._pmxFreed = '';
    }

    /** While she sits on a piece of furniture, a PMX avatar's clothes leave its box out (furniture_colliders.js). */
    _furnishSeat() {
        if (!this.room) return;
        const frees = this.idle?.seatFurniture?.() ?? null;
        const key = frees ? frees.join(',') : '';
        if (key === this._pmxFreed) return;
        const physics = this.avatarManager?.avatar?.vrm?.pmxPhysics;
        if (!physics) return;
        physics.setFurniture(pmxFurnitureWithout(frees));
        this._pmxFreed = key;
    }

    applyAvatarStageLift() {
        const group = this.avatarManager?.avatar?.group;
        if (!group || group.userData.stageVisualLiftApplied) return;
        group.position.y += AVATAR_STAGE_VISUAL_LIFT;
        group.userData.stageVisualLiftApplied = true;
    }

    /**
     * The control center's update dot (update_notice.js): the last answer at once, a channel check
     * 30 s after the room shows, then an hourly look that asks again only after 12 h. A check from
     * Ajustes updates it too. Iris doesn't say it: no model or voice is spent.
     */
    _startUpdateNotice() {
        let storage = null;
        try { storage = window.localStorage; } catch { /* use session memory */ }
        storage = createUpdateNoticeStorage(storage);
        const version = () => this.config?.iris_version || '';
        const show = ({ available, version: release = '' }) => showUpdateDot(available, { version: release });
        const check = () => checkForUpdates({ storage, currentVersion: version() }).then(show).catch(() => {});
        this._firstFrameShown.then(() => {
            const cached = cachedNotice({ storage, currentVersion: version() });
            if (cached) show(cached);
            setTimeout(check, 30_000);
            setInterval(check, 60 * 60 * 1000);
        });
        window.addEventListener('IRIS:system-updates', (ev) => {
            rememberSnapshot(ev.detail, { storage, currentVersion: version() });
            const cached = cachedNotice({ storage, currentVersion: version() });
            if (cached) show(cached);
        });
    }

    async init() {
        // 1. Try fetching config from backend (non-blocking)
        await this._fetchConfig();
        this._normalizeUiText();

        // 2. Three.js setup
        this._setupRenderer();
        this._setupScene();
        this._setupCamera();
        this._setupLights();
        this._setupPostProcessing();
        // Publish the app instance EARLY so the avatar loader can
        // reach `window.iris.renderer.capabilities.getMaxAnisotropy()`
        // when bumping VRM texture quality on first boot. The full
        // assignment at the end of init() still happens for everything
        // else; this is just a forward declaration of the renderer.
        window.iris = this;
        window.IRIS = this;

        // 3. Room environment
        if (this.config.room_enabled) {
            this.room = new RoomEnvironment(this.scene);
            this.loadingProgress.report('room');
            await this.room.init({ onProgress: (part) => this.loadingProgress.report('room', part) });
            const activeRoom = document.querySelector('.room-btn.active')?.dataset.room
                || this.config.room_theme
                || 'cyber';
            this.config.room_theme = activeRoom;
            this.room.setTheme(activeRoom);
            this.graphicsQuality.resize();
        }

        // 4. Avatar: the person's own VRM, or IRIS' (also when theirs cannot be loaded)
        const textureLimit = () => avatarTextureLimit(this.config.render_quality);
        this.loadingProgress.report('avatar');
        this.avatarManager = new AvatarManager(this.scene, avatarUrl(this.config), IRIS_AVATAR_URL, {
            // Her file is half of it: the rest is putting her together.
            textureLimit, onProgress: (part) => this.loadingProgress.report('avatar', part / 2),
        });
        try {
            await this.avatarManager.init();
            if (this.config.avatar_vrm_path && this.avatarManager.vrmUrl === IRIS_AVATAR_URL) {
                this._avatarNotLoaded = true;
                this._avatarNotice = 'No pude cargar tu avatar: puede que su archivo ya no esté o esté dañado. '
                    + 'Te muestro a IRIS mientras tanto. Puedes elegirlo otra vez en Configuración rápida.';
            }
        } catch (error) {
            // Chat, voice and the desktop keep working without a model on stage.
            console.error('[avatar] No VRM could be loaded:', error);
            this._avatarNotice = 'No pude cargar el avatar. Iris sigue funcionando sin él.';
        }
        this.loadingProgress.report('avatar', 1);
        this.applyAvatarStageLift();
        this._furnishAvatar();
        this.graphicsQuality.applyAvatarPhysics();
        // Petting her head and poking her cheeks (touch_reactions.js). A press that lands on her
        // head or face is a touch in any view; the «Mimos» mode adds the close-up camera. Their
        // sounds follow the room's «Volumen» slider and the «Sonidos de mimos» switch.
        this.touchSounds = new TouchSounds({
            volume: () => this.ambientAudio?.volume ?? 0.15,
            reduced: () => document.documentElement.dataset.irisReducedMotion === 'true'
                || Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches),
        });
        this.touchReactions = new TouchReactions({
            canvas: this.renderer.domElement,
            camera: this.camera,
            getAvatar: () => this.avatarManager?.avatar,
            sounds: this.touchSounds,
            onMood: (emotion) => this._touchMood(emotion),
            onTouch: () => { if (this.roomRoutines) this.roomRoutines.quietSince = this.roomRoutines.now(); },
        });
        this._avatarSwap = new AvatarSwapCoordinator({
            create: url => new AvatarManager(new THREE.Scene(), url, IRIS_AVATAR_URL, { textureLimit }),
            commit: candidate => {
                const previous = commitAvatarReplacement(this, candidate, {
                    createIdle: manager => this._withRestContext(new IdleSystem(manager)),
                    createSpeech: manager => new SpeechAnimator(manager),
                });
                this.speechPresentation.syncAvatar();
                this._furnishAvatar();
                this.graphicsQuality.applyAvatarPhysics();
                this.sceneActions?.prepareTeleport(this.renderer, this.camera);
                this.config.avatar_vrm_path = candidate.vrmUrl === IRIS_AVATAR_URL ? '' : candidate.vrmUrl;
                this._avatarNotLoaded = false;
                this.panel?.refreshAvatarFaces?.();
                void (this.animationLibrary?.refresh() || this.idle.reloadManifest()).catch(error =>
                    console.warn('[avatar] Manifest loading failed:', error));
                return previous;
            },
        });
        window.addEventListener('beforeunload', () => {
            cancelAnimationFrame(this._animationFrame);
            this.speechPresentation.dispose();
            this.room?.windowBackdrop?.dispose();
            this.animationLibrary?.dispose();
            this._avatarSwap.dispose();
            this.idle?.dispose();
            this.avatarManager?.dispose();
            for (const pass of this.composer?.passes || []) pass.dispose?.();
            this.composer?.dispose();
            this.renderer?.dispose();
        });

        // 5. Particles (ambient)
        this.particles = new ParticleSystem(this.scene, { getAnchor: target => this._sparkleAnchor(target) });
        this.particles.init();
        // Her emotions in light: the platform's rings, a column and particles, anchored to her body.
        // Video renders switch it off with `app.emotionFx.enabled = false`.
        this.emotionFx = new EmotionFx(this.scene, {
            getAvatar: () => this.avatarManager?.avatar,
            getPosture: () => this._emotionFxPosture(),
            reducedMotion: () => document.documentElement.dataset.irisReducedMotion === 'true'
                || Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches),
            getQuality: () => (this.graphicsQuality?.quality === 'saving' || this.room?.quality === 'low' ? 'saving' : 'full'),
            getRug: () => this.room?.objects?.center_circular_rug ?? null,
            getTheme: () => this.room?.currentTheme ?? 'cyber',
            getAtmosphere: () => this.room?.atmosphere?.mode ?? 'original',
            camera: this.camera,
        });

        // 6. Contextual FX
        this.effects = {
            floatingBook: new FloatingBook(this.scene),
            thinkingCloud: new ThinkingCloud(this.scene),
            dataStream: new DataStream(this.scene),
            memorySymbol: new MemorySymbol(this.scene),
        };

        const reducedMotion = () => document.documentElement.dataset.irisReducedMotion === 'true'
            || Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);

        // 7. Scene Action Manager
        if (this.room) {
            this.sceneActions = new SceneActionManager(
                this.scene, this.avatarManager, this.room, this.effects,
                {
                    reducedMotion,
                    onEmotion: (emotion) => this._setEmotion(emotion),
                    onCameraPreset: (preset) => {
                        if (this.inspectorMode) this.transitionToInspectPreset(preset);
                    },
                    // A cut, while there is nobody to watch: a glide would have her appear out of frame.
                    onLanded: () => this.conversationCamera?.reset(),
                },
            );
        }

        // 8. Idle System
        this.idle = this._withRestContext(new IdleSystem(this.avatarManager));
        this.animationLibrary = new AnimationLibrarySync({ getIdle: () => this.idle, onError: message => this.subtitles?.show(message, 5000) });
        this.animationLibrary.start();
        this.sceneActions?.setIdleSystem?.(this.idle);
        if (this.sceneActions) {
            this.roomRoutines = new RoomRoutines({
                scenes: this.sceneActions,
                context: () => ({
                    life: this.roomLife.value,
                    reducedMotion: reducedMotion(),
                    visible: document.visibilityState === 'visible'
                        && !document.body.classList.contains('IRIS-workbench-focus'),
                    // While she is being petted she stays where she is.
                    exploring: this.inspectorMode || this.touchReactions?.active === true,
                    activity: this.animationDirector?.activity.state ?? 'idle',
                }),
            });
        }
        this.animationDirector = new AnimationDirector({
            getIdle: () => this.idle,
            getAvatarManager: () => this.avatarManager,
            onMood: (clip) => this._syncFaceMoodToClip(clip),
            surface: 'face',
        });

        // 9. Subtitles & Lip sync
        this.announcer = new LiveAnnouncer({ name: () => this._assistantName || this.config?.assistant_name || 'IRIS' });
        this.announcer.ensureRegion();
        this.subtitles = new SubtitleManager({ announcer: this.announcer });
        this.lipSync = new LipSyncEngine(this.avatarManager);

        // 9b. Speech Animator — micro-motion overlaid while talking
        // (head bob, faster chest, shoulder sway, eyebrow emphasis)
        // so the avatar doesn't read as a flapping-mouth statue.
        // Activated by `speech_start`/`speech_end` events; per-frame
        // update runs after avatarManager.update so its writes
        // layer additively on top of clip animation.
        this.speechAnimator = new SpeechAnimator(this.avatarManager);
        this.speechAnimator.lipSync = this.lipSync;
        this.ttsAudioPlayer = new TtsAudioPlayer({
            getLipSync: () => this.lipSync,
            getSpeechAnimator: () => this.speechAnimator,
            onPlaybackResult: (payload) => this.ws?.send('tts_playback_result', payload),
        });

        // 9c. MicroLife — Tier 1 presence layer (gaze smoothing +
        // Poisson blinking + saccades + eyes-before-head + breathing).
        // Owns the avatar's blinker and breathing from this point on;
        // the legacy code paths inside VRMAvatar self-suppress when
        // `microLifeOwnsBlink` / `microLifeOwnsBreathing` flags flip.
        // For development, open the tuning panel with iris.microLife.attachDebugHUD().
        this.microLife = new MicroLife({
            avatarManager: this.avatarManager,
            camera: this.camera,
        });
        this.microLife.wireSpeechEvents();
        // Hand off ownership so the legacy blinker / breathing in
        // avatar.js stop fighting the new system.
        if (this.avatarManager?.avatar) {
            this.avatarManager.avatar.microLifeOwnsBlink = true;
            this.avatarManager.avatar.microLifeOwnsBreathing = true;
        }
        // 10. Side Panel
        this.panel = new SidePanel({ announcer: this.announcer });
        this.panel.avatarNotLoaded = () => Boolean(this._avatarNotLoaded);
        if (this._avatarNotice) {
            // Once the room shows, and after the history: the loading screen covered the subtitle
            // and the earlier messages pushed the line out of sight.
            void Promise.all([this._firstFrameShown, this._historyShown]).then(() => {
                this.subtitles.show(this._avatarNotice, 7000);
                this.panel.addMessage('system', this._avatarNotice);
            });
        }
        // A PC drawing without a GPU (a virtual machine, a missing driver) is offered
        // «Ahorro» at 30 FPS once the room shows, and one that draws slowly for a while, then;
        // nothing changes unless the user accepts, and it is asked once. See software_rendering.js.
        const saving = {
            ask: (dialog) => irisConfirm({ ...dialog, icon: 'iris' }),
            apply: (choice) => {
                Object.assign(this.config, choice);
                this._frameLimiter.setLimit(choice.render_fps_limit);
                this.graphicsQuality.setQuality(choice.render_quality);
            },
        };
        this._firstFrameShown.then(() => suggestSavingOnSoftwareRendering({
            gl: this.renderer.getContext(), ...saving,
        })).then((outcome) => {
            if (outcome !== null) return;
            this._slowRendering = new SlowRendering({
                isBusy: () => this._isInConversation(),
                onSlow: () => offerSaving({ ...saving, suggestion: slowSuggestion })
                    .catch((error) => console.warn('[render] «Ahorro» could not be offered:', error)),
            });
        }).catch((error) => console.warn('[render] software rendering check failed:', error));
        this.panel.room = this.room;           // wire room for theme switching
        this.panel.avatarZoom = this.avatarZoom;
        this.panel.roomLife = this.roomLife;
        // The avatar panel lists what the face on stage can show (emotions.js faceGestures).
        this.panel.avatarExpressionNames = () => (this.avatarManager?.avatar?.vrm?.expressionManager?.expressions || [])
            .map(expression => expression.expressionName);
        this.panel._moduleRefreshers.get('settings')?.();
        this.panel.canSendMessage = () => Boolean(this.ws?.connected);
        // Cancels the background task only; «Detener» keeps stopping the current reply.
        this.panel.onCancelBackgroundTask = id => this.ws?.send('background_task_cancel', { id });
        // Frees a start nobody could confirm, after the bar's explained second click.
        this.panel.onReleaseBackgroundTask = id => this.ws?.send('background_task_release', { id });
        this.panel.onSendMessage = (text, meta = {}) => {
            const images = Array.isArray(meta.images) ? meta.images.filter(Boolean) : [];
            const payload = {
                text: text || '',
                attachments: Array.isArray(meta.attachments) ? meta.attachments : [],
            };
            // F03b: the composer's camera button asks Iris to look now.
            if (meta.camera_question === true) payload.camera_question = true;
            if (meta.message_id) payload.message_id = meta.message_id;
            if (images.length > 0) {
                payload.images = images;
                payload.reasoning_effort = meta.reasoning_effort || 'none';
            } else if (meta.reasoning_effort) {
                payload.reasoning_effort = meta.reasoning_effort;
            }
            const sent = this.ws?.send('user_text', payload) === true;
            if (sent) this.activityCanvas?.handleUserMessage?.(text || '');
            return sent;
        };
        this.panel.onExecuteCommand = (line, meta = {}) => {
            return this.ws?.send('hermes_command', {
                line,
                reasoning_effort: meta.reasoning_effort || this.panel.getReasoningEffort(),
                message_id: meta.message_id,
            }) === true;
        };
        this.panel.onStopTurn = (turn) => this.ws?.send('barge_in', { turn }) === true;
        this.panel.onCommandAction = (detail = {}) => this._handleCommandAction(detail);
        this.panel.onCameraKillSwitch = () => {
            void this._disableVisionAssistantFromKillSwitch();
        };
        this.panel.onLaunchWizard = () => {
            if (requestDesktopSetup()) return;
            this.ws.send('launch_wizard', {});
        };
        window.addEventListener('IRIS:continuity-session-resumed', (event) => {
            this._replaceChatHistory(event.detail || {});
        });

        // F17: apps installed from Iris Store join the catalog before the desktop is built
        // (at most 4 s; without Core's answer only the bundled apps load).
        await loadInstalledApps();
        refreshAppCatalog();

        // 10a. Hermes Activity Canvas — the desk monitor becomes a
        // lightweight workbench showing whether Hermes is idle,
        // thinking, using tools/skills, or waiting on something.
        this.activityCanvas = new HermesActivityCanvas({
            room: this.room,
            camera: this.camera,
            renderer: this.renderer,
            initialTheme: this.config.visual_theme_selected ? this.config.visual_theme : '',
            irisVersion: () => this.config?.iris_version || '',
            onOpen: () => this._enterWorkbenchFocusMode(),
            onClose: () => this._exitWorkbenchFocusMode(),
            onOpenChat: () => openChatSurface(this),
            acquireCamera: (consumer, options) => this.panel?.acquireCamera?.(consumer, options),
            releaseCamera: (consumer) => this.panel?.releaseCamera?.(consumer),
            getCameraStream: () => this.panel?.camStream || null,
            getCameraError: () => this.panel?.cameraError || '',
            onVisionSettingsChanged: (state) => this._applyVisionAssistantState(state),
            onPrepareNotificationConversation: draft => prepareNotificationChatDraft(
                this.panel, draft, () => {
                    this.activityCanvas?.close?.();
                    this.panel?.toggle?.(true);
                },
            ),
            onFocusDesk: () => {
                if (this.inspectorMode) this.transitionToInspectPreset('deskView');
            },
        });
        // «Avisar a Iris»: the shell already showed what goes and from which app; Core frames it as
        // the app's information and answers each message. Once Core took it, the chat shows it as
        // the person's message, naming the app.
        this.askIris = askIrisSender({
            send: (message) => this.ws?.connected === true && this.ws.send('app_message', message) === true,
            onAccepted: (appId, appName, request) => {
                this.panel?.addMessage?.('user', `${appName}: ${request.text}`);
                this.activityCanvas?.handleUserMessage?.(request.text);
            },
        });
        // IRIS cannot answer: the chat and the home say why, with «Configura tu IA» or «Reiniciar motor».
        this.engineStatus = new EngineStatus({
            onChange: ({ state }) => {
                this.activityCanvas?.setEngineState?.(state);
                this.panel?.setEngineState?.(state);
            },
            // The setup opens only on the PC where IRIS runs.
            onConfigure: ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
                ? () => requestDesktopSetup(window, 'ai') || this.ws?.send('launch_wizard', { section: 'ai' }) === true
                : null,
        });
        this.engineStatus.mount(this.panel.chatComposer?.parentNode, this.panel.chatComposer);
        this.engineStatus.mount(this.activityCanvas.engineNoticeHost);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) void this.engineStatus.checkAi(); });
        this.activityCanvas.onAskIris = (appId, appName, request) => this.askIris.send(appId, appName, request);
        document.getElementById('btn-iris-os')?.addEventListener('click', () => {
            this.activityCanvas?.open?.();
        });
        // Quiet update notice: a dot on «Buscar actualizaciones», never a spoken message.
        this._startUpdateNotice();
        // Control center quick access: straight into IRIS OS, where these live.
        document.getElementById('panel-open-updates')?.addEventListener('click', () => {
            this.panel?.close?.();
            void this.activityCanvas?.openSystemUpdates?.();
        });
        document.getElementById('panel-open-permissions')?.addEventListener('click', () => {
            this.panel?.close?.();
            this.activityCanvas?.openApp?.('permissions');
        });
        connectReportButtons(document.getElementById('panel-shortcuts'), { version: () => this.config?.iris_version || '' });
        // F17: after Iris Store reloads the page to add or remove an app, return to the desktop.
        this.activityCanvas?.resumeAfterReload?.();
        window.addEventListener('IRIS:cron-activity', (ev) => {
            this.activityCanvas?.pushEvent?.(ev.detail || {});
        });
        window.addEventListener('IRIS:hermes-activity', (ev) => {
            this.activityCanvas?.pushEvent?.(ev.detail || {});
        });

        // 10b. Ambient Audio
        this.ambientAudio = new AmbientAudio();
        await this.ambientAudio.init();
        this.panel.ambientAudio = this.ambientAudio;  // wire for toggle/volume
        if (this.room) {
            // Each room has its own sound; it follows every way of changing the room.
            this.ambientAudio.setRoomTheme(this.room.currentTheme);
            this.room.themeListeners.add((name) => this.ambientAudio?.setRoomTheme(name));
        }

        // 11. WebSocket
        this.ws = new WebSocketManager();
        // Expose for panel.js (WebRTC Host / Remote buttons read it).
        // Without this, `new HostClient(window._irisWs, …)` and
        // `new RemoteClient(window._irisWs)` blow up with TypeError.
        window._irisWs = this.ws;
        this.ws.onMessage = (type, payload) => this._handleMessage(type, payload);
        this.ws.onConnectionChange = (connected) => {
            this.announcer?.connection(connected);
            this.manualVoice?.setConnected(connected);
            if (connected) void this.animationLibrary?.refresh();
            if (connected) this.activityCanvas?.catchUpInstalledApps?.();
            if (!connected) {
                this.animationDirector?.resetActivity();
                this.roomRoutines?.connectionLost();
            }
            this.panel?.setRuntimeConnection?.(connected);
            if (!connected) {
                this.speechPresentation.reset();
                this.subtitles?.hide();
                this._screenSnapshots?.cancel();
                this._desktopActions?.cancel();
                this._backgroundApprovals?.cancel();
                this.calendarNotice.close();
                this._setWakeUiState({ active: this.hermesWakeActive, state: 'disconnected' });
                this._resolveCameraLease(false);
                if (this.panel?.camActive || this.panel?.camStarting) {
                    this.panel?._stopCamera?.({ releaseLease: false });
                }
            }
        };
        this.panel.requestCameraLease = (confirmed = false) => this._requestCameraLease({ confirmed });
        this.panel.releaseCameraLease = () => {
            this.ws?.send('camera_lease_release', {});
        };
        // F03b: one photo when Core asks for it (the user asked Iris to look).
        // The user's click (or a remembered destination) is the confirmation.
        this._snapshotPrompt = new SnapshotPrompt();
        this._snapshots = new SnapshotRequests({
            send: (result) => this.ws?.send('vision_snapshot_result', result),
            acquire: (consumer) => this.panel?.acquireCamera?.(consumer, { confirmed: true }) ?? Promise.resolve(null),
            release: (consumer) => this.panel?.releaseCamera?.(consumer),
            isCameraActive: () => Boolean(this.panel?.camActive),
            cameraError: () => this.panel?.cameraError || '',
            prompt: this._snapshotPrompt,
        });
        this._snapshotPrompt.onCancel = (requestId) => this._snapshots.cancel(requestId, 'user');
        this._screenSnapshots = new ScreenSnapshotRequests({
            send: result => this.ws?.send('screen_snapshot_result', result),
        });
        // A desktop action Iris asked for under «Preguntar» (core.desktop_actions).
        this._desktopActions = new DesktopActionRequests({
            send: result => this.ws?.send('desktop_action_answer', result),
        });
        // An approval a background task waits for (core.background_tasks).
        this._backgroundApprovals = new BackgroundApprovalRequests({
            send: result => this.ws?.send('background_approval_answer', result),
        });
        this.ws.connect();
        this._bindSurfaceProtocol();

        // 12. Drag-and-drop VRM loading
        this._setupDragAndDrop();

        // 13. Window resize (debounced — mobile virtual keyboards fire
        // dozens of resize events as they animate in/out, and doing a
        // full layout recompute on every one tanks scroll perf).
        this._resizeDebounceId = null;
        window.addEventListener('resize', () => {
            if (this._resizeDebounceId) clearTimeout(this._resizeDebounceId);
            this._resizeDebounceId = setTimeout(() => {
                this._resizeDebounceId = null;
                this._onResize();
            }, 150);
        });

        // 14. Quick identity change from side panel. Its avatar actions reserve
        // their place first, in the same order as drag and drop (Codex qa10, C2).
        window.addEventListener('IRIS:avatar-reserve', e => this._reserveAvatarSelection(e));
        window.addEventListener('IRIS:identity-change', e => this._handleIdentityChange(e));
        // A surface outside IRIS OS (the chat's model selector) opens one of its apps.
        window.addEventListener('IRIS:open-os-app', (event) => {
            const app = String(event.detail?.app || '').trim();
            if (app) this.activityCanvas?.openCommandSurface?.(app);
        });

        // 15. Inspector mode button
        document.getElementById('btn-inspector')?.addEventListener('click', () => {
            this._toggleInspectorMode();
        });
        document.getElementById('inspect-top-toggle')?.addEventListener('click', () => {
            this._toggleInspectorMode();
        });
        document.getElementById('touch-top-toggle')?.addEventListener('click', () => this._toggleTouchMode());
        window.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && this.touchReactions?.active) this._toggleTouchMode(false);
        });
        this._setupInspectPresetButtons();
        this._setupRoomHotspotButtons();

        // 16. Room selector HUD
        document.querySelectorAll('.room-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const roomName = btn.dataset.room;
                document.querySelectorAll('.room-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                if (this.room) {
                    this.config.room_theme = roomName;
                    this.room.setTheme(roomName);
                    // Sync the panel theme select too
                    const sel = document.getElementById('theme-select');
                    if (sel) sel.value = roomName;
                }
            });
        });

        // One quick microphone button. Wake remains in settings.
        this.manualVoice = new ManualVoiceController({
            button: document.getElementById('btn-hermes-voice'),
            sendConversation: payload => this.ws?.send('voice_conversation', payload),
            openPermissions: () => this.activityCanvas?.openApp('permissions'),
            openVoiceSettings: ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
                ? () => requestDesktopSetup(window, 'voice') || this.ws?.send('launch_wizard', { section: 'voice' }) === true
                : null,
            useWindowsVoice: ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname) ? async () => {
                const response = await fetch('/api/voice/windows', { method: 'POST' });
                const data = await response.json().catch(() => ({}));
                if (!response.ok || !data.message) throw new Error(data.message || 'No pude cambiar la voz. Vuelve a intentarlo.');
                return data.message;
            } : null,
            notice: (text) => this.subtitles?.show(text, 5000),
            onState: (state) => {
                if (this.ws?.connected) this.animationDirector?.handleRuntimeEvent('hermes_voice_state', state);
                if (!this.activityCanvas) return;
                this.activityCanvas._manualVoiceRuntime = state;
                if (this.activityCanvas._open) this.activityCanvas._renderDashboard();
            },
        });
        this.manualVoice.setConnected(this.ws?.connected);
        if (this.ws?.connected) this.manualVoice.setConversationAvailable(this._supportsVoiceConversation);
        const openRequestedApp = () => {
            if (location.hash === '#permissions') this.activityCanvas?.openApp('permissions');
        };
        openRequestedApp();
        window.addEventListener('hashchange', openRequestedApp);
        window.addEventListener('IRIS:hermes-wake-toggle', () => this._toggleHermesWake());
        window.addEventListener('IRIS:hermes-wake-runtime-sync', (ev) => {
            this._setWakeUiState(ev.detail || {});
        });

        // Camera preview and local analysis have independent lifetimes. A one-shot
        // photo (Iris asked for it, or the chat's camera button) needs a frame only,
        // so it never loads the local analysis; a feature that joins later does.
        window.addEventListener('IRIS:camera-started', (ev) => {
            const videoEl = ev.detail?.videoEl;
            if (!videoEl) return;
            this.activityCanvas?.setSharedCameraStream?.(ev.detail?.stream || this.panel?.camStream || null);
            if (ev.detail?.analysis === false) this._renderVisionPrivacyIndicator();
            else void this._startCameraAnalysis(videoEl);
        });
        window.addEventListener('IRIS:camera-analysis-wanted', (ev) => {
            void this._startCameraAnalysis(ev.detail?.videoEl);
        });
        window.addEventListener('IRIS:camera-stopped', () => {
            this._cameraAnalysisGeneration += 1;
            this._cameraAnalysisNoticeShown = false;
            this.mocap?.stop();
            this._visionAnalyzerState = 'off';
            this._visionAnalyzerError = '';
            this.activityCanvas?.setSharedCameraStream?.(null);
            this._renderVisionPrivacyIndicator();
        });

        await this._prepareShaders();

        // Keep the welcome screen until the first frame is rendered.
        this._awaitingFirstFrame = true;
        this._animate();

        // Expose to window for pose-menu and debug access.
        window.iris = this;
        window.IRIS = this;

        console.log('IRIS face layer initialized');
    }

    /** What the first frames, her jump and her emotions draw with, before the first of them. */
    async _prepareShaders() {
        const { renderer, scene, camera } = this;
        this.loadingProgress.report('image');
        try {
            this.touchReactions?.update();   // her face gets its touch shader now, not a frame later
            this.sceneActions?.prepareTeleport(renderer, camera, requestClippedShaders);
            requestPassShaders(renderer, this.composer.passes);
            requestShaders(renderer, scene, camera);
            this.emotionFx?.prepare(renderer, camera);
            await prepareFirstFrame(renderer, scene, { onProgress: (part) => this.loadingProgress.report('image', part) });
        } catch (error) {
            console.warn('[render] The shaders will be prepared as they are drawn:', error);
        }
        this.sceneActions?.prepareTeleport(renderer, camera);   // and drawn once, out of sight
    }

    _normalizeUiText() {
        normalizeRoomText(document, this.config.iris_version || '');
    }

    // ── Inspector Mode — Free orbit, no room ─────────────────

    _setupInspectPresetButtons() {
        this._roomAtmosphereControls?.dispose();
        this._roomAtmosphereControls = bindRoomAtmosphereControls(document.getElementById('inspect-room-atmosphere-controls'), () => this.room?.atmosphere);
        const tray = document.getElementById('inspect-camera-presets');
        if (tray) tray.querySelectorAll('[data-camera-preset]').forEach((btn) => {
            btn.addEventListener('click', () => {
                this.transitionToInspectPreset(btn.dataset.cameraPreset);
            });
        });
        document.getElementById('inspect-reset-camera')?.addEventListener('click', () => {
            this.transitionToInspectPreset(DEFAULT_INSPECT_PRESET);
        });
        document.getElementById('inspect-exit')?.addEventListener('click', () => {
            if (this.inspectorMode) this._toggleInspectorMode();
        });
        this._setInspectPresetHudVisible(false);
    }

    _enterWorkbenchFocusMode() {
        if (this.inspectorMode) {
            this._toggleInspectorMode();
        }
        this.panel?.close?.();
        this._roomSurfaceVisibility ??= new RoomSurfaceVisibility();
        this._roomSurfaceVisibility.hide(this.activityCanvas?.panel);
        document.body.classList.add('IRIS-workbench-focus');
    }

    _exitWorkbenchFocusMode() {
        document.body.classList.remove('IRIS-workbench-focus');
        this._roomSurfaceVisibility?.restore();
    }

    _setupRoomHotspotButtons() {
        document.querySelectorAll('[data-room-action]').forEach((btn) => {
            const roomAction = getRoomAction(btn.dataset.roomAction);
            if (roomAction?.enabled === false) {
                btn.classList.add('disabled-action');
                btn.setAttribute('aria-disabled', 'true');
                btn.title = `${roomAction.label || btn.textContent.trim()} aún no está disponible`;
            }
            btn.addEventListener('click', () => {
                const action = btn.dataset.roomAction;
                const roomAction = getRoomAction(action);
                if (roomAction?.enabled === false) {
                    this._setActiveInspectZone(btn.dataset.zone || 'overview');
                    return;
                }
                this.sceneActions?.execute?.(action);
                if (roomAction?.enabled !== false && roomAction?.expression && this.avatarManager) {
                    this._setEmotion(roomAction.expression);
                }
                if (this.inspectorMode && roomAction?.cameraPreset) {
                    this.transitionToInspectPreset(roomAction.cameraPreset);
                }
                this._setActiveRoomActionButton(action);
            });
        });
        this._setRoomHotspotHudVisible(false);
    }

    _setInspectPresetHudVisible(visible) {
        const hud = document.getElementById('inspect-room-hud');
        if (hud) {
            hud.hidden = !visible;
            hud.classList.toggle('active', visible);
        }
        document.getElementById('inspect-camera-presets')?.classList.toggle('active', visible);
        this._setRoomHotspotHudVisible(visible);
    }

    _setRoomHotspotHudVisible(visible) {
        document.getElementById('room-hotspot-actions')?.classList.toggle('active', visible);
    }

    _setActiveInspectPresetButton(name) {
        document.querySelectorAll('[data-camera-preset]').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.cameraPreset === name);
        });
        this.activeInspectPreset = name;
        this._setActiveInspectZone(INSPECT_ZONE_BY_PRESET[name] || 'overview', name);
    }

    _setActiveRoomActionButton(action) {
        const roomAction = getRoomAction(action);
        const actionId = roomAction?.id || action;
        document.querySelectorAll('[data-room-action]').forEach((btn) => {
            const btnAction = getRoomAction(btn.dataset.roomAction);
            btn.classList.toggle('active',
                btn.dataset.roomAction === action || btnAction?.id === actionId);
        });
        const zone = INSPECT_ZONE_BY_HOTSPOT[roomAction?.targetHotspot]
            || INSPECT_ZONE_BY_PRESET[roomAction?.cameraPreset]
            || document.querySelector(`[data-room-action="${action}"]`)?.dataset.zone
            || 'overview';
        this._setActiveInspectZone(zone);
    }

    _setActiveInspectZone(zone = 'overview', presetName = this.activeInspectPreset) {
        const normalized = zone || 'overview';
        document.querySelectorAll('[data-zone]').forEach((el) => {
            el.classList.toggle('zone-active', el.dataset.zone === normalized);
        });
        const label = document.getElementById('inspect-selected-zone');
        if (label) {
            const presetLabel = document
                .querySelector(`[data-camera-preset="${presetName}"]`)
                ?.textContent
                ?.trim();
            const zoneLabel = INSPECT_ZONE_LABELS[normalized] || INSPECT_ZONE_LABELS.overview;
            label.textContent = presetLabel ? `${zoneLabel} · ${presetLabel}` : zoneLabel;
        }
    }

    _ensureOrbitControls() {
        if (!this.orbitControls) {
            this.orbitControls = new OrbitControls(this.camera, this.renderer.domElement);
            this.orbitControls.enableDamping = true;
            this.orbitControls.dampingFactor = 0.06;
            this.orbitControls.minDistance = 0.8;
            this.orbitControls.maxDistance = 16;
            this.orbitControls.addEventListener('start', () => { this._framedRoomPreset = null; });
        }
        return this.orbitControls;
    }

    transitionToInspectPreset(name, opts = {}) {
        const sourcePreset = INSPECT_CAMERA_PRESETS[name];
        if (!sourcePreset || !this.camera) return false;
        const preset = ROOM_DETAIL_PRESETS[name]
            ? frameRoomPreset(sourcePreset, this.camera.aspect) : sourcePreset;
        this._framedRoomPreset = ROOM_DETAIL_PRESETS[name] ? name : null;

        const controls = this._ensureOrbitControls();
        const target = new THREE.Vector3(...preset.target);
        const position = new THREE.Vector3(...preset.position);
        controls.maxDistance = Math.max(16, position.distanceTo(target) * 1.05);
        const duration = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
            ? 0 : (opts.duration ?? preset.duration ?? 700);

        this.activeInspectPreset = name;
        this._setActiveInspectPresetButton(name);

        if (opts.immediate || duration <= 0) {
            this.camera.position.copy(position);
            this.camera.fov = preset.fov ?? this.camera.fov;
            this.camera.updateProjectionMatrix();
            controls.target.copy(target);
            this.camera.lookAt(target);
            controls.enabled = !!this.inspectorMode;
            controls.update();
            this.inspectPresetTransition = null;
            return true;
        }

        this.inspectPresetTransition = {
            startedAt: performance.now(),
            duration,
            fromPosition: this.camera.position.clone(),
            toPosition: position,
            fromTarget: controls.target.clone(),
            toTarget: target,
            fromFov: this.camera.fov,
            toFov: preset.fov ?? this.camera.fov,
        };
        controls.enabled = false;
        return true;
    }

    _updateInspectCameraTransition() {
        const transition = this.inspectPresetTransition;
        if (!transition || !this.camera) return false;

        const controls = this._ensureOrbitControls();
        const raw = (performance.now() - transition.startedAt) / transition.duration;
        const t = THREE.MathUtils.clamp(raw, 0, 1);
        const eased = t * t * (3 - 2 * t);

        this.camera.position.lerpVectors(
            transition.fromPosition,
            transition.toPosition,
            eased,
        );
        controls.target.lerpVectors(
            transition.fromTarget,
            transition.toTarget,
            eased,
        );
        this.camera.fov = THREE.MathUtils.lerp(transition.fromFov, transition.toFov, eased);
        this.camera.updateProjectionMatrix();
        this.camera.lookAt(controls.target);
        controls.update();

        if (t >= 1) {
            this.camera.position.copy(transition.toPosition);
            controls.target.copy(transition.toTarget);
            this.camera.fov = transition.toFov;
            this.camera.updateProjectionMatrix();
            this.camera.lookAt(controls.target);
            controls.enabled = !!this.inspectorMode;
            controls.update();
            this.inspectPresetTransition = null;
        }

        return true;
    }

    /**
     * «Mimos»: the camera comes close to her face, so petting her head and touching her cheeks
     * are easy, and she stays where she is. Explore and Mimos never run together.
     */
    _toggleTouchMode(on = !this.touchReactions?.active) {
        if (!this.touchReactions) return;
        if (on && this.inspectorMode) this._toggleInspectorMode();
        this.touchReactions.setActive(on);
        const toggle = document.getElementById('touch-top-toggle');
        toggle?.classList.toggle('active-mode', on);
        toggle?.setAttribute('aria-pressed', String(on));
        if (on) this.subtitles?.show('Mimos: acaricia su cabeza o sus mejillas. Esc para salir.', 4200);
    }

    /** Touch moods go through the emotion system, without covering one the agent gave her. */
    _touchMood(emotion) {
        const current = this.speechPresentation?.emotion ?? 'neutral';
        if (emotion) {
            if (current !== 'neutral' && current !== this._touchEmotion) return;
            this._touchEmotion = emotion;
            this._setEmotion(emotion);
        } else if (this._touchEmotion) {
            const ours = current === this._touchEmotion;
            this._touchEmotion = null;
            if (ours) this._setEmotion('neutral');
        }
    }

    _toggleInspectorMode() {
        if (!this.inspectorMode && this.touchReactions?.active) this._toggleTouchMode(false);
        this.inspectorMode = !this.inspectorMode;
        this.renderer?.domElement?.classList?.toggle('iris-orbit-cursor', this.inspectorMode);
        this.avatarZoom?.setExploring(this.inspectorMode);
        // The rim-light panel only works from the conversation camera; seen
        // from Explore angles it floats as two translucent columns.
        const rimPanel = this.room?.getObject?.('avatar_soft_rim_panel');
        if (rimPanel) rimPanel.visible = !this.inspectorMode;
        const btn = document.getElementById('btn-inspector');

        if (this.inspectorMode) {
            this.activityCanvas?.close?.();
            this.panel?.close?.();
            // Phase 1 room redesign: keep the room visible in inspector
            // so the user can orbit the complete apartment shell, not just
            // the avatar against an empty background.
            if (this.room) this.room.setVisible(true);

            // Enable OrbitControls
            this._ensureOrbitControls();
            this.orbitControls.enabled = true;
            this._setInspectPresetHudVisible(true);
            this.transitionToInspectPreset(DEFAULT_INSPECT_PRESET);

            // Inspector wants to see details → boost exposure temporarily.
            // We stash the room-mode value so toggling back restores it.
            if (this.renderer) {
                this._savedExposure = this.renderer.toneMappingExposure;
                this.renderer.toneMappingExposure = 1.05;
            }

            btn?.classList.add('active-mode');
            document.getElementById('inspect-top-toggle')?.classList.add('active-mode');
            this.subtitles?.show('Explora la habitación: arrastra para girar la cámara', 2500);
            console.log('Inspector mode ON');

        } else {
            // Restore room
            if (this.room) this.room.setVisible(true);

            // Disable orbit
            if (this.orbitControls) this.orbitControls.enabled = false;
            this.inspectPresetTransition = null;
            this._setInspectPresetHudVisible(false);
            this._setActiveInspectPresetButton(null);
            this._setActiveRoomActionButton(null);
            this.activeInspectPreset = null;
            this._framedRoomPreset = null;

            // Restore default camera — closer than before so the avatar
            // takes up a larger portion of the frame (was 0,1.5,6).
            this.camera.position.set(0.34, 1.38, 4.95);
            this.camera.lookAt(0.08, 0.66, 0);
            this.camera.fov = 45;
            this.camera.updateProjectionMatrix();

            // Restore room-mode exposure
            if (this.renderer && typeof this._savedExposure === 'number') {
                this.renderer.toneMappingExposure = this._savedExposure;
            }

            // Explorar only moves the camera: she stays wherever a routine or an order left her
            // (seated, lying, at the window), and a walk under way goes on to its end. Putting
            // her back in the middle here was a bare root snap: her hair and clothes were yanked
            // across the room, and a routine's rest went on pointing at a bed she had left.
            // The room camera comes straight to the view of her spot, or home if it has none.
            this.conversationCamera?.reset(this.sceneActions?.framedSpot?.()?.view);

            btn?.classList.remove('active-mode');
            document.getElementById('inspect-top-toggle')?.classList.remove('active-mode');
            this.subtitles?.show('Volviendo a la habitación…', 1500);
            console.log('Inspector mode OFF');
        }
    }

    // ── Native Hermes wake-word toggle ──────────────────────

    async _handleCommandAction({ command = '', args = '', item = {} } = {}) {
        const action = item.action || command;
        const cleanArgs = String(args || '').trim().toLowerCase();
        if (action === 'palette') {
            this.panel?.openCommandPalette?.();
            return;
        }
        if (action === 'chat') {
            openChatSurface(this);
            return;
        }
        if (action === 'reasoning') {
            if (!cleanArgs) {
                this.panel?.addMessage?.('system', `Razonamiento actual: ${this.panel.getReasoningEffort()}. Usa /reasoning none|low|medium|high.`);
                return;
            }
            const effort = cleanArgs.split(/\s+/, 1)[0];
            if (!['none', 'low', 'medium', 'high'].includes(effort) || cleanArgs.includes('--global')) {
                this.panel?.addMessage?.('system', 'IRIS OS admite /reasoning none, low, medium o high. Los demás niveles solo existen en la consola del motor de IA.');
                return;
            }
            this.panel.setReasoningEffort(effort);
            this.panel?.addMessage?.('system', `Razonamiento cambiado a ${effort}.`);
            return;
        }
        if (action === 'model') {
            // F01: the selector shows Hermes' inventory and confirms the
            // model per turn; a typed model name cannot name its provider.
            this.activityCanvas?.close?.();
            this.panel?.toggle?.(true);
            this.panel?.modelSelector?.open?.();
            if (cleanArgs) {
                this.panel?.addMessage?.('system', 'Elige el modelo en el selector: así IRIS sabe de qué proveedor es y el motor confirma cuál respondió.');
            }
            return;
        }
        if (action === 'wake') {
            if (!cleanArgs || cleanArgs === 'status') {
                try {
                    const response = await fetch('/api/hermes-wake/settings?probe=false');
                    const snapshot = await response.json();
                    if (!response.ok) throw new Error(snapshot.detail || `HTTP ${response.status}`);
                    const active = !!snapshot.runtime?.active;
                    const phrase = snapshot.runtime?.phrase || snapshot.phrase || 'hey hermes';
                    const tip = isEngineWakePhrase(phrase) ? ' Puedes elegir otra en Ajustes, «Activación por voz».' : '';
                    this.panel?.addMessage?.('system', active
                        ? `Escucha activa. ${wakeListeningLabel(phrase)}.${tip}`
                        : `Escucha apagada. Frase configurada: “${phrase}”.${tip}`);
                } catch (error) {
                    this.panel?.addMessage?.('system', errorText(error, 'No pude consultar la escucha por voz. Vuelve a intentarlo.'));
                }
                return;
            }
            if (!['on', 'off'].includes(cleanArgs)) {
                this.panel?.addMessage?.('system', 'Usa /wake on, /wake off o /wake status.');
                return;
            }
            const target = cleanArgs === 'on';
            await this._toggleHermesWake(target);
            return;
        }
        this.activityCanvas?.openCommandSurface?.(action);
    }

    async _toggleHermesWake(targetActive = !this.hermesWakeActive) {
        if (this._wakeTogglePromise) return this._wakeTogglePromise;
        const transition = this._performHermesWakeToggle(Boolean(targetActive));
        this._wakeTogglePromise = transition;
        try {
            return await transition;
        } finally {
            if (this._wakeTogglePromise === transition) this._wakeTogglePromise = null;
        }
    }

    async _performHermesWakeToggle(targetActive) {
        const previousActive = this.hermesWakeActive;
        if (targetActive) {
            this._setWakeUiState({ active: false, state: 'arming' });
            this.subtitles?.show('Preparando la escucha de IRIS…', 2600);
        }
        try {
            const response = await fetch('/api/hermes-wake/runtime', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ active: targetActive }),
            });
            const state = await response.json();
            if (!response.ok) {
                throw new Error(state.detail || state.error || state.hint || state.reason || 'No se pudo cambiar la escucha de IRIS.');
            }
            this._setWakeUiState(state);
            window.dispatchEvent(new CustomEvent('IRIS:hermes-wake-settings-changed', {
                detail: { enabled: targetActive, phrase: state.phrase, provider: state.provider },
            }));
            this.subtitles?.show(
                targetActive ? `Escucha activa · ${wakeSayText(state.phrase)}` : 'Escucha de IRIS desactivada',
                2600,
            );
        } catch (error) {
            const message = errorText(error, 'No pude controlar la escucha de IRIS.');
            let reconciled = {
                active: previousActive,
                state: previousActive ? 'listening' : 'error',
            };
            try {
                // A failed OFF request must never paint the ear as disabled
                // while Hermes may still own the microphone. Query runtime
                // truth without the slower dependency probe before rendering.
                const statusResponse = await fetch('/api/hermes-wake/settings?probe=false');
                const snapshot = await statusResponse.json();
                if (statusResponse.ok && snapshot.runtime) {
                    reconciled = { ...reconciled, ...snapshot.runtime };
                    window.dispatchEvent(new CustomEvent('IRIS:hermes-wake-settings-changed', {
                        detail: snapshot,
                    }));
                }
            } catch {
                // Preserve the last confirmed state when reconciliation is
                // unavailable; never assume that a microphone was released.
            }
            this._setWakeUiState({
                ...reconciled,
                state: reconciled.active ? (reconciled.state || 'listening') : 'error',
                error: message,
            });
            this.subtitles?.show(message, 4200);
        }
    }

    _setWakeUiState(payload = {}) {
        const active = !!payload.active;
        this.hermesWakeActive = active;
        window.dispatchEvent(new CustomEvent('IRIS:hermes-wake-state', { detail: payload }));
    }

    async _loadVisionAssistantState() {
        const version = this.activityCanvas?._visionStateVersion || 0;
        try {
            const response = await fetch('/api/vision-assistant/settings', { cache: 'no-store' });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const state = await response.json();
            if (version !== (this.activityCanvas?._visionStateVersion || 0)) return;
            this.activityCanvas?.applyVisionAssistantState?.(state);
        } catch (err) {
            console.warn('[vision] could not load local settings:', err);
        }
    }

    async _disableVisionAssistantFromKillSwitch() {
        const disabled = {
            ...this.visionAssistant,
            enabled: false,
            paused: false,
            paused_until: 0,
            state: 'off',
        };
        this.activityCanvas?.applyVisionAssistantState?.(disabled);
        try {
            const response = await fetch('/api/vision-assistant/settings', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ enabled: false, pause_minutes: 0 }),
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            this.activityCanvas?.applyVisionAssistantState?.(await response.json());
        } catch (err) {
            console.warn('[vision] kill switch could not persist settings:', err);
            this.subtitles?.show('Cámara cerrada; no pude guardar que el asistente de visión quede apagado.', 3200);
        }
    }

    _applyVisionAssistantState(payload = {}) {
        const next = { ...(payload || {}) };
        const confirmed = next.camera_confirmation_granted === true;
        delete next.camera_confirmation_granted;
        this.visionAssistant = { ...this.visionAssistant, ...next };
        this._scheduleVisionAssistantResume();
        this._renderVisionPrivacyIndicator();
        this._syncVisionAssistantCamera({ confirmed });
    }

    _scheduleVisionAssistantResume() {
        if (this._visionResumeTimer) clearTimeout(this._visionResumeTimer);
        this._visionResumeTimer = null;
        const pausedUntil = Number(this.visionAssistant.paused_until || 0);
        const delay = pausedUntil * 1000 - Date.now();
        if (!this.visionAssistant.enabled || !Number.isFinite(delay) || delay <= 0) return;
        this._visionResumeTimer = setTimeout(() => {
            this._visionResumeTimer = null;
            const resumed = {
                ...this.visionAssistant,
                paused: false,
                paused_until: 0,
                state: 'waiting_camera',
            };
            // Update both surfaces immediately, then reconcile with Core. The
            // persisted timestamp has already expired, so no write is needed.
            this.activityCanvas?.applyVisionAssistantState?.(resumed);
            this._loadVisionAssistantState();
        }, delay + 100);
    }

    async _syncVisionAssistantCamera({ confirmed = false } = {}) {
        if (!this.panel) return;
        const paused = Number(this.visionAssistant.paused_until || 0) > Date.now() / 1000;
        if (!this.visionAssistant.enabled || paused || document.visibilityState === 'hidden') {
            this._visionCameraRequestToken += 1;
            this.panel.releaseCamera?.('vision-assistant');
            return;
        }
        const lease = this.visionAssistant.camera || {};
        const cameraVerdict = this.visionAssistant.permissions?.camera?.verdict;
        if (!confirmed && cameraVerdict && cameraVerdict !== 'allow') return;
        if (!confirmed && lease.active && lease.surface_id && lease.surface_id !== this.surfaceId) {
            return;
        }
        if (this._visionCameraPending) return;
        const requestToken = ++this._visionCameraRequestToken;
        this._visionCameraPending = true;
        try {
            await this.panel.acquireCamera?.('vision-assistant', { confirmed });
        } finally {
            this._visionCameraPending = false;
            const becamePaused = Number(this.visionAssistant.paused_until || 0) > Date.now() / 1000;
            const requestIsStale = requestToken !== this._visionCameraRequestToken;
            if (
                requestIsStale
                || !this.visionAssistant.enabled
                || becamePaused
                || document.visibilityState === 'hidden'
            ) {
                this.panel.releaseCamera?.('vision-assistant');
            }
            this._renderVisionPrivacyIndicator();
            // A pause may have expired while an older permission request was
            // settling. Re-evaluate once so the current state always wins.
            if (requestIsStale && this.visionAssistant.enabled && !becamePaused) {
                this._syncVisionAssistantCamera();
            }
        }
    }

    /** Local analysis (MediaPipe) once per camera session; a failure is retried next time. */
    async _startCameraAnalysis(videoEl) {
        if (!videoEl || !this.panel?.camActive) return;
        if (this._visionAnalyzerState === 'error') { this._noticeCameraAnalysisFailure(); return; }
        if (this._visionAnalyzerState !== 'off') return;  // loading or ready for this camera
        const generation = ++this._cameraAnalysisGeneration;
        this._visionAnalyzerState = 'loading';
        this._renderVisionPrivacyIndicator();
        try {
            if (!this.mocap) this.mocap = new CameraMocap();
            await this.mocap.start(videoEl);
            if (generation !== this._cameraAnalysisGeneration || !this.panel?.camActive) return;
            this._visionAnalyzerState = this.mocap.running ? 'ready' : 'off';
            this._renderVisionPrivacyIndicator();
        } catch (err) {
            if (generation !== this._cameraAnalysisGeneration || !this.panel?.camActive) return;
            this._visionAnalyzerState = 'error';
            // Kept for the indicator's tooltip: the packaged app has no console to read.
            this._visionAnalyzerError = String(err?.message || err || 'error').slice(0, 160);
            this._renderVisionPrivacyIndicator();
            console.warn('[vision] local analysis unavailable:', err);
            this._noticeCameraAnalysisFailure();
        }
    }

    /** Only Vision Assistant needs the analysis: the indicator shows the rest quietly. */
    _noticeCameraAnalysisFailure() {
        const paused = Number(this.visionAssistant.paused_until || 0) > Date.now() / 1000;
        if (!this.visionAssistant.enabled || paused || this._cameraAnalysisNoticeShown) return;
        this._cameraAnalysisNoticeShown = true;
        this.subtitles?.show('La cámara funciona, pero el asistente de visión no pudo arrancar en este equipo. '
            + 'Puedes seguir usando la cámara y las fotos.', 6000);
    }

    _renderVisionPrivacyIndicator() {
        const indicator = document.getElementById('vision-privacy-indicator');
        if (!indicator) return;
        const cameraActive = !!this.panel?.camActive;
        const paused = !!this.visionAssistant.enabled
            && Number(this.visionAssistant.paused_until || 0) > Date.now() / 1000;
        const analysisActive = !!this.visionAssistant.enabled && !paused && cameraActive;
        const state = analysisActive && this._visionAnalyzerState === 'ready'
            ? 'observing'
            : analysisActive && this._visionAnalyzerState === 'loading'
                ? 'loading'
                : analysisActive && this._visionAnalyzerState === 'error'
                    ? 'error'
                    : paused
                        ? 'paused'
                        : cameraActive
                            ? 'camera'
                            : 'waiting';
        indicator.hidden = !this.visionAssistant.enabled && !cameraActive;
        indicator.dataset.state = state;
        if (state === 'error' && this._visionAnalyzerError) {
            indicator.title = `El análisis local no pudo arrancar: ${this._visionAnalyzerError}`;
        } else indicator.removeAttribute?.('title');
        const label = indicator.querySelector('.vision-privacy-state');
        if (label) {
            const labels = {
                observing: 'Analizando',
                loading: 'Cargando',
                error: 'Error local',
                paused: 'En pausa',
                camera: 'Cámara',
                waiting: 'En espera',
            };
            label.textContent = labels[state] || 'En espera';
        }
    }


    async _fetchConfig() {
        const renderRevision = this._renderRevision || 0;
        const textRevision = this._textRevision || 0;
        try {
            const res = await fetch('/api/config');
            if (res.ok) {
                const data = await res.json();
                if (renderRevision !== (this._renderRevision || 0)) {
                    delete data.render_fps_limit;
                    delete data.render_quality;
                }
                if (textRevision !== (this._textRevision || 0)) delete data.text_size;
                this.config = { ...this.config, ...data };
                this._frameLimiter.setLimit(this.config.render_fps_limit);
                this.graphicsQuality?.setQuality(this.config.render_quality);
                this._setTextSize?.(this.config.text_size);
                
                // Prevent browser CORS/Local Resource errors:
                // Convert absolute OS paths (C:\...\my_model.glb) into the /avatars/ HTTP route
                if (this.config.avatar_vrm_path
                    && !this.config.avatar_vrm_path.startsWith('http')
                    && !this.config.avatar_vrm_path.startsWith('/')) {
                    const filename = this.config.avatar_vrm_path.split(/[/\\]/).pop();
                    if (filename) {
                        this.config.avatar_vrm_path = `/avatars/${filename}`;
                    }
                }
            }
        } catch {
            // Backend not running – use defaults
        }
    }


    // ────────────────────────────────────────────────────────
    //  Three.js setup
    // ────────────────────────────────────────────────────────

    _setupScene() {
        this.scene = new THREE.Scene();
        this.scene.fog = new THREE.FogExp2(0x08111d, 0.011);
    }

    _setupRenderer() {
        this.renderer = new THREE.WebGLRenderer({
            canvas: this.canvas,
            antialias: false, // The offscreen targets provide quality-dependent MSAA.
            alpha: false,
        });
        this.renderer.setSize(window.innerWidth, window.innerHeight);
        this.renderer.setPixelRatio(1); // GraphicsQuality applies the saved resolution after setup.
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        // Was 1.3 → 0.95 → 0.7. VRM MToon shaders already boost their own
        // brightness; exposure above ~0.75 produces the "glowing avatar"
        // look that washes out face details.
        this.renderer.toneMappingExposure = 0.78;
        this.renderer.setClearColor(0x07070d, 1);
        this.renderer.outputColorSpace = THREE.SRGBColorSpace;
        // Still loading, the start itself prepares the picture.
        this.lostGraphics = new LostGraphics({ canvas: this.canvas,
            prepare: () => this._awaitingFirstFrame === false && this._prepareShaders() });
        this.renderer.shadowMap.enabled = false;
        this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        this.renderer.localClippingEnabled = true;   // her jump, and only then: see teleport_effect.js
    }

    _setupCamera() {
        this.camera = new THREE.PerspectiveCamera(
            45, window.innerWidth / window.innerHeight, 0.1, 1000,
        );
        // Closer than the old (0, 1.5, 6) — the avatar is the subject,
        // the room is context. Camera sits at head height, 4.2u back.
        this.camera.position.set(0.34, 1.38, 4.95);
        this.camera.lookAt(0.08, 0.66, 0);
        this.avatarZoom.attachCamera(this.camera);
        this.conversationCamera = new ConversationCamera(this.camera);
    }

    _setupLights() {
        // Second pass of reduction — MToon already emits so much fill that
        // most external lights just wash out features. Keep the rig as a
        // tonal tint, not as the primary illumination.
        // Ambient
        this.scene.add(new THREE.AmbientLight(0xcfe6ff, 0.2));

        // Hemisphere
        const hemi = new THREE.HemisphereLight(0xcfefff, 0x2a1430, 0.24);
        this.scene.add(hemi);

        // Key — Main frontal light
        const key = new THREE.DirectionalLight(0xf2f8ff, 0.28);
        key.position.set(1.8, 3.2, 5);
        this.scene.add(key);

        // Fill — Subtle side fill
        const fill = new THREE.DirectionalLight(0x9fe4ff, 0.14);
        fill.position.set(-3.2, 1.15, 2.2);
        this.scene.add(fill);

        // Rim — Golden backlight for silhouette
        const rim = new THREE.PointLight(0xf36bce, 0.46, 12);
        rim.position.set(-0.5, 1.85, -3.2);
        this.scene.add(rim);

        // Subtle eye catch-lights
        for (const x of [-0.2, 0.2]) {
            const el = new THREE.PointLight(0xffffff, 0.14, 3);
            el.position.set(x, 0.5, 1.5);
            this.scene.add(el);
        }
    }

    _setupPostProcessing() {
        // Habilitar MSAA Nativo para evitar bordes pixelados (jagged edges)
        const renderTarget = new THREE.WebGLRenderTarget(
            window.innerWidth,
            window.innerHeight,
            // HalfFloat evita banding color banding. The stencil buffer lets
            // room.js draw the distant city only through the window opening.
            // The window uses stencil during scene rendering. Postprocessing
            // samples colour only; copying stencil is costly on ANGLE/D3D11.
            { samples: 2, type: THREE.HalfFloatType, stencilBuffer: true, resolveStencilBuffer: false }
        );

        this.composer = new EffectComposer(this.renderer, renderTarget);
        this.composer.addPass(new RenderPass(this.scene, this.camera));
        this._bloomPass = new UnrealBloomPass(
            new THREE.Vector2(window.innerWidth, window.innerHeight),
            0.3, 0.28, 0.9,
        );
        guardBloom(this._bloomPass);
        this.composer.addPass(this._bloomPass);
        // Keep the scene in the stencil-capable target even when bloom is off.
        // The scene targets hold linear colour: the output pass applies the
        // ACES exposure and sRGB encoding that bloom used to apply on screen.
        // A plain copy skipped both and left the room at about half brightness.
        this.composer.addPass(new OutputPass());
        this.graphicsQuality.setQuality(this.config.render_quality);
    }

    // ────────────────────────────────────────────────────────
    //  Drag-and-drop VRM
    // ────────────────────────────────────────────────────────

    _setupDragAndDrop() {
        // Avatar formats: only those that ALREADY carry a humanoid
        // skeleton when dropped. OBJ / FBX / STL are excluded on
        // purpose — the auto-rigger pipeline is fragile for arbitrary
        // meshes and the recommended source (VRoid Hub) only exports
        // VRM anyway. If the user needs to import an FBX rig they go
        // through the wizard's avatar step which has the proper
        // rig-model flow.
        const SUPPORTED = new Set(['vrm', 'glb', 'gltf', 'zip', 'rar', '7z']);
        // Image drag-drop belongs to the chat composer. The page-level
        // handler remains reserved for avatar files (.vrm/.glb/.gltf).
        const IMAGE_EXTS = new Set(['jpg', 'jpeg', 'png', 'webp', 'gif']);

        const body = document.body;
        // Skip the full-page drop overlay when the cursor is inside the
        // chat composer — that area has its OWN drop target (panel.js)
        // and showing both highlights at once is confusing. We check
        // by walking up from the actual event target.
        const isOverComposer = (e) => {
            const t = e.target;
            return t && typeof t.closest === 'function' && t.closest('#chat-composer');
        };
        body.addEventListener('dragover', (e) => {
            if (isOverComposer(e)) { body.classList.remove('drag-hover'); return; }
            e.preventDefault();
            body.classList.add('drag-hover');
        });
        body.addEventListener('dragleave', () => body.classList.remove('drag-hover'));
        body.addEventListener('drop', async (e) => {
            // Composer handler called stopPropagation, but defend in
            // depth — if the drop already attached files to the chat,
            // don't ALSO route the file to the avatar / one-shot image
            // pipelines below.
            if (isOverComposer(e)) { body.classList.remove('drag-hover'); return; }
            e.preventDefault();
            body.classList.remove('drag-hover');

            const file = e.dataTransfer?.files?.[0];
            if (!file) return;

            const ext = file.name.split('.').pop().toLowerCase();

            if (IMAGE_EXTS.has(ext)) {
                this.subtitles?.show(
                    `Suelta la imagen en el chat para que IRIS la analice con el modelo de visión.`,
                    5500,
                );
                return;
            }

            // A split RAR or 7z (.7z.001, .r00) still goes to Core, which explains what to do.
            if (!SUPPORTED.has(ext) && !/(\.part\d+\.rar|\.r\d{2}|\.(7z|zip|rar)\.\d{3}|\.z\d{2})$/i.test(file.name)) {
                this.subtitles?.show(
                    `Formato .${ext} no soportado. Usa un VRM o un avatar MMD (PMX) en ZIP, RAR o 7z.`,
                    5000,
                );
                return;
            }

            console.log(`Loading dropped avatar: ${file.name} (ext: ${ext})`);
            this.subtitles?.show(`Cargando "${file.name}"...`, 3000);

            // Load the avatar and rewire systems that hold a reference
            // to the previous one. The animation manifest is re-loaded
            // explicitly afterwards — without that, the fresh IdleSystem
            // starts with `_vrmaPlayer = null` and the LLM's
            // `animacion_virtual` calls all fall through to the
            // procedural head-only fallback, which is why drag-dropping
            // an avatar used to feel "alive but unresponsive".
            // Reserve the selection before upload; a slower earlier response
            // must not supersede a later panel selection or drop.
            const isCurrent = this._avatarSwap.begin();
            let url = '';
            let persisted = false;
            let modelLabel = file.name;
            if (ext !== 'gltf') {
                try {
                    let upload = file;
                    if (ext !== 'vrm' && ext !== 'glb') {
                        // ZIP, RAR and 7z, by content: Core converts RAR and 7z (avatar_archive.js).
                        const { prepareAvatarUpload } = await import('./avatar_archive.js?v=2');
                        const prepared = await prepareAvatarUpload(file, {
                            signal: isCurrent.signal,
                            onStatus: message => { if (message) this.subtitles?.show(message, 30000); },
                        });
                        if (!isCurrent()) return;
                        if (!prepared) {
                            isCurrent.finish?.();
                            this.subtitles?.show('Importación cancelada.', 2500);
                            return;
                        }
                        ({ file: upload, label: modelLabel } = prepared);
                    }
                    const form = new FormData();
                    form.append('file', upload, upload.name);
                    const response = await fetch('/api/avatar/upload', {
                        method: 'POST',
                        body: form,
                    });
                    const data = await response.json().catch(() => ({}));
                    if (!response.ok || data.status !== 'saved' || !data.avatar_url) {
                        throw new Error(data.detail || 'IRIS no pudo guardar el avatar.');
                    }
                    if (!isCurrent()) return;
                    url = data.avatar_url;
                    persisted = true;
                } catch (error) {
                    if (!isCurrent()) return;
                    isCurrent.finish?.();
                    console.warn('[avatar drop] persistent upload failed:', error);
                    this.subtitles?.show(errorText(error, 'No pude guardar ese avatar.'), 5500);
                    return;
                }
            } else {
                // A standalone .gltf can depend on external .bin/textures, so
                // it remains an explicit one-session preview.
                url = URL.createObjectURL(file);
                this.subtitles?.show('Vista previa GLTF: solo esta sesión.', 3500);
            }
            try {
                const changed = await this._replaceAvatar(url, {
                    isCurrent,
                    releaseUrl: persisted ? null : () => URL.revokeObjectURL(url),
                });
                if (!changed) return;
            } catch (err) {
                console.error('VRM load failed:', err);
                this.subtitles?.show(
                    errorText(err, `No se pudo cargar el avatar ${file.name}.`),
                    6000,
                );
                this.panel?.addMessage(
                    'system',
                    `No se pudo cargar ${file.name}.`,
                );
                return;
            }

            this.subtitles?.show(
                persisted ? `Avatar guardado: ${modelLabel}` : `Avatar listo para esta sesión: ${file.name}`,
                3500,
            );
            this.panel?.addMessage(
                'system',
                persisted ? `Avatar guardado: ${modelLabel}` : `Avatar temporal: ${file.name}`,
            );
        });
    }

    _reserveAvatarSelection(e) {
        if (e.detail && this._avatarSwap) e.detail.isCurrent = this._avatarSwap.begin();
    }

    _handleIdentityChange(e) {
        const { name, vrmUrl: newVrmUrl, isCurrent: reserved, reload } = e.detail;
        if (name) this._assistantName = name;
        if (name && this.subtitles) this.subtitles.show(`Hola, soy ${name}`, 2500);
        // A selection reserved before its requests (Quick Configuration) keeps
        // that place: a later drop or apply already won, and a late answer must
        // not start a new selection when it arrives (Codex qa10, C2).
        const reservation = typeof reserved === 'function' ? reserved : null;
        if (reservation && !reservation()) return;
        // A pending selection must also yield when the user reselects the visible model.
        const yieldsPending = reservation ? false : this._avatarSwap?.pending;
        // `vrmUrl` names the model to show; an empty one is IRIS'.
        const resource = typeof newVrmUrl === 'string' ? avatarUrl({}, IRIS_AVATAR_URL, newVrmUrl) : '';
        if (resource && (resource !== this.avatarManager?.vrmUrl || yieldsPending || reload)) {
            const options = reservation ? { isCurrent: reservation } : {};
            return this._replaceAvatar(resource, options).catch(error => {
                console.warn('Avatar swap failed:', error);
                this.subtitles?.show(errorText(error, 'No pude cambiar el avatar.'), 5000);
            });
        }
        // Already on screen: the reservation ends here (any pending one already yielded to it).
        reservation?.finish?.();
    }

    _replaceAvatar(url, options = {}) {
        return this._avatarSwap.replace(url, options);
    }

    // ────────────────────────────────────────────────────────
    //  Multi-surface protocol
    // ────────────────────────────────────────────────────────

    _bindSurfaceProtocol() {
        if (this._surfaceProtocolBound) return;
        this._surfaceProtocolBound = true;

        const sendState = (interaction = false) => {
            this.inboxVoice?.sync();
            this.ws?.send('surface_state', buildSurfaceStatePayload({
                visible: document.visibilityState !== 'hidden',
                focused: document.hasFocus?.() ?? true,
                interaction,
            }));
        };

        document.addEventListener('visibilitychange', () => {
            sendState(false);
            if (document.visibilityState === 'hidden') {
                this._resolveCameraLease(false);
                if (this.panel?.camActive || this.panel?.camStarting) {
                    this.panel?._stopCamera?.({ releaseLease: true });
                }
            } else {
                this._syncVisionAssistantCamera();
            }
        });
        window.addEventListener('focus', () => sendState(false));
        window.addEventListener('blur', () => sendState(false));
        window.addEventListener('pointerdown', () => {
            // Pointer activity is used only to elect the TTS owner. Throttle
            // it so dragging a window or slider doesn't flood the socket.
            const now = performance.now();
            if (now - this._lastSurfaceActivityAt < 750) return;
            this._lastSurfaceActivityAt = now;
            this.ws?.send('surface_activity', {});
        }, { capture: true, passive: true });
    }

    _requestCameraLease({ confirmed = false } = {}) {
        if (!this.ws?.connected || document.visibilityState === 'hidden') {
            return Promise.resolve(false);
        }
        if (this._cameraLeasePromise) return this._cameraLeasePromise;
        let leaseResolve;
        const leasePromise = new Promise((resolve) => {
            leaseResolve = resolve;
        });
        this._cameraLeasePromise = leasePromise;
        this._cameraLeaseResolve = leaseResolve;
        this._cameraLeaseTimer = setTimeout(() => this._resolveCameraLease(false), 5000);
        const sent = this.ws.send('camera_lease_request', {
            surface_id: this.surfaceId,
            purpose: 'mocap_and_emotion',
            confirmed: Boolean(confirmed),
        });
        if (!sent) this._resolveCameraLease(false);
        return leasePromise;
    }

    _resolveCameraLease(granted) {
        if (!this._cameraLeaseResolve) return;
        clearTimeout(this._cameraLeaseTimer);
        const resolve = this._cameraLeaseResolve;
        this._cameraLeaseResolve = null;
        this._cameraLeaseTimer = null;
        this._cameraLeasePromise = null;
        const usable = Boolean(granted)
            && this.ws?.connected
            && document.visibilityState !== 'hidden';
        if (granted && !usable) this.ws?.send('camera_lease_release', {});
        resolve(usable);
    }

    // ────────────────────────────────────────────────────────
    //  WebSocket message handler
    // ────────────────────────────────────────────────────────

    _replaceChatHistory(payload = {}) {
        const messages = Array.isArray(payload.messages) ? payload.messages : [];
        // The backend broadcasts the switch to every surface while the
        // initiating Continuity window also publishes its local completion
        // event. Treat both paths as the same delivery so the chat and
        // subtitle are not needlessly replaced twice.
        const sessionId = String(payload.session_id || payload.sessionId || '').trim();
        const lastMessage = messages.at(-1) || {};
        const lastContent = String(lastMessage.content || '');
        const fingerprint = [
            sessionId,
            messages.length,
            String(lastMessage.role || ''),
            lastContent.length,
            lastContent.slice(0, 48),
            lastContent.slice(-48),
        ].join('|');
        if (fingerprint === this._continuityHistoryFingerprint) return;
        this._continuityHistoryFingerprint = fingerprint;
        this.panel?.replaceMessages?.(messages);
        this._chatHydrated = true;
        const title = String(payload.title || 'conversación de IRIS').trim();
        this.subtitles?.show(`Continuando: ${title}`, 2600);
    }

    _handleMessage(type, payload) {
        this.animationDirector?.handleRuntimeEvent(type, payload);
        switch (type) {
            case 'animation_catalog_changed':
                void this.animationLibrary?.refresh();
                break;
            case 'hello':
                this._supportsVoiceConversation = payload.voice_conversation === true;
                this.manualVoice?.setConversationAvailable(this._supportsVoiceConversation);
                this._updateStatus('connected');
                this.panel?.resetTurns?.(payload.turns);
                void this._fetchConfig();
                setTimeout(() => this._resolveHistory?.(), 1500);  // an empty history is never sent
                this._setWakeUiState({
                    active: !!payload.hermes_wake_active,
                    state: payload.hermes_wake_active ? 'listening' : 'off',
                });
                this.ws.send('surface_ready', buildSurfaceReadyPayload({
                    role: 'face',
                    surfaceId: this.surfaceId,
                    visible: document.visibilityState !== 'hidden',
                    focused: document.hasFocus?.() ?? true,
                    capabilities: {
                        renders_avatar: true,
                        plays_tts: true,
                        reports_tts_playback: true,
                        captures_camera: true,
                        accepts_chat: true,
                        controls_local_player: true,
                        presents_vision: true,
                        tunes_vision: true,
                        takes_snapshots: true,
                        takes_screen_snapshots: true,
                        presents_inbox: true,
                        speaks_inbox: true,
                        hosts_iris_apps: true,
                        confirms_desktop_actions: true,
                        confirms_background_approvals: true,
                    },
                }));
                // Core leaves for after the first image what would slow it (core/included_games.py).
                void this._firstFrameShown?.then(() => this.ws.send('room_shown', {}));
                this._loadVisionAssistantState();
                this.panel?.modelSelector?.handleEvent('hello', payload);
                this.engineStatus?.retryOver();  // what this reconnection missed
                this.engineStatus?.update(payload.engine);
                void this.engineStatus?.checkAi();
                break;
            case 'engine_state':
                this.engineStatus?.update(payload);
                void this.engineStatus?.checkAi();
                break;

            case 'surface_registered':
            case 'surface_state_ack':
                if (payload?.surface_id) this.surfaceId = payload.surface_id;
                // Transport acknowledgements are intentionally quiet. Future
                // Companion settings can expose ownership diagnostics.
                break;

            case 'camera_lease_result':
                if (this._cameraLeaseResolve) {
                    if (!payload.granted && payload.reason === 'permission_denied') {
                        this.subtitles?.show('La cámara está bloqueada en la app Permisos.', 3200);
                    } else if (!payload.granted && payload.reason === 'permission_required') {
                        this.subtitles?.show('Confirma la cámara desde su botón o desde la app Permisos.', 3200);
                    }
                    // F03: a policy refusal is "no permission", not a busy camera.
                    if (this.panel) this.panel.cameraLeaseDenied = !payload.granted && String(payload.reason || '').startsWith('permission_');
                    this._resolveCameraLease(Boolean(payload.granted));
                }
                break;

            case 'vision_snapshot_request':
                void this._snapshots?.handle(payload || {});
                break;

            case 'screen_snapshot_request':
                void this._screenSnapshots?.handle(payload || {});
                break;
            case 'screen_snapshot_cancel':
                this._screenSnapshots?.cancel(payload?.request_id);
                break;
            case 'visual_request_notice':
                // Iris looked through the camera or the screen to answer: always said in the chat.
                if (payload?.text) this.panel?.addMessage('system', String(payload.text));
                break;
            case 'desktop_action_request':
                void this._desktopActions?.handle(payload || {});
                break;
            case 'desktop_action_cancel':
                this._desktopActions?.cancel(payload?.request_id);
                break;
            case 'background_approval_request':
                void this._backgroundApprovals?.handle(payload || {});
                break;
            case 'background_approval_cancel':
                this._backgroundApprovals?.cancel(payload?.request_id);
                break;
            case 'desktop_action_notice': {
                // Iris pressed a media key or acted on a window: always said in the chat.
                const notice = desktopActionNotice(payload);
                if (notice) this.panel?.addMessage('system', notice);
                break;
            }
            case 'background_tasks':
                this.panel?.showBackgroundTasks?.(payload || {});
                break;
            case 'background_task_notice':
                if (payload?.text) this.panel?.addMessage('system', String(payload.text));
                break;
            case 'text_size':
                // Chosen here or in another window: this one follows at once.
                this._textRevision = (this._textRevision || 0) + 1;
                this._setTextSize(payload.text_size);
                break;
            case 'render_preferences':
                this._renderRevision = (this._renderRevision || 0) + 1;
                if (payload.render_fps_limit !== undefined) {
                    this.config.render_fps_limit = payload.render_fps_limit;
                    this._frameLimiter?.setLimit(payload.render_fps_limit);
                }
                if (payload.render_quality !== undefined) {
                    this.config.render_quality = payload.render_quality;
                    this.graphicsQuality?.setQuality(payload.render_quality);
                }
                break;

            case 'vision_snapshot_cancel':
                this._snapshots?.cancel(payload?.request_id, 'core');
                break;

            case 'camera_lease_revoked':
                this._resolveCameraLease(false);
                if (this.panel?.camActive || this.panel?.camStarting) {
                    this.panel?._stopCamera?.({ releaseLease: false });
                    this.subtitles?.show(
                        payload.reason === 'capability-policy-changed'
                            ? 'La cámara se cerró por lo que indica la app Permisos.'
                            : 'La cámara pasó a otra ventana de IRIS.',
                        3000,
                    );
                }
                break;

            case 'camera_lease_state':
                this.visionAssistant = {
                    ...this.visionAssistant,
                    camera: { ...(payload || {}) },
                };
                if (
                    this.panel?.camActive
                    && payload.active
                    && payload.surface_id !== this.surfaceId
                ) {
                    this.panel?._stopCamera?.({ releaseLease: false });
                } else if (!payload.active) {
                    this._syncVisionAssistantCamera();
                }
                this._renderVisionPrivacyIndicator();
                break;

            case 'vision_assistant_state':
                this.activityCanvas?.handleNotificationsChanged?.();
                this.activityCanvas?.applyVisionAssistantState?.(payload || {}, { notify: false });
                // The save endpoint broadcasts before returning its ephemeral
                // camera confirmation to the initiating surface. Ignore that
                // echo while its request is pending; the HTTP response will
                // apply the same state with the explicit confirmation.
                if (!this.activityCanvas?._visionSaving) {
                    this._applyVisionAssistantState(payload || {});
                }
                break;

            case 'vision_signal_ack':
                this.activityCanvas?._notificationApp?.observeVision?.(payload);
                if (payload?.accepted) {
                    this.activityCanvas?.applyVisionAssistantState?.({
                        ...this.visionAssistant,
                        state: 'observing',
                    });
                }
                break;

            case 'vision_assistant_notifications':
                if (payload?.experience) this.visionAssistant.experience = payload.experience;
                this.activityCanvas?.handleNotificationsChanged?.(payload);
                break;

            case 'vision_assistant_calibration':
                applyVisionCalibration(payload, { mocap: this.mocap,
                    surfaceId: this.surfaceId, vision: this.visionAssistant });
                break;

            case 'vision_assistant_event':
                this.activityCanvas?.pushVisionEvent?.(payload || {});
                break;

            case 'inbox_voice':
                this.inboxVoice?.present(payload);
                break;
            case 'inbox_voice_stop':
                this.inboxVoice?.stop();
                break;
            case 'inbox_voice_ack':
                break;
            case 'inbox_presentation':
                this.inboxNotice.present(payload, {
                    surfaceId: this.surfaceId, documentLike: document,
                    status: this.manualVoice?.state.busy ? 'listening' : this._visionStatus,
                    chatBusy: !!this.calendarNotice.current,
                });
                break;

            case 'calendar_reminder':
                void this.calendarNotice.present(payload, {
                    surfaceId: this.surfaceId, documentLike: document,
                    busy: () => !!this.inboxNotice.current || !!this.calendarNotice.current || this.manualVoice?.state.busy
                        || ['thinking', 'speaking', 'listening', 'tool'].includes(this._visionStatus),
                });
                break;

            case 'calendar_reminder_ack':
                break;

            case 'app_notice':
                // A silent card: Iris speaking does not hold it back, another card on screen does.
                void this.appNotice.present(payload, {
                    surfaceId: this.surfaceId, documentLike: document,
                    busy: () => !!this.inboxNotice.current || !!this.calendarNotice.current,
                });
                break;

            case 'app_notice_ack':
                break;

            case 'app_message_ack':
                // Its line goes to the chat here; Core then sends it to every window under this id.
                if (payload.accepted === true) this.panel?.firstSight?.(payload.request_id);
                this.askIris?.acknowledge(payload);
                break;

            case 'desktop_apps_changed':
                // Core installed or updated the games that come with IRIS (core/included_games.py).
                void this.activityCanvas?.refreshInstalledApps?.();
                break;

            case 'inbox_changed':
                this.activityCanvas?.handleInboxChanged?.(payload || {});
                break;

            case 'inbox_presentation_ack':
                break;

            case 'vision_assistant_presentation':
                void this.visionPresentation.present(payload, {
                    surfaceId: this.surfaceId, vision: this.visionAssistant,
                    status: this._visionStatus, documentLike: document,
                    reducedMotion: window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches,
                    idle: this.idle, director: this.animationDirector,
                });
                break;

            case 'vision_assistant_events_cleared':
                if (this.activityCanvas) {
                    this.activityCanvas._visionEvents = [];
                    this.activityCanvas._renderVisionAssistant?.();
                }
                break;

            case 'chat_history':
                this._resolveHistory?.();  // its waiters run once these lines are shown
                if (!this._chatHydrated) this.panel?.showLastReply?.(payload.messages);
                // Backend replays the last ~30 turns when a new client
                // connects so a page reload doesn't wipe the chat. We
                // only render this once per page load — subsequent
                // reconnects (auto-retry on backend restart) shouldn't
                // duplicate. The panel's own messages array already
                // resets on construction, so a fresh page load is the
                // only legitimate moment to populate from history. What a
                // reconnection does add is a question that still has no
                // answer and arrived while this window was not listening.
                for (const msg of (payload.messages || [])) {
                    if (msg.message_id) { this.panel?.showQuestion({ ...msg, text: msg.content }); continue; }
                    if (this._chatHydrated) continue;
                    // `role` arrives as 'user' / 'IRIS' from the
                    // backend; SidePanel.addMessage expects the same
                    // sender values, so it's a 1:1 forward. Each line keeps
                    // the time it was said, not the time the page loaded.
                    this.panel?.addMessage(msg.role, msg.content, msg.emotion, { time: msg.timestamp, announce: false });
                }
                this._chatHydrated = true;
                break;

            case 'chat_history_replace':
                // Continuity Center intentionally replaces the local visual
                // timeline after Core has switched the authenticated Hermes
                // transcript and the IRIS memory scope as one operation.
                this._replaceChatHistory(payload);
                this.panel?.modelSelector?.handleEvent(type, payload);
                break;

            case 'model_turn':
            case 'model_selection_changed':
                // F01: what Hermes confirmed for a turn, or a selection made
                // in another window; the selector re-reads Core's state.
                this.panel?.modelSelector?.handleEvent(type, payload);
                break;

            case 'user_message':
                this.panel?.showQuestion?.(payload);
                break;

            case 'speech_start':
                this.engineStatus?.retryOver(payload.turn);
                this.roomRoutines?.responseStarted();
                this.panel?.turnReplied?.(payload.turn);
                // A reply that ends asking something: she waits for the answer (rest clips).
                this._askedAt = /[?¿]\s*["'»”]?\s*$/.test(String(payload.text || '').trim()) ? performance.now() / 1000 : null;
                window.dispatchEvent(new CustomEvent('IRIS:speech-start', { detail: payload }));
                this.activityCanvas?.handleSpeechStart(payload);
                this.subtitles.show(payload.text, null, { announce: false });
                this.announcer?.reply(payload, this.surfaceId);
                this.speechPresentation.start(payload);
                this.panel?.addMessage('IRIS', payload.text, payload.emotion);
                this.panel?.setBrainData(payload);

                // Contextual scene action
                if (payload.accion_escena && this.sceneActions) {
                    this.sceneActions.execute(payload.accion_escena);
                }
                break;

            case 'speech_end':
                window.dispatchEvent(new CustomEvent('IRIS:speech-end', { detail: payload }));
                this.activityCanvas?.handleSpeechEnd();
                // Speech started → tool indicators are stale; clear them
                // so the chip doesn't stick around forever.
                this.panel?.hideToolProgress?.();
                this.subtitles.hide();
                this.speechPresentation.end();
                this.sceneActions?.reset();
                break;

            case 'voice_unavailable':
                if (this.manualVoice && payload.offer === 'windows_voice' && this.manualVoice.noticeActions.online_voice_failed.open) {
                    this.manualVoice.showNotice(`${payload.message} O usa la voz de Windows: habla en este equipo, sin internet.`, 'online_voice_failed');
                } else if (this.manualVoice) this.manualVoice.showNotice(payload.message, payload.code || 'voice_unavailable');
                else this.subtitles?.show(payload.message, 7000);
                break;

            case 'turn_started':
                this._askedAt = null;
                this.roomRoutines?.turnStarted(payload.turn);
                this.panel?.turnStarted?.(payload.turn);
                break;

            case 'ai_retry':
                this.engineStatus?.retry(payload);
                break;

            case 'turn_ended':
                this.engineStatus?.retryOver(payload.turn);
                this.roomRoutines?.turnEnded(payload.turn);
                this.announcer?.settled();
                this.panel?.turnEnded?.(payload);
                break;

            case 'emotion':
                this._setEmotion(payload.emotion);
                break;

            case 'animation': {
                const name = payload.name || 'idle';
                this._playLLMAnimation(name).catch(err => {
                    console.warn('[animation] playLLMAnimation threw:', err);
                });
                break;
            }

            case 'scene_action':
                if (this.sceneActions) {
                    // Format from websocket_server: { animacion_virtual, escena }
                    this.sceneActions.execute(
                        payload.animacion_virtual || payload.action
                    );
                }
                break;

            case 'lip_sync':
                // Server-only audio path (legacy): the server already
                // started playing through its own speakers; we just
                // animate the mouth using `performance.now()` as the
                // clock. Suffers from a small drift (~100-400ms) due
                // to the gap between this event arriving and the
                // server's PortAudio actually emitting samples — see
                // the `tts_audio` case below for the new path that
                // anchors visemes to the BROWSER's audio onset.
                this.lipSync.processVisemes(payload.visemes);
                break;

            case 'tts_audio':
                // Server forwarded the synthesized audio bytes for us
                // to play in the browser, so phone / LAN users hear
                // IRIS instead of just seeing her mouth move. The
                // payload shape is:
                //   { audio: base64-encoded bytes,
                //     mime:  'audio/mpeg' | 'audio/wav' | …,
                //     visemes: [{time, duration, text}, …] }
                // We anchor viseme timing to ``audio.onplaying`` — the
                // browser-level moment when sample emission actually
                // starts — which fixes the legacy ~100-400ms drift.
                this.inboxVoice?.stop();
                this.ttsAudioPlayer?.handle(payload);
                break;

            case 'subtitle':
                if (payload.final) this.subtitles.show(payload.text, null, { announce: false });
                else this.subtitles.update(payload.text);
                break;

            case 'status':
                this.activityCanvas?.handleStatus(payload.status);
                this._updateStatus(payload.status);
                this._toggleListening(payload.status === 'listening');
                break;

            case 'hermes_wake_state': {
                this.manualVoice?.showWakeState?.(payload);
                this._setWakeUiState(payload);
                if (payload.state === 'detected') {
                    // Not said: the microphone is open and would hear the screen reader.
                    this.subtitles?.show('Activación detectada · te escucho', 1800, { announce: false });
                } else if (payload.error) {
                    this.subtitles?.show(payload.error, 3000);
                }
                break;
            }

            case 'voice_conversation_state':
                this.manualVoice?.applyConversation(payload);
                break;
            case 'hermes_voice_state':
                this.manualVoice?.apply(payload);
                break;

            case 'voice_partial':
                this.manualVoice?.showPartial?.(payload);
                break;

            case 'voice_transcript':
                if (payload.error) {
                    this.subtitles?.show(payload.error, 2200);
                } else if (payload.accepted && payload.text?.trim()) {
                    // Recognition was already submitted by Core. Show the user
                    // message here, without sending it back a second time.
                    this.panel?.showQuestion?.({ message_id: payload.message_id, text: payload.text.trim() }, { announce: true });
                    this.manualVoice?.showTranscript?.(payload);
                }
                break;

            case 'wizard_launched':
                this.subtitles.show("Abriendo el Asistente de Configuración...");
                setTimeout(() => this.subtitles.hide(), 4000);
                break;

            case 'wizard_launch_failed':
                if (payload.section === 'voice') this.manualVoice?.showNotice(payload.message, 'voice_unavailable');
                else this.subtitles?.show(payload.message, 5000);
                break;

            case 'hermes_command_result':
                this.panel?.addMessage?.('command', payload.text || 'El comando no devolvió información.');
                break;

            case 'iris_app_intent_closed':
                this.activityCanvas?.cancelAppIntent?.(payload.request_id);
                break;

            case 'iris_app_intent': {
                // F09.4: an operation of an IRIS OS app, or the confirmation of one Core runs.
                const fail = (error) => ({
                    schema: 'iris.app-result/v1',
                    request_id: String(payload?.request_id || ''),
                    status: 'error',
                    message: errorText(error, 'La app no pudo ejecutar la acción.'),
                    data: {},
                });
                Promise.resolve(this.activityCanvas?.handleAppIntent?.(payload) ?? fail(new Error('IRIS OS no está listo.')))
                    .catch(fail)
                    .then((result) => {
                        if (this.ws?.send('iris_app_result', result) !== true) {
                            console.warn('[IRIS OS] No se pudo entregar el resultado de la app a Core.');
                        }
                    });
                break;
            }

            case 'iris_player_intent':
                this.activityCanvas?.handlePlayerIntent?.(payload).then((result) => {
                    if (this.ws?.send('iris_player_result', result) !== true) {
                        console.warn('[IRIS Player] No se pudo entregar la confirmación a Core.');
                    }
                }).catch((error) => {
                    const sent = this.ws?.send('iris_player_result', {
                        schema: 'iris.app-result/v1',
                        request_id: String(payload?.request_id || ''),
                        status: 'error',
                        message: errorText(error, 'IRIS Player no pudo ejecutar la acción.'),
                        data: {},
                    });
                    if (sent !== true) {
                        console.warn('[IRIS Player] No se pudo entregar el error de ejecución a Core.');
                    }
                });
                break;

            case 'pong':
                break;

            case 'tool_progress':
                // Quick Win #1 — Hermes is running a tool (web search,
                // file read, code exec…). Show a transient indicator
                // so the user knows the avatar is doing real work
                // instead of "frozen". The panel renders a small chip
                // above the chat input that auto-clears on next
                // speech_start / speech_end.
                this.engineStatus?.retryOver(payload.turn);
                this.panel?.showToolProgress?.(payload);
                this.activityCanvas?.handleToolProgress(payload);
                this.roomRoutines?.toolRunning(payload.turn);
                break;

            default:
                console.log('[WS] Unknown:', type, payload);
        }
    }

    /**
     * Play a VRMA clip requested by the LLM (`animacion_virtual`).
     *
     * Robustness layer over ``idle.playClipExternal``:
     *   1. First try the literal clip name from the LLM.
     *   2. If that fails AND the IdleSystem has no player yet (lazy
     *      init didn't fire because bones weren't ready at the right
     *      frame), force a manifest reload and retry once.
     *   3. If THAT also fails (clip truly missing on disk, or no VRM
     *      humanoid at all), fall back to the procedural head burst.
     *
     * Logs intentionally verbose ONLY in the failure paths — happy
     * path is silent. The user surface (the avatar) is the real
     * indicator that things work.
     */
    async _playLLMAnimation(name) {
        return this.animationDirector?.play(name);
    }

    /** What the rest clips read: seconds of quiet, how long a question of hers waits, the hour. */
    _withRestContext(idle) {
        idle.restContext = () => {
            const now = performance.now() / 1000;
            const routines = this.roomRoutines;
            return {
                quiet: routines ? now - routines.quietSince : 0,
                asked: this._askedAt != null ? now - this._askedAt : null,
                hour: new Date().getHours(),
            };
        };
        return idle;
    }

    /** Match the avatar's facial expression to a VRMA clip so the
     *  body gesture and face mood read as one beat. The VRMA file
     *  itself only drives skeleton, not facial blendshapes. */
    _syncFaceMoodToClip(clip) {
        const profile = this.idle?._vrmaManifest?.facial_profiles?.[clip];
        if (profile) {
            // The shared pose layer adds a temporary accent and restores the
            // live response mood on exit. Do not replace that underlying mood.
            return;
        }
        // Route through `_setEmotion` (not `avatar.setEmotion` directly)
        // so the MicroLife state machine + particles + HUD all see the
        // change. Previously these three branches bypassed `_setEmotion`
        // and MicroLife stayed in 'idle' even while a 'think' clip
        // played — the eyes wandered as if there were no thinking
        // happening at all, contradicting the clip on screen.
        let emo = null;
        if (clip === 'wave' || clip === 'dance') emo = 'feliz';
        else if (clip === 'think')               emo = 'pensativa';
        else if (clip === 'shy')                 emo = 'avergonzada';
        if (emo) this._setEmotion(emo);
    }

    _setEmotion(emotion) {
        this.speechPresentation.setEmotion(emotion);
    }

    // The displayed mood is independent from the mouth's expression during TTS.
    _showEmotion(emotion) {
        this.currentEmotion = emotion;
        this.particles?.setMood(emotion);
        this.emotionFx?.setMood(emotion);

        const box = document.getElementById('emotion-display');
        const word = document.getElementById('emotion-label');
        if (box) box.dataset.mood = EMOTIONS[emotion]?.base || 'neutral';   // the face on it (room_hud.css)
        if (word) word.textContent = emotion;

        // Drive the energy bar (was hard-pinned to 50% in CSS).
        this._updateEmotionEnergy(emotion);

        // Trigger bounce microanimation
        this._triggerEmotionBounce();
    }


    _setTextSize(size) {
        this.config.text_size = applyTextSize(size);
    }

    _updateStatus(status) {
        this._visionStatus = status;
        const dot = document.querySelector('.status-dot');
        const txt = document.querySelector('.status-text');
        if (dot) {
            dot.className = 'status-dot';
            const cls = { connected:'connected', idle:'connected', ready:'connected',
                          listening:'listening', thinking:'thinking', speaking:'connected' };
            if (cls[status]) dot.classList.add(cls[status]);
        }
        if (txt) txt.textContent = ROOM_STATUS_LABELS[status] || 'Sin estado';
    }

    _toggleListening(on) {
        document.getElementById('listening-indicator')?.classList.toggle('hidden', !on);
        this.microLife?.setListening?.(on);
    }

    // ────────────────────────────────────────────────────────
    //  Render loop
    // ────────────────────────────────────────────────────────

    /** She is listening, thinking or talking, the user is writing, or a dialog already waits. */
    _isInConversation() {
        const field = document.activeElement;
        return Boolean(document.querySelector('.iris-dialog-backdrop')
            || (field?.matches('input, textarea') && field.value))
            || (this.animationDirector?.activity.state ?? 'idle') !== 'idle';
    }

    _onResize() {
        const w = window.innerWidth, h = window.innerHeight;
        this.camera.aspect = w / h;
        this.camera.updateProjectionMatrix();
        this.graphicsQuality.resize();
        if (this.inspectorMode && this._framedRoomPreset) {
            this.transitionToInspectPreset(this._framedRoomPreset, { immediate: true });
        }
    }

    _animate() {
        this.inboxVoice?.sync();
        this._animationFrame = requestAnimationFrame(() => this._animate());
        if (this._frameLimiter && !this._frameLimiter.ready(performance.now(), document.visibilityState !== 'hidden')) return;
        // A suspended tab can return seconds later. Advance every animation
        // on the same bounded clock, including procedural motion and springs.
        const dt = Math.min(this.clock.getDelta(), 0.05);
        const t = this._animationElapsed = (this._animationElapsed || 0) + dt;

        if (this.inspectorMode && this.orbitControls) {
            // Inspector: preset transitions first, then user orbit controls.
            const transitioning = this._updateInspectCameraTransition();
            if (!transitioning) this.orbitControls.update();
        } else {
            // Normal: subtle automatic drift, or the view of the spot she goes to. On a narrow
            // screen that view may open the lens; «Mimos» closes it again for her face.
            this.conversationCamera?.update(dt, t, this.sceneActions?.framedSpot?.()?.view, this._cameraFocus(),
                this.touchReactions?.closeUp?.blend ?? 0);
            // «Mimos»: from that view to her face, and back.
            this.touchReactions?.updateCamera(dt, { reducedMotion: window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches });
        }
        this.touchReactions?.update();

        // Local emotion classification feeds context without copying the face.
        const mocapResult = this.mocap?.latest?.();
        if (mocapResult?.blendshapes) {
            if (!this._emotionClassifier) {
                this._emotionClassifier = new EmotionClassifier();
            }
            const e = this._emotionClassifier.classify(mocapResult.blendshapes);
            if (e) {
                this._latestEmotion = e;
                // Drive the engagement weight for IK lookAt — when the
                // user is paying attention (high arousal, forward
                // valence), IRIS locks gaze more tightly.
                this._engagement = THREE.MathUtils.clamp(
                    0.45 + 0.4 * e.arousal + 0.15 * Math.max(0, e.valence),
                    0.3, 0.95,
                );
                // Throttle the WebSocket emit to ~1 Hz — the LLM
                // doesn't need 30 updates/sec, and the bandwidth is
                // wasted on a value that smooths slowly anyway.
                const contextAllowed =
                    this.visionAssistant.permissions?.context?.verdict === 'allow';
                if (contextAllowed) {
                    this._emotionEmitAccum = (this._emotionEmitAccum ?? 0) + dt;
                    if (this._emotionEmitAccum >= 1.0) {
                        this._emotionEmitAccum = 0;
                        this.ws?.send?.('user_emotion', {
                            label: e.label,
                            valence: e.valence,
                            arousal: e.arousal,
                            confidence: e.confidence,
                            intensity: e.intensity,
                        });
                    }
                } else {
                    this._emotionEmitAccum = 0;
                }
                // Feed continuous params to idle (step 8 wires the
                // receiver). Safe no-op if idle ignores it.
                this.idle?.feedUserEmotion?.(e);
            }
        } else if (this._emotionClassifier) {
            // Camera off — release the classifier state so reactivating
            // doesn't carry over a stale label across sessions.
            this._emotionClassifier.reset();
            this._latestEmotion = null;
        }

        // Vision Assistant publishes only a tiny, derived presence signal.
        // MediaPipe remains the sole frame consumer; no canvas capture, image
        // bytes or audio enter this WebSocket path.
        const visionPaused = Number(this.visionAssistant.paused_until || 0) > Date.now() / 1000;
        this.mocap?.configureVision?.(this.visionAssistant);
        if (this.visionAssistant.enabled && !visionPaused) {
            this._visionEmitAccum += dt;
            if (this._visionEmitAccum >= 1.5) {
                this._visionEmitAccum = 0;
                this.ws?.send?.('vision_activity', buildVisionActivity({
                    documentLike: document,
                    status: this.manualVoice?.state.busy ? 'listening' : this._visionStatus,
                }));
                const signal = this.panel?.camActive && buildVisionSignal(this.mocap?.latestPresence?.(), {
                    nowMs: performance.now(),
                });
                if (signal) this.ws?.send?.('vision_signal', signal);
                if (this.panel?.camActive && this.mocap?.running) {
                    this.ws?.send?.('vision_sensor_diagnostics', this.mocap.diagnostics());
                }
            }
        } else {
            this._visionEmitAccum = 0;
        }

        this.microLife?.beginFrame();
        this.microLife?.update(dt, t);

        // Update all systems
        this.avatarManager.update(dt, t, { deferVRM: true });
        this.particles.update(dt, t);
        this.lipSync.update(dt);
        this.animationDirector?.updateActivity();
        this.idle?.update(dt, t);
        this._furnishSeat?.();
        this.room?.update(dt, t);
        this.sceneActions?.update(dt, t);
        this.roomRoutines?.update();
        this.activityCanvas?.update(dt, t);

        // Authored gestures retain exclusive body ownership during speech.
        const explicitAnimationPlaying = Boolean(
            this.idle?.isExplicitAnimationActive?.()
            || this.idle?._vrmaExternalClip
            || this.idle?.currentPose,
        );
        if (explicitAnimationPlaying) {
            this.speechAnimator?.yieldToExternalClip?.();
        } else {
            this.speechAnimator?.update(dt, t);
        }

        // MicroLife post-pass goes LAST so its head/spine/hips writes
        // survive every other system that touches those bones (clip
        // animation in avatarManager, idle pose blender, speech-bob
        // overlay, etc). Earlier we ran applyPost right after
        // avatarManager.update, but SpeechAnimator/IdleSystem use
        // `bone.quaternion.copy(base).multiply(dq)` SET semantics that
        // overwrote everything MicroLife had written during speech and
        // idle poses — gaze-follow, head noise, and body sway were
        // silently disabled the whole time. Running last makes
        // MicroLife the canonical "final pass" for micro-presence.
        // Inspector mode still runs applyPost (head noise + body sway
        // keep the avatar from looking frozen while orbiting); only
        // head-follow self-disables inside _accumHeadFollow.
        this.microLife?.applyPost(dt);

        // Apply the complete pose once, then simulate spring bones and render.
        this.avatarManager.finalizeFrame(dt);
        this.emotionFx?.update(dt);   // after her final pose: it stands where she does
        if (!this.lostGraphics?.lost) {
            this.composer.render();
            // Behind a game or another program, slow frames say nothing about the room.
            if (this._slowRendering && document.hasFocus()) this._slowRendering.frame(performance.now());
        }
        if (this._awaitingFirstFrame) {
            this._awaitingFirstFrame = false;
            this.loadingScreen.classList.add('hidden');
            if (publishDesktopFaceState('ready')) this.loadingScreen.style.display = 'none';
            this._resolveFirstFrame?.();
        }
    }

    // Trigger emotion bounce on the UI emoji
    _triggerEmotionBounce() {
        const emoji = document.getElementById('emotion-emoji');
        if (!emoji) return;
        emoji.classList.remove('bounce');
        void emoji.offsetWidth; // reflow
        emoji.classList.add('bounce');
        emoji.addEventListener('animationend', () => emoji.classList.remove('bounce'), { once: true });
    }

    /**
     * Toggle the cinematic speaking visuals (ring, halo, emotion-display
     * energy-ring). Single source of truth so the speech_start / speech_end
     * switch cases stay readable.
     *
     * The .active-ring-2 class is added 400ms after .active so the second
     * ring trails the first — purely a CSS animation-delay would work, but
     * if the ring is re-triggered before the previous cycle ends, the delay
     * doesn't reset. Toggling the class manually does.
     */
    _setSpeakingVisuals(speaking) {
        this.emotionFx?.setSpeaking(speaking);   // the platform's rings breathe while she speaks
        const ring  = document.getElementById('speaking-ring');
        const emo   = document.getElementById('emotion-display');
        const emoji = document.getElementById('emotion-emoji');
        if (speaking) {
            ring?.classList.add('active');
            // Schedule the second ring trailer. Tracked on the element
            // itself so a re-trigger before speech_end cancels the prior.
            clearTimeout(this._ring2Timer);
            this._ring2Timer = setTimeout(() => ring?.classList.add('active-ring-2'), 400);
            emo?.classList.add('speaking', 'active');
            emoji?.classList.add('speaking');
        } else {
            clearTimeout(this._ring2Timer);
            ring?.classList.remove('active', 'active-ring-2');
            emo?.classList.remove('speaking', 'active');
            emoji?.classList.remove('speaking');
        }
    }

    /**
     * Drive the emotion-energy bar (width: in styles.css it defaults to
     * 50% and never changes). Map the named emotion to a rough intensity
     * so the bar reflects mood — neutral resting, surprised/angry near
     * the top. Without this the bar is dead UI.
     */
    _updateEmotionEnergy(emotion) {
        const bar = document.getElementById('emotion-energy-bar');
        if (!bar) return;
        const pct = EMOTIONS[emotion]?.energy ?? 50;
        bar.style.width = `${pct}%`;
    }

}

export async function startIrisFace() {
    const app = new IrisApp();
    try {
        await app.init();
    } catch (error) {
        cancelAnimationFrame(app._animationFrame);
        throw error;
    }
}

