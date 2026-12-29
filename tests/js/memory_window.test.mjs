// «Memoria de IRIS» with «Muy grande» text in a 1280×680 window: its lower buttons were cut off and
// nothing scrolled to them (review of 2026-12-28). text_size.css enlarges each part of the window, so
// the window itself must scroll, no part may shrink to fit, and the row of buttons stays in view.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(new URL(`../../face/${path}`, import.meta.url), 'utf8');
const styles = read('css/styles.css').replace(/\/\*[^]*?\*\//g, '');
const rule = (selector) => {
    const found = [...styles.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter((match) => match[1].trim() === selector);
    assert.ok(found.length, `${selector} is in styles.css`);
    return found.map((match) => match[2]).join('\n');
};

test('every button of Memoria can be reached, whatever the size of the text', () => {
    const panel = rule('.memory-panel');
    assert.match(panel, /max-height:\s*\d+vh/);
    assert.match(panel, /overflow:\s*hidden auto/);
    assert.match(rule('.memory-panel > *'), /flex:\s*none/);
    const footer = rule('.memory-footer');
    assert.match(footer, /position:\s*sticky/);
    assert.match(footer, /bottom:\s*0/);
    assert.match(rule('.memory-list'), /min-height:\s*\d+px/);
});

test('Memoria follows the colours of Theme Studio', () => {
    const block = [...styles.matchAll(/([^{}]*\.memory-(?:modal|panel|header|title|icon|close|input|btn|turn)[^{}]*)\{([^{}]*)\}/g)];
    assert.ok(block.length > 10);
    assert.match(rule('.memory-modal'), /--iris-os-accent:\s*var\(--iris-theme-accent/);
    for (const [, selector, body] of block) assert.doesNotMatch(body, /#(?:ffc|d4a|f5b)/i, `${selector.trim()}: the old gold`);
});
