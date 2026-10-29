import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

/**
 * Frontend unit-test harness.
 *
 * Scope: pure logic (`lib/`) and presentational components. Anything that needs a
 * browser, a live API or the WebSocket belongs in the Playwright layer instead, so
 * that these tests stay fast enough to run on every save.
 */
export default defineConfig({
    plugins: [react()],
    test: {
        environment: "jsdom",
        globals: false,
        setupFiles: ["./tests/setup.ts"],
        include: ["tests/**/*.test.{ts,tsx}"],
        restoreMocks: true,
        coverage: {
            provider: "v8",
            reporter: ["text", "json-summary"],
            include: ["app/**/*.{ts,tsx}", "components/**/*.{ts,tsx}", "lib/**/*.{ts,tsx}"],
            exclude: ["**/*.d.ts"],
        },
    },
});
