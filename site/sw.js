// Squelch's helper for the installed app. It keeps one small page to show when there is no connection, and nothing else:
// every page, file and episode still comes straight from the network, so the site is never stale.
var KEEP = "squelch-offline-1";
self.addEventListener("install", function (ev) {
  ev.waitUntil(caches.open(KEEP).then(function (c) { return c.addAll(["/offline.html", "/assets/icon-192.png"]); }));
  self.skipWaiting();
});
self.addEventListener("activate", function (ev) {
  ev.waitUntil(caches.keys().then(function (ks) { return Promise.all(ks.filter(function (k) { return k !== KEEP; }).map(function (k) { return caches.delete(k); })); }).then(function () { return self.clients.claim(); }));
});
self.addEventListener("fetch", function (ev) {
  if (ev.request.mode !== "navigate") return;                      // only whole-page loads are looked at
  ev.respondWith(fetch(ev.request).catch(function () { return caches.match("/offline.html"); }));
});
