import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const { getNotifications } = vi.hoisted(() => ({ getNotifications: vi.fn() }));

vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/api", () => ({ api: { getNotifications } }));

import NotificationsPage from "../../app/notifications/page";

const NOTIFICATION = {
    id: "notification-1",
    event_type: "deposit.confirmed",
    title: "Deposit confirmed",
    message: "Your deposit of 100.00 USD was credited.",
    result: "success",
    resource_type: "funding",
    resource_id: "transaction-1",
    created_at: "2026-11-11T00:00:00Z",
};

describe("Notifications page", () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it("shows a load-failure state and retries the initial fetch", async () => {
        const user = userEvent.setup();
        getNotifications.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<NotificationsPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Service unavailable");
        expect(screen.getByText("Notifications unavailable")).toBeInTheDocument();
        expect(screen.queryByText(/Nothing yet/)).not.toBeInTheDocument();

        getNotifications.mockResolvedValue({ notifications: [NOTIFICATION], next_before: null });
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByText("Deposit confirmed")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(getNotifications).toHaveBeenCalledTimes(2);
        expect(getNotifications).toHaveBeenLastCalledWith({ limit: 30 });
    });
});
