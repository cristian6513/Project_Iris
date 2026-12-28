/**
 * Trusted Types for the demo (its CSP has `require-trusted-types-for 'script'` and
 * `trusted-types default`). The demo itself never writes HTML or script text: it builds every
 * element with createElement and textContent.
 *
 * One thing needs a policy: three's KTX2Loader decodes textures in Web Workers it starts from a
 * blob: URL it made itself. This default policy lets a Worker start from a blob: URL of this
 * page's own origin, and nothing else: any other script URL, any HTML and any script text are
 * refused (returning null blocks the sink).
 */
const sameOriginBlob = `blob:${globalThis.location?.origin}/`;

export function allowScriptURL(url, sink = '') {
    const value = String(url);
    return value.startsWith(sameOriginBlob) && /^Worker constructor$/i.test(String(sink)) ? value : null;
}

if (globalThis.trustedTypes?.createPolicy && !globalThis.trustedTypes.defaultPolicy) {
    globalThis.trustedTypes.createPolicy('default', {
        createScriptURL: (url, _type, sink) => allowScriptURL(url, sink),
    });
}
