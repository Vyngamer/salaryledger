// Saksi service worker: caches the app shell so it opens without internet.
// API calls always go to the network; offline check-ins are queued by app.js.
const CACHE = "saksi-v61";
const SHELL = [
  "/", "/static/css/app.css", "/static/vendor/leaflet/leaflet.css", "/static/vendor/leaflet/leaflet.js", "/static/js/map.js", "/static/js/api.js", "/static/js/app.js", "/static/js/onboarding.js", "/static/js/team.js", "/static/i18n/bn.json", "/static/i18n/ta.json", "/static/i18n/my.json", "/static/i18n/zh.json",
  "/static/i18n/en.json", "/static/fonts/fonts.css",
  "/static/fonts/Inter-latin-6ab57b.woff2", "/static/fonts/SpaceGrotesk-latin-4ecc7e.woff2",
  "/static/fonts/NotoSansBengali-bengali-e68c87.woff2", "/static/fonts/NotoSansBengali-latin-9b7424.woff2", "/static/fonts/NotoSansTamil-tamil-c02305.woff2", "/static/fonts/NotoSansMyanmar-myanmar-649642.woff2", "/static/fonts/NotoSansSC-subset-24e593.woff2", "/static/icons/icon.svg", "/manifest.webmanifest",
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
  if (url.origin !== location.origin) return; // map tiles (OneMap) go straight to the network
  // Network first so edits show up during the hackathon; cache as fallback.
  e.respondWith(
    fetch(e.request).then((r) => {
      if (r.ok && url.origin === location.origin) {
        const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy));
      }
      return r;
    }).catch(() => caches.match(e.request).then((m) => m || caches.match("/")))
  );
});
// Web push (notify.py): {title, body, url: "/#next/<id>" or "/#claim/<id>", raise_id, kind}.
self.addEventListener("push", (e) => {
  let p = {};
  if (e.data) { try { p = e.data.json(); } catch { p = { body: e.data.text() }; } }
  e.waitUntil(self.registration.showNotification(p.title || "Saksi", {
    body: p.body || "", icon: "/static/icons/icon-192.png", badge: "/static/icons/icon-192.png",
    tag: p.raise_id ? `claim-${p.raise_id}` : undefined, data: { url: p.url || "/" },
  }));
});
// Tap on the notification: bring an open Saksi window forward on that screen, or open one.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/", self.location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (list) => {
    const mine = list.find((c) => new URL(c.url).origin === self.location.origin);
    if (mine) {
      await mine.focus();
      if (mine.navigate) return mine.navigate(url).catch(() => mine.postMessage({ go: url }));
      return mine.postMessage({ go: url });
    }
    return self.clients.openWindow(url);
  }));
});