// Minimal service worker: enough to make the app installable to the home
// screen and to serve the shell fast. We deliberately do NOT cache the
// channel API or any stream data (those must always be live).
const SHELL = "cloudtv-shell-v1";
const ASSETS = ["/", "/index.html", "/style.css", "/app.js", "/hls.min.js", "/manifest.json"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  // Never intercept live data — let it hit the network every time.
  if (url.pathname.startsWith("/api/") ||
      url.pathname.startsWith("/play/") ||
      url.pathname.startsWith("/seg") ||
      url.pathname.startsWith("/livecheck")) {
    return;
  }
  // Shell assets: cache-first, fall back to network.
  e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request)));
});
