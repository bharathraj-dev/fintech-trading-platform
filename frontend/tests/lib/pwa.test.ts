import { afterEach, describe, expect, it, vi } from "vitest";
import { registerServiceWorker, serviceWorkerSupported } from "../../lib/pwa";

/**
 * Installation depends on the service worker being registered, and a registration that
 * throws inside an effect would take the whole dashboard down with it. These cases pin
 * the feature check and the failure mode.
 */
function stubServiceWorker(register: (url: string, options?: unknown) => Promise<unknown>) {
	Object.defineProperty(navigator, "serviceWorker", {
		value: { register },
		configurable: true,
	});
}

describe("serviceWorkerSupported", () => {
	afterEach(() => {
		delete (navigator as { serviceWorker?: unknown }).serviceWorker;
	});

	it("is false in a browser without service worker support", () => {
		expect(serviceWorkerSupported()).toBe(false);
	});

	it("is true once the browser exposes a container", () => {
		stubServiceWorker(() => Promise.resolve({ scope: "/" }));
		expect(serviceWorkerSupported()).toBe(true);
	});
});

describe("registerServiceWorker", () => {
	afterEach(() => {
		delete (navigator as { serviceWorker?: unknown }).serviceWorker;
	});

	it("registers the offline shell at the site root", async () => {
		const register = vi.fn().mockResolvedValue({ scope: "/" });
		stubServiceWorker(register);

		const registration = await registerServiceWorker();

		expect(register).toHaveBeenCalledWith("/sw.js", { scope: "/" });
		expect(registration).toEqual({ scope: "/" });
	});

	it("returns null instead of throwing when the browser has no support", async () => {
		await expect(registerServiceWorker()).resolves.toBeNull();
	});

	it("returns null when the registration is rejected", async () => {
		stubServiceWorker(() => Promise.reject(new Error("install refused")));

		await expect(registerServiceWorker()).resolves.toBeNull();
	});
});