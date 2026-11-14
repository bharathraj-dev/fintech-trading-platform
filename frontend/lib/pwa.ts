const SERVICE_WORKER_URL = "/sw.js";

/// Feature detection is separate from registration so the caller can decide whether
/// this is a browser worth installing as an app, and so the decision is testable
/// without a real service worker.
export function serviceWorkerSupported(): boolean {
	return typeof navigator !== "undefined" && "serviceWorker" in navigator;
}

/// Registers the offline shell. A failure is not fatal and never throws: an install
/// that cannot cache simply behaves like a normal page.
export async function registerServiceWorker(): Promise<ServiceWorkerRegistration | null> {
	if (!serviceWorkerSupported()) return null;
	try {
		return await navigator.serviceWorker.register(SERVICE_WORKER_URL, { scope: "/" });
	} catch {
		return null;
	}
}