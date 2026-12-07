// Saksi service worker: caches the app shell so it opens without internet.
// API calls always go to the network; offline check-ins are queued by app.js.
const CACHE = "saksi-v2";
const SHELL = [
  "/", "/static/css/app.css", "/static/js/api.js", "/static/js/app.js",
  "/static/i18n/en.json", "/static/icons/icon.svg", "/manifest.webmanifest",
  "/static/mock/worker.json", "/static/mock/shifts.json", "/static/mock/checkin.json",
  "/static/mock/checkout.json", "/static/mock/payslip.json", "/static/mock/case.json", "/static/mock/summary.json", "/static/mock/voice.json",
];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  // Network first so edits show up during the hackathon; cache as fallback.
  e.respondWith(
    fetch(e.request).then((r) => {
      if (r.ok && (url.origin === location.origin || url.host.includes("fonts."))) {
        const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy));
      }
      return r;
    }).catch(() => caches.match(e.request).then((m) => m || caches.match("/")))
  );
});
