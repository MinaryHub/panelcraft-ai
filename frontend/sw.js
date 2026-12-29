/**
 * Keeps the interface available when the connection drops and makes the app installable.
 * Always asks the network first. Project data (/api, /mcp) is never stored.
 */
const CACHE_NAME = "panelcraft-ai-v0.10.0";
const SHELL = [
  "/",
  "/manifest.json",
  "/styles/app.css",
  "/icons/favicon.ico",
  "/icons/icon.svg",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/icon-maskable.png",
  "/js/api.js",
  "/js/app.js",
  "/js/dom.js",
  "/js/i18n.js",
  "/js/messages.js",
  "/js/photos.js",
  "/js/storage.js",
  "/js/theme.js",
  "/js/ui.js",
  "/js/workspace.js",
  "/js/dialogs/account.js",
  "/js/dialogs/help.js",
  "/js/dialogs/macro.js",
  "/js/dialogs/newProject.js",
  "/js/dialogs/organization.js",
  "/js/dialogs/projects.js",
  "/js/dialogs/settings.js",
  "/js/views/layout.js",
  "/js/views/loads.js",
  "/js/views/plc.js",
  "/js/views/revisions.js",
  "/js/views/schematic.js",
  "/js/views/sizing.js",
  "/js/views/verify.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || !SHELL.includes(url.pathname)) return;
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.put(url.pathname, copy)));
        }
        return response;
      })
      .catch(async () => (await caches.match(url.pathname)) || Response.error()),
  );
});
