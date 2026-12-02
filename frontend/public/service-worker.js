const STATIC_CACHE = 'kdmc-static-v1';
const STATIC = /^(\/assets\/[A-Za-z0-9_.-]+-[A-Za-z0-9_-]+\.(?:js|css)|\/kdmc-(?:192|512)\.png)$/;

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(
    keys.filter(key => key.startsWith('kdmc-static-') && key !== STATIC_CACHE).map(key => caches.delete(key)),
  )));
});

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.search || !STATIC.test(url.pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(STATIC_CACHE);
    const cached = await cache.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    if (response.ok && response.type === 'basic') await cache.put(request, response.clone());
    return response;
  })());
});
