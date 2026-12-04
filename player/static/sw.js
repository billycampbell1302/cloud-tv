// Service worker: makes the app installable to the home screen.
// Pages always come from the box (never from cache), so updates appear on the
// next open. Static files are network-first with a cache fallback.
const SHELL = "cloudtv-shell-v7";
const LEGACY = "cloudtv-shell-v1";   // the first version cached pages cache-first

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    const hadLegacy = keys.includes(LEGACY);
    await Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k)));
    await self.clients.claim();
    // A device that was running the old cache-first app gets reloaded once
    // into the current one. Normal updates never interrupt what's playing.
    if (hadLegacy) {
      const wins = await self.clients.matchAll({ type: "window" });
      for (const w of wins) { try { await w.navigate(w.url); } catch (err) {} }
    }
  })());
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET" || req.mode === "navigate") return;   // pages: straight to the box
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  const p = url.pathname;
  if (p.startsWith("/api/") || p.startsWith("/play/") || p.startsWith("/seg") ||
      p.startsWith("/movie/") || p.startsWith("/episode/") || p.startsWith("/img") ||
      p === "/livecheck" || p === "/login" || p === "/logout" || p === "/sw.js") {
    return; // always live (images have their own long HTTP cache)
  }
  e.respondWith(
    fetch(req)
      .then((res) => {
        if (res.ok && res.type === "basic") {
          const copy = res.clone();
          caches.open(SHELL).then((c) => c.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
