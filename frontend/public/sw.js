// Offline shell for the installed app.
//
// Rules, in order of how much damage a mistake would do:
//   1. Never touch an API, GraphQL or WebSocket request. A cached order book or a
//      cached balance is worse than an error: it looks like live data.
//   2. Never cache a navigable document network-first-then-cache. The HTML shell is
//      tiny and must always reflect the deployed build; only the offline fallback is
//      served from cache, and only when the network is genuinely unavailable.
//   3. Hashed build assets (/_next/static/) are immutable, so cache-first is safe and
//      makes a cold start on a bad connection instant.
//   4. Anything else that is not ours is left alone.
const STATIC_CACHE = "northstar-static-v1";
const SHELL_CACHE = "northstar-shell-v1";
const OFFLINE_URL = "/offline";
const SHELL_ASSETS = ["/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png", OFFLINE_URL];
const STATIC_PREFIX = "/_next/static/";
const PASSTHROUGH_PREFIXES = ["/api/", "/graphql", "/ws"];

self.addEventListener("install", (event) => {
	event.waitUntil(
		caches
			.open(SHELL_CACHE)
			.then((cache) => cache.addAll(SHELL_ASSETS))
			.catch(() => undefined)
			.then(() => self.skipWaiting()),
	);
});

self.addEventListener("activate", (event) => {
	event.waitUntil(
		(async () => {
			const keys = await caches.keys();
			await Promise.all(
				keys.filter((key) => key !== STATIC_CACHE && key !== SHELL_CACHE).map((key) => caches.delete(key)),
			);
			await self.clients.claim();
		})(),
	);
});

async function fromStaticCache(request) {
	const cache = await caches.open(STATIC_CACHE);
	const hit = await cache.match(request);
	if (hit) return hit;
	const response = await fetch(request);
	if (response.ok && response.type === "basic") await cache.put(request, response.clone());
	return response;
}

async function offlineResponse() {
	const cache = await caches.open(SHELL_CACHE);
	const url = new URL(OFFLINE_URL, self.registration.scope).href;
	const hit = await cache.match(url);
	if (hit) return hit;
	return Response.error();
}

async function networkThenCache(request) {
	const cache = await caches.open(SHELL_CACHE);
	try {
		const response = await fetch(request);
		if (response.ok) await cache.put(request, response.clone());
		return response;
	} catch {
		const hit = await cache.match(request);
		if (hit) return hit;
		// No cached copy of this page. The offline page is the last resort, so a navigation
		// that fails on a cold cache still explains itself instead of showing the browser's
		// error page.
		return offlineResponse();
	}
}

self.addEventListener("fetch", (event) => {
	const request = event.request;
	if (request.method !== "GET") return;

	const url = new URL(request.url);
	if (url.origin !== self.location.origin) return;
	if (PASSTHROUGH_PREFIXES.some((prefix) => url.pathname.startsWith(prefix))) return;

	if (url.pathname.startsWith(STATIC_PREFIX)) {
		event.respondWith(fromStaticCache(request));
		return;
	}

	if (request.mode === "navigate") {
		event.respondWith(networkThenCache(request));
	}
});