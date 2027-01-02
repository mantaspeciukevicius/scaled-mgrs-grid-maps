const cacheName = 'mgrs-gps2-__GPS_REVISION__';
const revision = '__GPS_REVISION__';
const assets = ['/gps2/', '/static/gps2.js', '/static/gps2.css', '/static/gps-projection.js', '/static/gps2-qr-library.js', '/static/gps2-qr.js'];
const versioned = path => path === '/gps2/' ? path : path + '?v=' + revision;

self.addEventListener('install', event => {
    event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(assets.map(path => new Request(versioned(path), {cache: 'reload'})))).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
    event.waitUntil((async () => {
        for (const name of await caches.keys()) {
            if (name.startsWith('mgrs-gps2-') && name !== cacheName) await caches.delete(name);
        }
        await self.clients.claim();
    })());
});

self.addEventListener('fetch', event => {
    const url = new URL(event.request.url);
    if (event.request.method !== 'GET' || url.origin !== self.location.origin ||
        !assets.includes(url.pathname)) return;
    event.respondWith(caches.open(cacheName).then(async cache =>
        await cache.match(event.request.url) || (async () => {
            const response = await fetch(event.request);
            if (response.ok) await cache.put(event.request.url, response.clone()).catch(() => {});
            return response;
        })()));
});
