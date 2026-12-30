/* Karaoke Familiar — la página funciona sin internet.
   "Red primero": si hay señal trae la versión más nueva; si no, usa la copia guardada.
   Las canciones no pasan por aquí: están en IndexedDB. */
const CACHE = 'karaoke-v7';
const ARCHIVOS = ['./', 'index.html', 'estilos.css?v=7', 'app.js?v=7', 'manifest.webmanifest', 'icono-192.png', 'icono-512.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ARCHIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  const url = new URL(req.url);
  // La carpeta de canciones es grande y ya está en el disco: no se copia a la caché.
  if (req.method !== 'GET' || url.origin !== location.origin || url.pathname.includes('/canciones/')) return;
  e.respondWith(
    fetch(req.mode === 'navigate' ? new Request(req, { cache: 'no-cache' }) : req)
      .then((res) => {
        if (res.ok) { const copia = res.clone(); caches.open(CACHE).then((c) => c.put(req, copia)); }
        return res;
      })
      .catch(() => caches.match(req, { ignoreSearch: req.mode === 'navigate' }).then((r) => r || caches.match('index.html')))
  );
});
