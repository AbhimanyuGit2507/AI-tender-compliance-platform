/* BidBharo service worker: keeps the page shell and the built files; everything else goes straight to the network. */
const CACHE = 'bidbharo-shell-v2'; // a new name drops the old cache, which could hold an HTML page saved as a script

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

const isHtml = (res) => (res.headers.get('content-type') || '').includes('text/html');
const keep = (key, res) => {
  const copy = res.clone();
  return caches.open(CACHE).then((cache) => cache.put(key, copy)).catch(() => {});
};

/** Every page is the same shell, so the newest one is kept for when the connection drops. */
async function page(event) {
  try {
    const res = await fetch(event.request);
    if (res.ok && !res.redirected && isHtml(res)) event.waitUntil(keep('/', res));
    return res;
  } catch {
    return (await caches.match('/')) || Response.error();
  }
}

/** Built files carry a hash in their name, so a kept copy is never out of date. */
async function asset(event) {
  const kept = await caches.match(event.request);
  if (kept) return kept;
  try {
    const res = await fetch(event.request);
    if (res.ok && !isHtml(res)) event.waitUntil(keep(event.request, res));
    return res;
  } catch {
    return Response.error();
  }
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/assets/')) event.respondWith(asset(event));
  else if (req.mode === 'navigate' && !url.pathname.startsWith('/api/')) event.respondWith(page(event));
});
