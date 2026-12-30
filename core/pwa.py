"""Lets phones install the site like an app. Pages are never cached: they are personal and paid."""
from django.http import HttpResponse, JsonResponse

WORKER = """
const CACHE = "easycrack-v1";
const OFFLINE = "/static/offline.html";
self.addEventListener("install", e => e.waitUntil(
  caches.open(CACHE).then(c => c.add(OFFLINE)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  if (e.request.mode === "navigate")
    e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
"""


def service_worker(request):
    return HttpResponse(WORKER, content_type="application/javascript")


def manifest(request):
    return JsonResponse({
        "name": "EasyCrack", "short_name": "EasyCrack", "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#fffdf6", "theme_color": "#14539a",
        "icons": [{"src": f"/static/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png",
                   "purpose": "any maskable"} for n in (192, 512)],
    }, content_type="application/manifest+json")
