/**
 * «Tamaño del texto» in the wizard's header: the same preference and control as IRIS OS
 * (face/js/text_size.js), saved through the wizard's own endpoint because Core may be stopped.
 */
import { TextSizeControl, applyTextSize, notSaved } from '/shared/text_size.js?v=2';

async function save(size) {
    const response = await fetch('/api/save-text-size', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text_size: size }),
    });
    if (!response.ok) throw await notSaved(response);
    return (await response.json()).text_size;
}

const host = document.getElementById('wizard-text-size');
let chosen = false;
if (host) new TextSizeControl(host, { save: (size) => { chosen = true; return save(size); } });
try {
    const response = await fetch('/api/current-config');
    // A choice made while this was loading stays.
    if (response.ok && !chosen) applyTextSize((await response.json()).text_size);
} catch { /* offline: «Normal» */ }
