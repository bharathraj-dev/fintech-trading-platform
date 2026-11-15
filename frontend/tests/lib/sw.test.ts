import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/// The service worker is plain JavaScript served from public/, so no type checker or linter
/// reads it. These assertions are the only thing that stops someone quietly removing the
/// offline fallback or, worse, adding the API to the cached paths.
const source = readFileSync(resolve(process.cwd(), "public/sw.js"), "utf8");

describe("service worker", () => {
	it("precaches the offline page", () => {
		expect(source).toContain('const OFFLINE_URL = "/offline"');
		expect(source).toMatch(/SHELL_ASSETS = \[[^\]]*OFFLINE_URL/);
	});

	it("never caches an API, GraphQL or WebSocket request", () => {
		expect(source).toContain('const PASSTHROUGH_PREFIXES = ["/api/", "/graphql", "/ws"]');
		expect(source).toMatch(/if \(PASSTHROUGH_PREFIXES\.some/);
	});

	it("serves the offline page when a navigation has no cached copy", () => {
		expect(source).toContain("return offlineResponse();");
	});

	it("does not cache a navigation that failed validation", () => {
		// Only an ok response is stored: caching a 404 would make the failure permanent.
		expect(source).toMatch(/if \(response\.ok\) await cache\.put\(request, response\.clone\(\)\)/);
	});
});