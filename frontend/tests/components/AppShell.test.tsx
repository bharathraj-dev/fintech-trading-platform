import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const { replace, push, getProfile } = vi.hoisted(() => ({
    replace: vi.fn(),
    push: vi.fn(),
    getProfile: vi.fn(),
}));

vi.mock("next/navigation", () => ({
    useRouter: () => ({ replace, push }),
    usePathname: () => "/dashboard",
}));

vi.mock("../../lib/api", () => ({
    api: {
        getProfile,
        logout: vi.fn(),
    },
}));

import { AppShell } from "../../components/AppShell";

describe("AppShell", () => {
    beforeEach(() => {
        window.localStorage.clear();
        vi.clearAllMocks();
        getProfile.mockResolvedValue(null);
    });

    it("sends a visitor with no session to the sign-in page", () => {
        render(
            <AppShell>
                <p>private</p>
            </AppShell>
        );

        expect(replace).toHaveBeenCalledWith("/login");
        // No profile request is fired for a visitor: it would only produce a 401.
        expect(getProfile).not.toHaveBeenCalled();
    });

    it("renders the console when a session exists", () => {
        window.localStorage.setItem("northstar_access_token", "access-token");

        render(
            <AppShell>
                <p>private</p>
            </AppShell>
        );

        expect(replace).not.toHaveBeenCalled();
        expect(screen.getByText("private")).toBeInTheDocument();
        expect(screen.getByRole("link", { name: "Dashboard" })).toBeInTheDocument();
        expect(getProfile).toHaveBeenCalled();
    });
});
