// The app's service worker: some browsers want one before they offer to install the app. It keeps
// nothing: the hub's pages, its API and the art all come from the network, as without it. It is
// registered only in a secure context (lib/install.svelte.js registerWorker).

self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('fetch', (event) => {
  // The page's own GETs; anything else the browser sends as it would without a worker.
  const { request } = event
  if (request.method !== 'GET' || new URL(request.url).origin !== self.location.origin) return
  event.respondWith(fetch(event.request))
})
