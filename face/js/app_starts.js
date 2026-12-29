/** Which installed apps may start with IRIS, and which ones the person switched on (Administrar aplicaciones). */
export function appStarts(fetchImpl = (...args) => fetch(...args)) {
    const read = async (response) => { if (!response.ok) throw new Error(`HTTP ${response.status}`); return response.json(); };
    return {
        load: async () => (await read(await fetchImpl('/api/app-packages/starts', { cache: 'no-store' }))).apps || {},
        set: async (id, on) => (await read(await fetchImpl(`/api/app-packages/${id}/start`, { method: 'PUT',
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on }) }))).on,
    };
}
