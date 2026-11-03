import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The consent gate is the whole safety property of session replay here: a console full of
 * balances and orders must not be recorded because a module was imported or a page
 * rendered. These tests pin the gate, not PostHog itself.
 */
const { posthogMock } = vi.hoisted(() => ({
    posthogMock: {
        init: vi.fn(),
        capture: vi.fn(),
        opt_out_capturing: vi.fn(),
        opt_in_capturing: vi.fn(),
        reset: vi.fn(),
    },
}));

vi.mock("posthog-js", () => ({ default: posthogMock }));

const CONSENT_KEY = "northstar_analytics_consent";

/// The client reads the project key once at import time, and its "started" flag lives in
/// module scope, so each case gets a fresh copy of the module.
async function loadAnalytics() {
    vi.resetModules();
    return import("../../lib/analytics");
}

describe("analytics consent", () => {
    beforeEach(() => {
        window.localStorage.clear();
        vi.clearAllMocks();
        process.env.NEXT_PUBLIC_POSTHOG_KEY = "phc_test_project_key";
        delete process.env.NEXT_PUBLIC_POSTHOG_HOST;
    });

    it("stays off until consent is granted", async () => {
        const analytics = await loadAnalytics();

        analytics.initAnalytics();

        expect(posthogMock.init).not.toHaveBeenCalled();
        expect(analytics.analyticsConfigured()).toBe(true);
    });

    it("does nothing when the build carries no project key", async () => {
        delete process.env.NEXT_PUBLIC_POSTHOG_KEY;
        const analytics = await loadAnalytics();
        window.localStorage.setItem(CONSENT_KEY, "granted");

        analytics.initAnalytics();

        expect(analytics.analyticsConfigured()).toBe(false);
        expect(posthogMock.init).not.toHaveBeenCalled();
    });

    it("initialises replay with masked inputs and history pageviews once allowed", async () => {
        window.localStorage.setItem(CONSENT_KEY, "granted");
        const analytics = await loadAnalytics();

        analytics.initAnalytics();

        expect(posthogMock.init).toHaveBeenCalledTimes(1);
        const [key, config] = posthogMock.init.mock.calls[0];
        expect(key).toBe("phc_test_project_key");
        expect(config).toMatchObject({
            api_host: "https://us.i.posthog.com",
            capture_pageview: "history_change",
            person_profiles: "identified_only",
            session_recording: { maskAllInputs: true },
        });
    });

    it("redacts token and email query values from recorded requests", async () => {
        window.localStorage.setItem(CONSENT_KEY, "granted");
        const analytics = await loadAnalytics();
        analytics.initAnalytics();
        const [, config] = posthogMock.init.mock.calls[0];

        const request = config.session_recording.maskCapturedNetworkRequestFn({
            name: "/verify-email?token=abc123&email=trader%40example.com&page=2",
        });

        expect(request.name).toBe("/verify-email?token=[redacted]&email=[redacted]&page=2");
    });

    it("redacts action tokens from pageview URLs before they are queued", async () => {
        window.localStorage.setItem(CONSENT_KEY, "granted");
        const analytics = await loadAnalytics();
        analytics.initAnalytics();
        const [, config] = posthogMock.init.mock.calls[0];

        const event = config.before_send({
            event: "$pageview",
            properties: { $current_url: "http://localhost:3000/reset-password?token=abc123&email=a%40b.co" },
        });

        expect(event.properties.$current_url).toBe("http://localhost:3000/reset-password?token=[redacted]&email=[redacted]");
    });

    it("captures no journey events before consent", async () => {
        const analytics = await loadAnalytics();

        analytics.trackEvent("user_signed_in", { method: "password" });

        expect(posthogMock.capture).not.toHaveBeenCalled();
    });

    it("captures journey events after consent", async () => {
        window.localStorage.setItem(CONSENT_KEY, "granted");
        const analytics = await loadAnalytics();
        analytics.initAnalytics();

        analytics.trackEvent("user_signed_in", { method: "password" });

        expect(posthogMock.capture).toHaveBeenCalledWith("user_signed_in", { method: "password" });
    });

    it("drops capture and identifiers when consent is withdrawn", async () => {
        window.localStorage.setItem(CONSENT_KEY, "granted");
        const analytics = await loadAnalytics();
        analytics.initAnalytics();

        analytics.setAnalyticsConsent("denied");

        expect(posthogMock.opt_out_capturing).toHaveBeenCalled();
        expect(posthogMock.reset).toHaveBeenCalled();
        expect(window.localStorage.getItem(CONSENT_KEY)).toBe("denied");
    });

    it("starts recording when a reader grants consent after declining", async () => {
        window.localStorage.setItem(CONSENT_KEY, "denied");
        const analytics = await loadAnalytics();
        analytics.initAnalytics();
        expect(posthogMock.init).not.toHaveBeenCalled();

        analytics.setAnalyticsConsent("granted");

        expect(posthogMock.init).toHaveBeenCalledTimes(1);
        expect(analytics.getAnalyticsConsent()).toBe("granted");
    });
});
