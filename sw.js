// GeoAtlas: cache only public application assets.
const CACHE_NAME = 'geoatlas-public-v34';
const PUBLIC_ASSETS = new Set([
    '/public/profile.css', '/public/profile.js',
    '/favicon.ico', '/public/images/favicon-16.png', '/public/images/favicon-32.png',
    '/public/images/apple-touch-icon.png',
    '/quiz.js', '/public/theme.js', '/public/nav.js', '/public/nav.css',
    '/public/design-system.css', '/public/a11y.js',
    '/public/landing.css', '/public/landing.js',
    '/public/map.css', '/public/map-controls.css', '/public/map-controls.js',
    '/public/map-workspace.css', '/public/map-workspace.js',
    '/public/admin.css', '/public/admin.js', '/public/dictionary.js',
    '/public/practicum.js', '/public/analytics.js',
    '/public/education.css', '/public/education.js',
    '/public/timeline.js', '/public/timeline.css',
    '/public/studio.js', '/public/studio.css',
    '/public/remote-sensing.js', '/public/remote-sensing.css',
    '/public/hydrology.js', '/public/hydrology.css',
    '/public/atlases.js', '/public/atlases.css',
    '/public/map-manager-admin.js', '/public/map-manager-admin.css',
    '/public/user-map-catalog.js', '/public/user-map.js', '/public/user-map.css',
    '/public/legal.js', '/public/legal.css', '/public/privacy.js'
]);

function isPublicAsset(request, url) {
    return request.method === 'GET' && url.origin === self.location.origin &&
        PUBLIC_ASSETS.has(url.pathname) && request.destination !== 'document';
}

function offlineResponse(request) {
    if (request.mode === 'navigate' || request.destination === 'document') {
        return new Response('<!doctype html><html lang="ru"><meta charset="utf-8"><link rel="icon" href="/favicon.ico"><title>GeoAtlas — нет подключения</title><p>Нет подключения к серверу. Для доступа к личным данным войдите после восстановления связи.</p></html>', {
            status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' }
        });
    }
    return new Response('Офлайн-режим: ресурс недоступен', {
        status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' }
    });
}

self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(CACHE_NAME).then(async (cache) => {
        for (const path of PUBLIC_ASSETS) {
            try {
                const response = await fetch(path);
                if (response.ok && !response.headers.get('Cache-Control')?.includes('no-store')) {
                    await cache.put(path, response);
                }
            } catch (_) { /* The asset will load on the next online visit. */ }
        }
    }));
    self.skipWaiting();
});

self.addEventListener('activate', (event) => {
    event.waitUntil(caches.keys().then(keys => Promise.all(
        keys.filter(key => key.startsWith('geoatlas-') && key !== CACHE_NAME)
            .map(key => caches.delete(key))
    )).then(() => self.clients.claim()));
});

self.addEventListener('message', (event) => {
    if (event.data?.type !== 'GEOATLAS_LOGOUT') return;
    event.waitUntil(caches.keys().then(keys => Promise.all(
        keys.filter(key => key.startsWith('geoatlas-')).map(key => caches.delete(key))
    )));
});

self.addEventListener('fetch', (event) => {
    const request = event.request;
    const url = new URL(request.url);
    if (url.origin !== self.location.origin || request.method !== 'GET') return;
    if (url.pathname.startsWith('/api/privacy/') || url.pathname.startsWith('/api/auth/') || url.pathname.startsWith('/account/')) return;

    if (!isPublicAsset(request, url)) {
        event.respondWith(fetch(new Request(request, { cache: 'no-store' }))
            .catch(() => offlineResponse(request)));
        return;
    }

    event.respondWith(fetch(new Request(request, { cache: 'no-cache' })).then(response => {
        if (response.ok && !response.headers.get('Cache-Control')?.includes('no-store')) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then(cache => cache.put(request, copy));
        }
        return response;
    }).catch(async () => (await caches.match(request)) || offlineResponse(request)));
});
