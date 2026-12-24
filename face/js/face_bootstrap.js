import { publishDesktopFaceState } from './desktop_host.js?v=4';
import { applyStoredReducedMotion } from './loading_progress.js?v=1';

applyStoredReducedMotion();

// Observe failures while fetching, parsing or evaluating the room's module graph,
// even when the code that normally starts the app never gets to run.
void import('./app.js?v=490').then(({ startIrisFace }) => startIrisFace()).catch(error => {
    console.error('IRIS init failed:', error);
    publishDesktopFaceState('error');
    const loading = document.getElementById('loading-screen');
    if (loading) {
        const message = document.createElement('p');
        message.style.color = '#ef4444';
        message.textContent = 'IRIS no pudo abrir la habitación. Cierra la app y vuelve a abrirla; si sigue igual, repárala con su instalador.';
        loading.replaceChildren(message);
    }
});
