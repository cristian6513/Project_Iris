/** «Reportar un problema»: opens the owner's Google Forms form in the browser, where the person
 * writes and sends it. IRIS sends nothing by itself: it only fills in its version and the Windows
 * version, which stay visible in the form and can be changed. Never errors, names or paths.
 * Without a form there is no button. The community's Discord opens from the same places. */
export const REPORT_FORM = Object.freeze({ id: '1FAIpQLSdWs-TnMdSMd9623SUKe0xZxzjsrsXmN6XXyFyTOb0hBFD8wQ', technical: '1028335676' });
/** The same permanent invitation as the website (pagina-iris/site.config.json). */
export const DISCORD_INVITE = 'https://discord.gg/jZ6CVGp6Wd';

export function reportFormReady({ id = '', technical = '' } = {}) {
    return /^[\w-]{30,120}$/.test(id) && /^\d{4,14}$/.test(technical);
}

/** Windows 11 keeps saying it is version 10 in the user agent; platformVersion 13 or later is 11. */
export async function windowsName(nav = globalThis.navigator) {
    try {
        const { platform, platformVersion } = await nav.userAgentData.getHighEntropyValues(['platformVersion']);
        const major = Number.parseInt(platformVersion, 10);
        if (platform === 'Windows' && major > 0) return major >= 13 ? 'Windows 11' : 'Windows 10';
    } catch { /* another browser: say nothing rather than guess */ }
    return '';
}

export function reportUrl({ version = '', windows = '' } = {}, form = REPORT_FORM) {
    if (!reportFormReady(form)) return '';
    const url = new URL(`https://docs.google.com/forms/d/e/${form.id}/viewform`);
    url.searchParams.set('usp', 'pp_url');
    url.searchParams.set(`entry.${form.technical}`, [`IRIS ${String(version).trim() || 'sin versión'}`, windows].filter(Boolean).join(' · '));
    return url.href;
}

export function reportCard(id, form = REPORT_FORM) {
    if (!reportFormReady(form)) return '';
    return `<section class="os-theme-card os-report-card" id="${id}">
        <header><span>¿Algo no funciona?</span></header>
        <p>Cuéntalo en un formulario de Google: qué hacías y qué pasó. Se abre en tu navegador, y tú lo envías.</p>
        <p>IRIS solo escribe ahí su versión y la de Windows. No añade tus conversaciones, archivos ni claves.</p>
        <p>También puedes preguntar o proponer ideas en el Discord de IRIS OS.</p>
        <div class="os-update-actions"><button type="button" data-open-discord title="Abre el navegador">Entrar al Discord</button><button type="button" data-report-problem title="Abre el navegador">Reportar un problema</button></div>
    </section>`;
}

/** The address is ready before the click: a window opened after waiting could be blocked. */
export function connectReportButtons(root, { version = () => '', open = (url) => window.open(url, '_blank', 'noopener'),
    nav = globalThis.navigator, form = REPORT_FORM } = {}) {
    if (!root) return;
    let windows = '';
    const ready = reportFormReady(form);
    if (ready) void windowsName(nav).then((name) => { windows = name; });
    else root.querySelectorAll?.('[data-report-problem]').forEach((button) => { button.hidden = true; });
    root.addEventListener('click', (event) => {
        if (event.target?.closest?.('[data-open-discord]')) open(DISCORD_INVITE);
        else if (ready && event.target?.closest?.('[data-report-problem]')) open(reportUrl({ version: version(), windows }, form));
    });
}
