// Minimal service worker: makes the page installable. Nothing is cached, so settings are always live.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
