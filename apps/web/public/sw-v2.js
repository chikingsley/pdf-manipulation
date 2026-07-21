const SHELL_CACHE = "pdf-workbench-shell-v2";
const SHELL_CACHE_PREFIX = "pdf-workbench-shell-";
const CORE_URLS = [
  "/",
  "/manifest.webmanifest",
  "/icons/icon.svg",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
];

function htmlAssetUrls(html) {
  return [...html.matchAll(/(?:href|src)="(\/assets\/[^"?]+)"/g)].map(
    (match) => match[1]
  );
}

async function installShell() {
  const cache = await caches.open(SHELL_CACHE);
  const indexResponse = await fetch("/", { cache: "reload" });
  if (!indexResponse.ok) {
    throw new Error(
      `Could not cache the application shell (${indexResponse.status})`
    );
  }
  await cache.put("/", indexResponse.clone());
  const assets = htmlAssetUrls(await indexResponse.text());
  await cache.addAll([...CORE_URLS.slice(1), ...assets]);
}

async function cacheFirst(request) {
  const cache = await caches.open(SHELL_CACHE);
  const cached = await cache.match(request);
  if (cached) {
    return cached;
  }
  const response = await fetch(request);
  if (response.ok) {
    await cache.put(request, response.clone());
  }
  return response;
}

async function navigationResponse(request) {
  const cache = await caches.open(SHELL_CACHE);
  try {
    const response = await fetch(request);
    if (response.ok) {
      await cache.put("/", response.clone());
    }
    return response;
  } catch {
    const cached = await cache.match("/");
    if (cached) {
      return cached;
    }
    return new Response("PDF Workbench is not cached on this device.", {
      headers: { "content-type": "text/plain;charset=utf-8" },
      status: 503,
    });
  }
}

function isShellAsset(url) {
  return (
    url.origin === self.location.origin &&
    (CORE_URLS.includes(url.pathname) || url.pathname.startsWith("/assets/"))
  );
}

self.addEventListener("install", (event) => {
  event.waitUntil(installShell().then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter(
              (key) => key.startsWith(SHELL_CACHE_PREFIX) && key !== SHELL_CACHE
            )
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }
  const url = new URL(request.url);
  if (request.mode === "navigate") {
    event.respondWith(navigationResponse(request));
    return;
  }
  if (isShellAsset(url)) {
    event.respondWith(cacheFirst(request));
    return;
  }
  if (
    url.hostname === "cdn.jsdelivr.net" &&
    url.pathname.includes("/onnxruntime-web@")
  ) {
    event.respondWith(cacheFirst(request));
  }
});
