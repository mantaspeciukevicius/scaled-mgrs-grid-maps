const cacheName = 'mgrs-gps-__GPS_REVISION__';
const assets = ['/gps/', '/static/gps.js', '/static/gps.css', '/static/gps-projection.js'];

self.addEventListener('install', event => {
    event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(assets.map(path => new Request(path, {cache: 'reload'})))).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
    event.waitUntil((async () => {
        for (const name of await caches.keys()) {
            if (name.startsWith('mgrs-gps-') && name !== cacheName) await caches.delete(name);
        }
        await self.clients.claim();
    })());
});

self.addEventListener('fetch', event => {
    const url = new URL(event.request.url);
    if (event.request.method !== 'GET' || url.origin !== self.location.origin ||
        !assets.includes(url.pathname)) return;
    event.respondWith(caches.open(cacheName).then(async cache =>
        await cache.match(url.pathname) || (async () => {
            const response = await fetch(event.request);
            if (response.ok) await cache.put(url.pathname, response.clone()).catch(() => {});
            return response;
        })()));
});
