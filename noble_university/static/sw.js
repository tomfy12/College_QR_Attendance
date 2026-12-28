const CACHE_NAME = "nu-static-v1";
const OFFLINE_URL = "/offline/";

const PRECACHE_URLS = [
    OFFLINE_URL,
    "/static/css/style.css",
    "/static/js/password_toggle.js",
    "/static/js/welcome_intro.js",
    "/static/js/pwa_register.js",
    "/static/images/Noble-University-Only-Logo.png",
    "/static/images/pwa-icon-192.png",
    "/static/images/pwa-icon-512.png",
    "/static/images/apple-touch-icon.png"
];

self.addEventListener("install", function (event) {
    event.waitUntil(
        caches
            .open(CACHE_NAME)
            .then(function (cache) {
                return cache.addAll(PRECACHE_URLS);
            })
            .then(function () {
                return self.skipWaiting();
            })
    );
});

self.addEventListener("activate", function (event) {
    event.waitUntil(
        caches
            .keys()
            .then(function (keys) {
                return Promise.all(
                    keys
                        .filter(function (key) {
                            return key !== CACHE_NAME;
                        })
                        .map(function (key) {
                            return caches.delete(key);
                        })
                );
            })
            .then(function () {
                return self.clients.claim();
            })
    );
});

self.addEventListener("fetch", function (event) {
    const request = event.request;

    // Never intercept non-GET requests (login, logout, CSRF POSTs, QR scan, forms).
    if (request.method !== "GET") {
        return;
    }

    const url = new URL(request.url);
    if (url.origin !== self.location.origin) {
        return;
    }

    // Never cache page navigations (login, dashboards, attendance, QR, fees, receipts, admin).
    if (request.mode === "navigate") {
        event.respondWith(
            fetch(request, { cache: "no-store" }).catch(function () {
                return caches.match(OFFLINE_URL);
            })
        );
        return;
    }

    // Only cache static design assets under /static/ (never dynamic/authenticated routes or APIs).
    if (!url.pathname.startsWith("/static/")) {
        return;
    }

    event.respondWith(
        caches.match(request).then(function (cachedResponse) {
            if (cachedResponse) {
                return cachedResponse;
            }
            return fetch(request).then(function (networkResponse) {
                const cacheControl = networkResponse.headers.get("Cache-Control") || "";
                const hasSetCookie = networkResponse.headers.has("Set-Cookie");
                if (
                    networkResponse &&
                    networkResponse.status === 200 &&
                    networkResponse.type === "basic" &&
                    !cacheControl.includes("no-store") &&
                    !hasSetCookie
                ) {
                    const responseToCache = networkResponse.clone();
                    caches.open(CACHE_NAME).then(function (cache) {
                        cache.put(request, responseToCache);
                    });
                }
                return networkResponse;
            });
        })
    );
});
