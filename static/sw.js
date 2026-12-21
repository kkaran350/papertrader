/* PaperTrader service worker: keeps the app's own files in the browser so the page opens instantly,
   even while the free server is waking up. Live data (/api/...) is never cached here. */
const CACHE = 'pt-shell-v18';
const SHELL = ['/', '/static/app.js', '/static/style.css', '/api/config', '/manifest.webmanifest', '/static/icon-192.png'];

self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(
  caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));

self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin) return;
  if (u.pathname.startsWith('/api/') && u.pathname !== '/api/config') return;
  const nav = r.mode === 'navigate', key = nav && u.pathname === '/' ? '/' : r;
  // stale-while-revalidate: answer from the cache at once, fetch a fresh copy for next time
  e.respondWith(caches.open(CACHE).then(async c => {
    const hit = await c.match(key);
    const fresh = fetch(r).then(res => { if (res.ok && res.type === 'basic') c.put(key, res.clone()); return res; });
    if (hit) { e.waitUntil(fresh.catch(() => {})); return hit; }
    return fresh;
  }));
});
