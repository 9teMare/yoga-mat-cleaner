// Service worker: offline app shell. Never caches /api or /ws (always live data).
// One service worker (scope "/") serves all three installable apps: /admin/, /cn/, /oversea/.
const CACHE = "yoga-v2";
const SHELL = [
  "/admin/", "/cn/", "/oversea/",
  "/admin.webmanifest", "/cn.webmanifest", "/oversea.webmanifest",
  "/icons/admin-icon-192.png", "/icons/cn-icon-192.png", "/icons/oversea-icon-192.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function putCache(req, res) {
  if (res && res.ok) {
    const copy = res.clone();
    caches.open(CACHE).then((c) => c.put(req, copy));
  }
  return res;
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api") || url.pathname.startsWith("/ws") || url.pathname.startsWith("/docs")) return;

  // hashed build assets: cache-first
  if (url.pathname.startsWith("/_next/static/") || url.pathname.startsWith("/icons/")) {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => putCache(req, res))));
    return;
  }
  // pages: network-first, fall back to cached shell when offline
  e.respondWith(
    fetch(req)
      .then((res) => putCache(req, res))
      .catch(() =>
        caches.match(req).then((hit) => {
          if (hit) return hit;
          // offline fallback: the shell of whichever app this page belongs to
          const app = ["/cn/", "/oversea/"].find((p) => url.pathname.startsWith(p)) || "/admin/";
          return caches.match(app);
        }),
      ),
  );
});
