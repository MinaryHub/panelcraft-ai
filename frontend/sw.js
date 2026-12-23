/** PanelCraft AI Service Worker — offline app shell (network-first) for Android/Desktop PWA installs */
const CACHE_NAME = "panelcraft-ai-v0.10.2";
const SHELL_ASSETS = [
  "/",
  "/styles/app.css",
  "/js/app.js",
  "/js/api.js",
  "/js/i18n.js",
  "/js/util.js",
  "/js/files.js",
  "/js/theme-boot.js",
  "/js/components/bomView.js",
  "/js/components/ioPlcView.js",
  "/js/components/layoutView.js",
  "/js/components/loadTable.js",
  "/js/components/revisionView.js",
  "/js/components/schematicView.js",
  "/js/components/verifyView.js",
  "/icons/icon.svg",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/manifest.json",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Never cache API calls, MCP, or cross-origin requests.
  if (
    event.request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/mcp")
  ) {
    return;
  }
  // Network-first: always serve fresh code when online, refresh the cache, fall back offline.
  event.respondWith(
    fetch(event.request)
      .then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(event.request, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(event.request).then((hit) => hit || caches.match("/")))
  );
});
