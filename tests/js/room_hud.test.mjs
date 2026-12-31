// 2026-12-30: the bar of rooms, Poses · Explorar · Mimos, the version and the mood had six styles written
// one over another in styles.css, in a fixed gold that no theme changed. They have one sheet now.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8');
const html = read('face/index.html');
const hud = read('face/css/room_hud.css').replace(/\/\*[\s\S]*?\*\//g, '');
const styles = read('face/css/styles.css').replace(/\/\*[\s\S]*?\*\//g, '');

const OURS = ['#status-bar', '.status-indicator', '.IRIS-identity', '.IRIS-name', '.IRIS-version', '#room-selector', '.room-sel-label',
    '.room-btn', '#room-top-actions', '.pose-toggle', '.pose-items', '.pose-btn', '#emotion-display', '.emotion-emoji', '.emotion-label',
    '.emotion-energy', '.inspect-room-hud', '.inspect-preset-btn', '.room-hotspot-btn', '.inspect-zone-card', '.vision-privacy-indicator'];

test('what floats over the room is styled in one place', () => {
    assert.match(html, /href="css\/room_hud\.css\?v=\d+"/);
    for (const name of OURS) {
        const used = new RegExp(`${name.replace('.', '\\.')}(?![\\w-])`);
        assert.match(hud, used, `${name} is in room_hud.css`);
        const elsewhere = [...styles.matchAll(/([^{}]+)\{/g)].map((rule) => rule[1])
            .filter((head) => used.test(head) && !head.includes('IRIS-workbench-focus'));
        assert.deepEqual(elsewhere, [], `${name} is not in styles.css too`);
    }
});

test('it takes the colours and the letters of the theme, with no gold of its own', () => {
    assert.match(hud, /--hud-accent: var\(--iris-theme-accent, #73f7ff\)/);
    assert.match(hud, /--hud-accent-2: var\(--iris-theme-accent-2, #ff74d4\)/);
    assert.match(hud, /var\(--iris-ui-font,/);
    assert.doesNotMatch(hud, /--iris-gold|--os-amber|212, ?160, ?23|255, ?184, ?107/);
    // The capital that opens her words, and the dock, follow it as well.
    assert.match(styles, /#subtitle-text \.highlight \{\s*color: var\(--iris-theme-accent/);
    assert.match(styles, /\.action-btn span\.quick-icon \{\s*color: var\(--iris-theme-accent/);
});

test('an entrance does not stay applied: it would take the blur from the tray inside', () => {
    for (const [, value] of hud.matchAll(/animation:([^;]*hud-in[^;]*);/g)) assert.doesNotMatch(value, /\b(both|forwards)\b/, value);
});

test('each mood has its face, and the app says which one', async () => {
    const { EMOTIONS } = await import('../../face/js/emotions.js');
    for (const { base } of Object.values(EMOTIONS)) {
        if (base !== 'neutral') assert.ok(hud.includes(`[data-mood="${base}"] .mood-mouth`), base);
    }
    const method = read('face/js/app.js').match(/    _showEmotion\(emotion\) \{([\s\S]*?)\n    \}/)[1];
    const nodes = { 'emotion-display': { dataset: {} }, 'emotion-label': {} };
    const show = new Function('emotion', 'document', 'EMOTIONS', method);
    const app = { _updateEmotionEnergy() {}, _triggerEmotionBounce() {} };
    show.call(app, 'cariñosa', { getElementById: (id) => nodes[id] }, EMOTIONS);
    assert.equal(nodes['emotion-display'].dataset.mood, 'feliz');
    assert.equal(nodes['emotion-label'].textContent, 'cariñosa');
});
