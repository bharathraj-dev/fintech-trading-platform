import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

/**
 * The banner is the only place recording can be turned on by a reader, so its two
 * decisions are pinned: allow starts PostHog, decline starts nothing and is remembered.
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

/// The component's analytics module reads the project key at import time, so each case
/// imports it after the environment is set.
async function renderBanner() {
    vi.resetModules();
    const { AnalyticsConsent } = await import("../../components/AnalyticsConsent");
    render(<AnalyticsConsent />);
}

describe("AnalyticsConsent", () => {
    beforeEach(() => {
        window.localStorage.clear();
        vi.clearAllMocks();
        process.env.NEXT_PUBLIC_POSTHOG_KEY = "phc_test_project_key";
    });

    it("asks first, then starts replay only after the reader allows it", async () => {
        await renderBanner();

        await screen.findByRole("dialog", { name: "Session replay consent" });
        expect(posthogMock.init).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole("button", { name: "Allow recordings" }));

        await waitFor(() => expect(posthogMock.init).toHaveBeenCalledTimes(1));
        expect(screen.queryByRole("dialog")).toBeNull();
        expect(window.localStorage.getItem(CONSENT_KEY)).toBe("granted");
    });

    it("never starts replay when the reader declines, and does not ask again", async () => {
        await renderBanner();
        await screen.findByRole("dialog", { name: "Session replay consent" });

        fireEvent.click(screen.getByRole("button", { name: "No thanks" }));

        await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
        expect(posthogMock.init).not.toHaveBeenCalled();
        expect(window.localStorage.getItem(CONSENT_KEY)).toBe("denied");

        cleanup();
        await renderBanner();
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(screen.queryByRole("dialog")).toBeNull();
        expect(posthogMock.init).not.toHaveBeenCalled();
    });

    it("stays quiet when the build carries no project key", async () => {
        delete process.env.NEXT_PUBLIC_POSTHOG_KEY;

        await renderBanner();

        await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
        expect(posthogMock.init).not.toHaveBeenCalled();
    });
});
