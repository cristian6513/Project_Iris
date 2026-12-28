/**
 * The demo's animation library: a few clips at the start, every other pose when it is first
 * asked for. IdleSystem (face/js/idle_system.js) takes a manifest snapshot with the clips and
 * where to fetch them; this one grows with each pose the visitor tries, so the page never
 * downloads the whole library and never fetches a manifest from a server.
 *
 * `manifest` and `urls` come from the build (virtual:iris-demo/clips): the clips subset of
 * face/animations/manifest.json and the hashed URL of each clip.
 */

/** The manifest IdleSystem sees with `loaded` clips, and where each one is. */
export function demoSnapshot(loaded, { manifest, urls }) {
    const names = [...loaded].filter((name) => urls[name]).sort();
    const clips = Object.fromEntries(names.map((name) => [name, manifest.clips[name]]));
    const resources = Object.fromEntries(names.map((name) => [name, {
        filename: manifest.clips[name], revision: manifest.clips[name], format: 'vrma', url: urls[name],
    }]));
    return { manifest: { ...manifest, clips }, resources, revision: `demo:${names.join(',')}` };
}

export class PoseLibrary {
    constructor({ getIdle, startClips = [], urls, manifest }) {
        Object.assign(this, { getIdle, urls, manifest });
        this.loaded = new Set(startClips.filter((name) => urls[name]));
    }

    snapshot() {
        return demoSnapshot(this.loaded, { manifest: this.manifest, urls: this.urls });
    }

    /** Hands the current library to the idle system (after the avatar arrives or changes). */
    apply() {
        const idle = this.getIdle();
        if (!idle) return Promise.resolve({ failed: [] });
        return idle.applyManifest(this.snapshot());
    }

    has(name) {
        return Boolean(this.urls[name]);
    }

    /** Downloads `name` if it is not there yet; true once it can play. */
    async ensure(name) {
        if (!this.has(name)) return false;
        if (!this.loaded.has(name)) {
            this.loaded.add(name);
            const { failed = [] } = await this.apply();
            if (failed.includes(name)) {
                this.loaded.delete(name);
                return false;
            }
        }
        return Boolean(this.getIdle()?._vrmaPlayer?.hasAnimation(name));
    }

    /** Plays the pose, downloading it first if needed. */
    async play(name) {
        if (!await this.ensure(name)) return false;
        return Boolean(this.getIdle()?.trigger(name));
    }
}
