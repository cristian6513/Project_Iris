/**
 * Pre-recorded lines in IRIS' voice (pagina-iris/demo/assets/voice/, cut from the user's Fish
 * Audio takes by tools/build_voice_lines.py). Nothing is synthesized: each button plays a short
 * MP3 from this site, the mouth follows its loudness and its words give the vowel shapes
 * (lipsync.js), and her face shows the line's emotion while she speaks.
 */
export class VoiceLines {
    constructor({ lines, getLipSync, presentation, onCaption = () => {}, audioFactory = (url) => new Audio(url) }) {
        Object.assign(this, { lines, getLipSync, presentation, onCaption, audioFactory });
        this.audio = null;
        this.current = null;
    }

    stop() {
        const audio = this.audio;
        if (!audio) return;
        this.audio = null;
        this.current = null;
        audio.onplaying = audio.onended = audio.onerror = null;
        try { audio.pause(); } catch { /* already stopped */ }
        this._finish();
    }

    _finish() {
        this.getLipSync()?.stopAudioReactive?.();
        this.presentation?.end?.();
        window.dispatchEvent(new CustomEvent('IRIS:speech-end'));
        this.onCaption('');
    }

    /** Plays line `id`; a second press on the line that is playing stops it. */
    play(id) {
        const line = this.lines.find((item) => item.id === id);
        if (!line) return false;
        const replay = this.current === id;
        this.stop();
        if (replay) return false;
        const audio = this.audioFactory(line.url);
        audio.preload = 'auto';
        this.audio = audio;
        this.current = id;
        let started = false;
        audio.onplaying = () => {
            if (this.audio !== audio || started) return;
            started = true;
            window.dispatchEvent(new CustomEvent('IRIS:speech-start', { detail: { text: line.text } }));
            this.presentation?.start?.({ emotion: line.emotion });
            this.getLipSync()?.startAudioReactive?.(audio, { text: line.text });
            this.onCaption(line.text);
        };
        const done = () => {
            if (this.audio !== audio) return;
            this.audio = null;
            this.current = null;
            if (started) this._finish();
        };
        audio.onended = done;
        audio.onerror = done;
        const playing = audio.play();
        playing?.catch?.(done);
        return true;
    }
}
