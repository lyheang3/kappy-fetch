'use strict';

const pages = new Set(['/', '/login', '/join', '/admin', '/history']);
const offline = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Workspace unavailable · Merchant Scout</title>
<style>
:root { color-scheme: light; font: 100%/1.6 system-ui,sans-serif; background: #FFF6EC; color: #1D1511; }
body { margin: 0; min-height: 100vh; min-height: 100dvh; display: grid; place-items: center; }
main { width: min(25rem, 84vw); }
.brand { display: flex; align-items: center; gap: .65rem; font-weight: 650; }
h1 { font-size: clamp(2rem, 7vw, 3rem); line-height: 1.12; margin: 1.6rem 0 .8rem; }
p { margin: 0 0 1.5rem; }
a { display: inline-block; padding: .7rem 1.1rem; border-radius: .5rem; background: #F95A1B; color: #1D1511; font-weight: 650; text-decoration: none; }
a:focus-visible { outline: .2rem solid #C9400A; outline-offset: .22rem; }
</style></head><body><main>
<div class="brand"><svg aria-hidden="true" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#F95A1B"/><path d="M10 23V9m1 8 10-8m-7 6 8 8" stroke="#1D1511" stroke-linecap="round" stroke-linejoin="round" stroke-width="2.6" fill="none"/></svg>Merchant Scout</div>
<h1>Workspace unavailable</h1><p>Check your connection, then reload this page to continue your research.</p>
<a href="/">Open workspace</a></main></body></html>`;

self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const {request} = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || request.mode !== 'navigate' ||
      url.origin !== self.location.origin || !pages.has(url.pathname)) return;

  // Keep every session decision on the server. The offline document is fixed public text.
  event.respondWith(fetch(request).catch(() => new Response(offline, {
    status: 503,
    headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'no-store',
      'Referrer-Policy': 'no-referrer',
      'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    }
  })));
});
