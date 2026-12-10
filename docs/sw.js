// Radar Laboral — service worker.
// Siempre pide primero a la red (datos frescos); si no hay conexión, muestra lo último guardado.
const CACHE = "radar-v5";
const BASE = ["./", "index.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png"];

self.addEventListener("install", ev => {
  ev.waitUntil(caches.open(CACHE).then(c => c.addAll(BASE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", ev => {
  ev.waitUntil(
    caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", ev => {
  const req = ev.request;
  if (req.method !== "GET" || new URL(req.url).origin !== self.location.origin) return;  // fuentes, etc.: directo
  ev.respondWith(
    fetch(req, { cache: "no-cache" })      // siempre revalida con el servidor: nunca una versión vieja
      .then(res => {
        if (res.ok) {
          const copia = res.clone();
          // se guarda sin el parámetro de cache-busting para encontrarlo sin conexión
          caches.open(CACHE).then(c => c.put(req.url.split("?")[0], copia));
        }
        return res;
      })
      .catch(() => caches.match(req.url.split("?")[0]).then(r => r || caches.match("./")))
  );
});
