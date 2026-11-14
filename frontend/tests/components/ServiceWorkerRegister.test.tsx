import { afterEach, describe, expect, it, vi } from "vitest";
import { render } from "@testing-library/react";

/**
 * A cache-first service worker in development would serve a stale module after every
 * edit, so registration must stay behind the production guard even though the component
 * is mounted unconditionally.
 */
const { registerMock } = vi.hoisted(() => ({
	registerMock: vi.fn().mockResolvedValue({ scope: "/" }),
}));

vi.mock("../../lib/pwa", async () => {
	const actual = await vi.importActual<typeof import("../../lib/pwa")>("../../lib/pwa");
	return { ...actual, registerServiceWorker: registerMock };
});

describe("ServiceWorkerRegister", () => {
	afterEach(() => {
		vi.unstubAllEnvs();
		registerMock.mockClear();
	});

	it("does not register outside a production build", async () => {
		vi.stubEnv("NODE_ENV", "development");
		const { ServiceWorkerRegister } = await import("../../components/ServiceWorkerRegister");

		render(<ServiceWorkerRegister />);

		expect(registerMock).not.toHaveBeenCalled();
	});

	it("registers once in a production build", async () => {
		vi.stubEnv("NODE_ENV", "production");
		const { ServiceWorkerRegister } = await import("../../components/ServiceWorkerRegister");

		render(<ServiceWorkerRegister />);

		expect(registerMock).toHaveBeenCalledTimes(1);
	});
});