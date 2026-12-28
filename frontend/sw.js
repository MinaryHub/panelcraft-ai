/** PanelCraft AI Service Worker for offline shell caching & Android/Desktop PWA installability */
const CACHE_NAME = "panelcraft-ai-v0.10.0";
const SHELL_ASSETS = [
  "/",
  "/styles/app.css",
  "/js/app.js",
  "/js/api.js",
  "/js/dialog.js",
  "/js/html.js",
  "/js/i18n.js",
  "/js/photos.js",
  "/js/ui.js",
  "/js/components/accountView.js",
  "/js/components/bomView.js",
  "/js/components/ioPlcView.js",
  "/js/components/layoutView.js",
  "/js/components/libraryView.js",
  "/js/components/loadTable.js",
  "/js/components/projectDialogs.js",
  "/js/components/revisionView.js",
  "/js/components/schematicView.js",
  "/js/components/verifyView.js",
  "/icons/icon-64.png",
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
  const { pathname } = new URL(event.request.url);
  if (event.request.method !== "GET" || pathname.startsWith("/api/") || pathname === "/mcp") {
    return;
  }
  event.respondWith(
    fetch(event.request).catch(() => caches.match(event.request))
  );
});
