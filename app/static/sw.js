// Subir esta versão a cada mudança visual que precise chegar em quem já usa o
// site: o `activate` abaixo apaga todo cache com nome diferente, então o
// dispositivo descarta os assets antigos na próxima visita.
const CACHE_NAME = 'usebusao-v5';
const ASSETS_TO_CACHE = [
  '/',
  '/static/css/bootstrap.min.css',
  '/static/css/bootstrap-icons.min.css',
  '/static/js/bootstrap.bundle.min.js',
  '/static/img/bus_custom.svg',
  '/static/manifest.json'
];

// Install event - cache static assets
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(ASSETS_TO_CACHE);
    })
  );
  self.skipWaiting();
});

// Activate event - clean up old caches
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((cacheNames) => {
      return Promise.all(
        cacheNames.map((cacheName) => {
          if (cacheName !== CACHE_NAME) {
            return caches.delete(cacheName);
          }
        })
      );
    })
  );
  self.clients.claim();
});

// Guardar a página de uma linha favoritada, para ela abrir no ponto sem sinal.
//
// Antes disso, favoritar não baixava nada: quem favoritava sem nunca abrir a
// linha caía no fallback da home quando ficava offline — justamente parado no
// ponto, que é onde a rede da região falha. A grade inteira vem renderizada no
// HTML pelo servidor, então guardar a página basta; não precisa de API.
self.addEventListener('message', (event) => {
  const dados = event.data || {};
  if (dados.tipo !== 'guardar-rota' || !dados.url) return;

  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      // Ignora falha de propósito: sem rede na hora de favoritar, o favorito
      // continua valendo e a página é guardada na próxima visita.
      cache.add(new Request(dados.url, { cache: 'reload' })).catch(() => {})
    )
  );
});

// Verifica se a requisição é de uma página HTML (navegação)
function isNavigationRequest(request) {
  return (
    request.mode === 'navigate' ||
    (request.method === 'GET' &&
      request.headers.get('accept')?.includes('text/html'))
  );
}

// Fetch event
self.addEventListener('fetch', (event) => {
  // Ignorar requisições cross-origin
  if (!event.request.url.startsWith(self.location.origin)) {
    return;
  }

  // Ignorar POST e chamadas de API
  if (event.request.method !== 'GET' || event.request.url.includes('/api/')) {
    return;
  }

  // Páginas HTML → Network-First (sempre busca do servidor, cache só offline)
  if (isNavigationRequest(event.request)) {
    event.respondWith(
      fetch(event.request)
        .then((networkResponse) => {
          if (networkResponse && networkResponse.status === 200) {
            const clone = networkResponse.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
          }
          return networkResponse;
        })
        .catch(() => {
          return caches.match(event.request).then((cached) => cached || caches.match('/'));
        })
    );
    return;
  }

  // Assets estáticos → Stale-While-Revalidate (rápido + atualiza em background)
  event.respondWith(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.match(event.request).then((cachedResponse) => {
        const fetchPromise = fetch(event.request).then((networkResponse) => {
          if (
            networkResponse &&
            networkResponse.status === 200 &&
            networkResponse.type === 'basic'
          ) {
            cache.put(event.request, networkResponse.clone());
          }
          return networkResponse;
        }).catch(() => {});

        return cachedResponse || fetchPromise;
      });
    })
  );
});

