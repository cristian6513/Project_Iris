/**
 * The demo's 3D stage: IRIS in her room, built from the same modules as the app (face/js), with
 * nothing that talks to IRIS' core: no WebSocket, no /api, no AI, no voice service, no camera or
 * microphone. What it keeps: the room and its four themes, the avatar with her rest and pose
 * clips, emotions, «Mimos» (petting her head, poking and stretching her cheeks, with their
 * sounds), «Explorar» (orbit camera and views) and lip sync for pre-recorded lines.
 *
 * Order of each frame, as in face/js/app.js (_animate): camera, touch, presence (MicroLife),
 * avatar, particles, lip sync, idle clips, room, speech motion, MicroLife's last pass, then the
 * pose goes to the skeleton (spring bones) and the frame is drawn.
 */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

import { AvatarManager } from '../../../face/js/avatar.js';
import { AvatarSwapCoordinator, commitAvatarReplacement } from '../../../face/js/avatar_lifecycle.js';
import { guardBloom } from '../../../face/js/bloom_guard.js';
import { GraphicsQuality } from '../../../face/js/graphics_quality.js';
import { IdleSystem } from '../../../face/js/idle_system.js';
import { LipSyncEngine } from '../../../face/js/lipsync.js';
import { MicroLife } from '../../../face/js/micro_life.js';
import { ParticleSystem } from '../../../face/js/particles.js';
import { RoomEnvironment } from '../../../face/js/room.js';
import { ConversationCamera, ROOM_DETAIL_PRESETS, frameRoomPreset } from '../../../face/js/room_framing.js';
import { SpeechAnimator } from '../../../face/js/speech_animator.js';
import { SpeechPresentation } from '../../../face/js/speech_presentation.js';
import { TouchReactions } from '../../../face/js/touch_reactions.js';
import { TouchSounds } from '../../../face/js/touch_sounds.js';

import { closeUpWiden } from './device.js';

// The app's numbers (face/js/app.js): avatars stand 2.5 units tall around y 0; this lifts her
// onto the circular rug.
const AVATAR_STAGE_VISUAL_LIFT = 0.07;
const HOME = Object.freeze({ position: [0.34, 1.38, 4.95], target: [0.08, 0.66, 0], fov: 45 });

// Explorar's views: the app's INSPECT_CAMERA_PRESETS (face/js/app.js) for the ones the demo shows.
export const VIEWS = Object.freeze({
    frontView: { position: [0.2, 1.55, 6.85], target: [0.0, 0.55, -0.55], fov: 45, duration: 720 },
    leftView: { position: [-4.5, 1.7, 0.35], target: [0.4, 0.5, -0.6], fov: 52, duration: 760 },
    rightView: { position: [4.5, 1.7, 0.4], target: [-0.4, 0.5, -0.6], fov: 52, duration: 760 },
    topView: { position: [0.15, 8.9, -0.2], target: [0.0, -0.15, -0.45], fov: 50, duration: 820 },
    isometricView: ROOM_DETAIL_PRESETS.isometricView,
    avatarCloseUp: { position: [0.35, 1.35, 3.15], target: [0.02, 0.82, 0.0], fov: 36, duration: 620 },
});

const reducedMotion = () => Boolean(globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);

/**
 * face/js/graphics_quality.js with a sharper picture on phones: they keep the rest of «Ahorro»
 * (no multisampling, no bloom, the light room) but draw at up to `maxPixelRatio` screen pixels
 * per CSS pixel instead of 0.75. 0 leaves the preset as it is.
 */
class DemoGraphicsQuality extends GraphicsQuality {
    constructor(options, { maxPixelRatio = 0 } = {}) {
        super(options);
        this.maxPixelRatio = maxPixelRatio;
    }

    resize() {
        const applied = super.resize();
        if (!applied || !(this.maxPixelRatio > 0)) return applied;
        const ratio = Math.max(1, Math.min(this.getDeviceRatio(), this.maxPixelRatio));
        if (ratio === applied.pixelRatio) return applied;
        const renderer = this.getRenderer(), composer = this.getComposer();
        renderer.setPixelRatio(ratio);
        renderer.setSize(applied.width, applied.height, this.updateStyle);
        composer.setPixelRatio(ratio);
        composer.setSize(applied.width, applied.height);
        this.applied = { ...applied, pixelRatio: ratio };
        return this.applied;
    }
}


export class DemoStage {
    constructor({ canvas, quality = 'balanced', maxPixelRatio = 0, onMood = () => {} }) {
        this.canvas = canvas;
        this.onMood = onMood;
        this.inspectorMode = false;
        this.clock = new THREE.Clock();
        this._elapsed = 0;
        this._frame = 0;
        this._firstFrame = null;
        this.firstFrameShown = new Promise((resolve) => { this._firstFrame = resolve; });
        this.currentEmotion = 'neutral';
        this._touchEmotion = null;

        this.scene = new THREE.Scene();
        this.scene.fog = new THREE.FogExp2(0x08111d, 0.011);
        this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'high-performance' });
        this.renderer.setPixelRatio(1);
        this.renderer.setSize(innerWidth, innerHeight, false);
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 0.78;
        this.renderer.setClearColor(0x07070d, 1);
        this.renderer.outputColorSpace = THREE.SRGBColorSpace;
        this.renderer.shadowMap.enabled = false;
        this.renderer.localClippingEnabled = true;

        this.camera = new THREE.PerspectiveCamera(HOME.fov, innerWidth / innerHeight, 0.1, 1000);
        this.camera.position.set(...HOME.position);
        this.camera.lookAt(...HOME.target);
        this.conversationCamera = new ConversationCamera(this.camera);
        this._setupLights();

        // The scene renders into a stencil-capable target (the window shows the city only
        // through its opening); OutputPass applies the exposure and sRGB.
        const target = new THREE.WebGLRenderTarget(innerWidth, innerHeight,
            { samples: 2, type: THREE.HalfFloatType, stencilBuffer: true, resolveStencilBuffer: false });
        this.composer = new EffectComposer(this.renderer, target);
        this.composer.addPass(new RenderPass(this.scene, this.camera));
        this.bloom = guardBloom(new UnrealBloomPass(new THREE.Vector2(innerWidth, innerHeight), 0.3, 0.28, 0.9));
        this.composer.addPass(this.bloom);
        this.composer.addPass(new OutputPass());
        this.graphicsQuality = new DemoGraphicsQuality({
            getRenderer: () => this.renderer, getComposer: () => this.composer,
            getBloom: () => this.bloom, getRoom: () => this.room,
        }, { maxPixelRatio });
        this.graphicsQuality.setQuality(quality);

        // Modules that look for the app on window (KTX2 decoder, MicroLife) find this stage.
        window.iris = this;
        addEventListener('resize', () => this.resize());
    }

    _setupLights() {
        // face/js/app.js _setupLights: a tonal tint over MToon's own fill.
        this.scene.add(new THREE.AmbientLight(0xcfe6ff, 0.2));
        this.scene.add(new THREE.HemisphereLight(0xcfefff, 0x2a1430, 0.24));
        const key = new THREE.DirectionalLight(0xf2f8ff, 0.28);
        key.position.set(1.8, 3.2, 5);
        this.scene.add(key);
        const fill = new THREE.DirectionalLight(0x9fe4ff, 0.14);
        fill.position.set(-3.2, 1.15, 2.2);
        this.scene.add(fill);
        const rim = new THREE.PointLight(0xf36bce, 0.46, 12);
        rim.position.set(-0.5, 1.85, -3.2);
        this.scene.add(rim);
        for (const x of [-0.2, 0.2]) {
            const catchLight = new THREE.PointLight(0xffffff, 0.14, 3);
            catchLight.position.set(x, 0.5, 1.5);
            this.scene.add(catchLight);
        }
    }

    /** The room's furniture and pictures (its first theme only; others load when chosen). */
    async loadRoom(theme) {
        try { localStorage.setItem('IRIS.roomTheme', theme); } catch { /* private mode */ }
        this.room = new RoomEnvironment(this.scene);
        await this.room.init();
        this.room.setTheme(theme);
        this.graphicsQuality.resize();
    }

    /** IRIS (or any VRM) from `url`, then everything that moves her. */
    async loadAvatar(url, { pose }) {
        this.avatarManager = new AvatarManager(this.scene, url, url);
        await this.avatarManager.init({ fallback: false });
        this.applyAvatarStageLift();

        this.touchSounds = new TouchSounds({ volume: () => 0.3, reduced: reducedMotion });
        this.touchReactions = new TouchReactions({
            canvas: this.renderer.domElement,
            camera: this.camera,
            getAvatar: () => this.avatarManager?.avatar,
            sounds: this.touchSounds,
            onMood: (emotion) => this._touchMood(emotion),
        });
        this.particles = new ParticleSystem(this.scene, { getAnchor: (target) => this._head(target) });
        this.particles.init();
        this.idle = new IdleSystem(this.avatarManager, { animationBaseUrl: '' });
        this.lipSync = new LipSyncEngine(this.avatarManager);
        this.speechAnimator = new SpeechAnimator(this.avatarManager);
        this.speechAnimator.lipSync = this.lipSync;
        this.microLife = new MicroLife({ avatarManager: this.avatarManager, camera: this.camera });
        this.microLife.wireSpeechEvents();
        this.avatarManager.avatar.microLifeOwnsBlink = true;
        this.avatarManager.avatar.microLifeOwnsBreathing = true;
        this.presentation = new SpeechPresentation({
            getIdle: () => this.idle,
            getLipSync: () => this.lipSync,
            getSpeechAnimator: () => this.speechAnimator,
            applyExpression: (emotion) => {
                this.avatarManager?.setEmotion(emotion);
                this.microLife?.setEmotion(emotion);
            },
            onMood: (emotion) => {
                this.currentEmotion = emotion;
                this.particles?.setMood(emotion);
                this.onMood(emotion);
            },
        });
        this.poses = pose;
        // The clips she starts with; IdleSystem never fetches a manifest of its own.
        await this.poses.apply();
        this._avatarSwap = new AvatarSwapCoordinator({
            create: (next) => new AvatarManager(new THREE.Scene(), next, next),
            commit: (candidate) => {
                const previous = commitAvatarReplacement(this, candidate, {
                    createIdle: (manager) => new IdleSystem(manager, { animationBaseUrl: '' }),
                    createSpeech: (manager) => new SpeechAnimator(manager),
                });
                this.presentation.syncAvatar();
                void this.poses.apply().catch((error) => console.warn('[demo] Clips for the new avatar failed:', error));
                return previous;
            },
        });
    }

    /**
     * Shows another VRM in her place. The previous model's meshes, materials and textures are
     * released (GPU memory included) once the new one is on stage; `releaseUrl` frees the blob:
     * URL as soon as the file has been read.
     */
    replaceAvatar(url, { releaseUrl = null } = {}) {
        this.voiceStop?.();
        return this._avatarSwap.replace(url, { releaseUrl });
    }

    applyAvatarStageLift() {
        const group = this.avatarManager?.avatar?.group;
        if (!group || group.userData.stageVisualLiftApplied) return;
        group.position.y += AVATAR_STAGE_VISUAL_LIFT;
        group.userData.stageVisualLiftApplied = true;
    }

    _head(target) {
        const head = this.avatarManager?.avatar?.vrm?.humanoid?.getRawBoneNode?.('head');
        return head ? head.getWorldPosition(target) : null;
    }

    setEmotion(emotion) {
        this._touchEmotion = null;
        this.presentation?.setEmotion(emotion);
    }

    /** Touch moods (annoyed, content) go through the emotion system, without covering one the
     * visitor picked; face/js/app.js _touchMood. */
    _touchMood(emotion) {
        const current = this.presentation?.emotion ?? 'neutral';
        if (emotion) {
            if (current !== 'neutral' && current !== this._touchEmotion) return;
            this._touchEmotion = emotion;
            this.presentation?.setEmotion(emotion);
        } else if (this._touchEmotion) {
            const ours = current === this._touchEmotion;
            this._touchEmotion = null;
            if (ours) this.presentation?.setEmotion('neutral');
        }
    }

    setTheme(theme) {
        this.room?.setTheme(theme);
    }

    /** «Mimos»: the camera comes close to her face; Explorar and Mimos never run together. */
    setTouchMode(on) {
        if (!this.touchReactions) return false;
        if (on && this.inspectorMode) this.setInspector(false);
        return this.touchReactions.setActive(on);
    }

    get touchMode() {
        return Boolean(this.touchReactions?.active);
    }

    _orbit() {
        if (!this.orbitControls) {
            this.orbitControls = new OrbitControls(this.camera, this.renderer.domElement);
            this.orbitControls.enableDamping = true;
            this.orbitControls.dampingFactor = 0.06;
            this.orbitControls.minDistance = 0.8;
            this.orbitControls.maxDistance = 16;
            this.orbitControls.enabled = false;
        }
        return this.orbitControls;
    }

    /** «Explorar»: free orbit around the room, starting from the isometric view. */
    setInspector(on) {
        on = Boolean(on);
        if (on === this.inspectorMode) return on;
        if (on && this.touchMode) this.setTouchMode(false);
        this.inspectorMode = on;
        const controls = this._orbit();
        const rimPanel = this.room?.getObject?.('avatar_soft_rim_panel');
        if (rimPanel) rimPanel.visible = !on;
        if (on) {
            controls.enabled = true;
            this._savedExposure = this.renderer.toneMappingExposure;
            this.renderer.toneMappingExposure = 1.05;
            this.goToView('isometricView');
        } else {
            controls.enabled = false;
            this._transition = null;
            this.camera.position.set(...HOME.position);
            this.camera.lookAt(...HOME.target);
            this.camera.fov = HOME.fov;
            this.camera.updateProjectionMatrix();
            if (typeof this._savedExposure === 'number') this.renderer.toneMappingExposure = this._savedExposure;
            this.idle?.resetRoomPlacement?.({ paused: this.speechAnimator?._talking === true });
            this.conversationCamera.reset();
        }
        return on;
    }

    goToView(name) {
        const source = VIEWS[name];
        if (!source) return false;
        if (!this.inspectorMode) this.setInspector(true);
        const preset = ROOM_DETAIL_PRESETS[name] ? frameRoomPreset(source, this.camera.aspect) : source;
        const controls = this._orbit();
        const target = new THREE.Vector3(...preset.target);
        const position = new THREE.Vector3(...preset.position);
        controls.maxDistance = Math.max(16, position.distanceTo(target) * 1.05);
        const duration = reducedMotion() ? 0 : (preset.duration ?? 700);
        this._transition = {
            startedAt: performance.now(), duration: Math.max(1, duration),
            fromPosition: this.camera.position.clone(), toPosition: position,
            fromTarget: controls.target.clone(), toTarget: target,
            fromFov: this.camera.fov, toFov: preset.fov ?? this.camera.fov,
        };
        controls.enabled = false;
        return true;
    }

    _updateTransition() {
        const transition = this._transition;
        if (!transition) return false;
        const controls = this._orbit();
        const t = THREE.MathUtils.clamp((performance.now() - transition.startedAt) / transition.duration, 0, 1);
        const eased = t * t * (3 - 2 * t);
        this.camera.position.lerpVectors(transition.fromPosition, transition.toPosition, eased);
        controls.target.lerpVectors(transition.fromTarget, transition.toTarget, eased);
        this.camera.fov = THREE.MathUtils.lerp(transition.fromFov, transition.toFov, eased);
        this.camera.updateProjectionMatrix();
        this.camera.lookAt(controls.target);
        if (t >= 1) {
            this._transition = null;
            controls.enabled = this.inspectorMode;
            controls.update();
        }
        return true;
    }

    resize() {
        this.camera.aspect = innerWidth / innerHeight;
        this.camera.updateProjectionMatrix();
        this.graphicsQuality.resize();
    }

    /**
     * Widens the «Mimos» close-up on tall screens (closeUpWiden) like a wider lens, without moving
     * the camera: a view offset larger than the screen. Touch picking reads the same projection,
     * so the visitor still touches what they see. `blend` follows the close-up in and out.
     */
    _fitCloseUp(blend) {
        const camera = this.camera;
        const eased = blend * blend * (3 - 2 * blend);
        const widen = 1 + (closeUpWiden(innerWidth / innerHeight) - 1) * eased;
        if (widen <= 1.0005) {
            if (camera.view?.enabled) camera.clearViewOffset();
            return;
        }
        const w = innerWidth, h = innerHeight;
        camera.setViewOffset(w, h, -((widen - 1) * w) / 2, -((widen - 1) * h) / 2, widen * w, widen * h);
    }

    /**
     * Compiles every shader of the room and of Iris before the first frame. On a first visit the
     * GPU compiles about 46 programs; one by one at the first frame that took about 7 s on
     * Windows (Direct3D), while with KHR_parallel_shader_compile they compile side by side.
     * Never fails: without the extension three.js compiles them as it would at the first frame.
     */
    async warmUp() {
        // The scene is drawn into the composer's target (linear, no tone mapping): compile the
        // same program variants, not the ones for drawing straight to the screen. compileAsync
        // creates every program before it returns its promise, so the target is restored at once.
        // The touch rig patches her face materials when it attaches (the first frame in the app):
        // attach it now, so the face compiles once, with the patch.
        this.touchReactions?.update();
        const previous = this.renderer.getRenderTarget();
        let ready;
        try {
            this.renderer.setRenderTarget(this.composer.renderTarget1);
            ready = this.renderer.compileAsync(this.scene, this.camera);
        } catch (error) {
            console.warn('[demo] shader warm-up:', error);
        } finally {
            this.renderer.setRenderTarget(previous);
        }
        try {
            await ready;
        } catch (error) {
            console.warn('[demo] shader warm-up:', error);
        }
    }

    /** One frame of the room behind the loader: compiles the bloom and output passes, which
     * compileAsync does not reach, while Iris is still on her way. */
    renderOnce() {
        try {
            this.composer.render(0);
        } catch (error) {
            console.warn('[demo] first room frame:', error);
        }
    }

    start() {
        const frame = () => {
            this._frame = requestAnimationFrame(frame);
            this._step();
        };
        frame();
    }

    _step() {
        const dt = Math.min(this.clock.getDelta(), 0.05);
        const t = this._elapsed += dt;
        if (this.inspectorMode) {
            if (!this._updateTransition()) this.orbitControls?.update();
        } else {
            this.conversationCamera.update(dt, t, null, null, this.touchReactions?.closeUp?.blend ?? 0);
            this.touchReactions?.updateCamera(dt, { reducedMotion: reducedMotion() });
        }
        this._fitCloseUp(this.inspectorMode ? 0 : this.touchReactions?.closeUp?.blend ?? 0);
        this.touchReactions?.update();
        this.microLife?.beginFrame();
        this.microLife?.update(dt, t);
        this.avatarManager?.update(dt, t, { deferVRM: true });
        this.particles?.update(dt, t);
        this.lipSync?.update(dt);
        this.idle?.update(dt, t);
        this.room?.update(dt, t);
        const explicitAnimation = Boolean(this.idle?.isExplicitAnimationActive?.()
            || this.idle?._vrmaExternalClip || this.idle?.currentPose);
        if (explicitAnimation) this.speechAnimator?.yieldToExternalClip?.();
        else this.speechAnimator?.update(dt, t);
        this.microLife?.applyPost(dt);
        this.avatarManager?.finalizeFrame(dt);
        this.composer.render();
        if (this._firstFrame && this.avatarManager?.avatar) {
            this._firstFrame(performance.now());
            this._firstFrame = null;
        }
    }
}
