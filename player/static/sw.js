// Service worker: makes the app installable to the home screen.
// NETWORK-FIRST so updates appear immediately; the cache is only an offline
// fallback for the app shell. Live data and streams are never touched.
const SHELL = "cloudtv-shell-v2";

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  const p = url.pathname;
  if (p.startsWith("/api/") || p.startsWith("/play/") || p.startsWith("/seg") ||
      p.startsWith("/movie/") || p.startsWith("/episode/") || p === "/livecheck" ||
      p === "/login" || p === "/logout") {
    return; // always live
  }
  e.respondWith(
    fetch(req)
      .then((res) => {
        if (res.ok && res.type === "basic" && !res.redirected) {
          const copy = res.clone();
          caches.open(SHELL).then((c) => c.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
