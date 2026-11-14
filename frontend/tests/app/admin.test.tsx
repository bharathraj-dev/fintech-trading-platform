import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const {
    getProfile,
    getPendingWithdrawals,
    getKycQueue,
    getAuditEvents,
    approveWithdrawal,
    rejectWithdrawal,
    reviewKyc,
} = vi.hoisted(() => ({
    getProfile: vi.fn(),
    getPendingWithdrawals: vi.fn(),
    getKycQueue: vi.fn(),
    getAuditEvents: vi.fn(),
    approveWithdrawal: vi.fn(),
    rejectWithdrawal: vi.fn(),
    reviewKyc: vi.fn(),
}));

vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/api", () => ({
    api: {
        getProfile,
        getPendingWithdrawals,
        getKycQueue,
        getAuditEvents,
        approveWithdrawal,
        rejectWithdrawal,
        reviewKyc,
    },
}));

import AdminPage from "../../app/admin/page";

const KYC_ITEM = {
    id: "kyc-1",
    user_id: "user-1",
    username: "alice",
    email: "alice@example.com",
    user_status: "active",
    legal_name: "Alice Liddell",
    country: "GB",
    document_type: "passport",
    document_last4: "1234",
    status: "pending",
    submitted_at: "2026-01-02T03:04:05Z",
};

describe("Admin KYC queue", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        getProfile.mockResolvedValue({ role: "admin" });
        getPendingWithdrawals.mockResolvedValue([]);
        getAuditEvents.mockResolvedValue([]);
    });

    it("shows a load-failure state and retries the KYC queue without hiding the other cards", async () => {
        const user = userEvent.setup();
        getKycQueue.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<AdminPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load the KYC queue.");
        expect(screen.getByText("Unavailable")).toBeInTheDocument();
        expect(screen.getByText("Withdrawal queue")).toBeInTheDocument();
        expect(screen.getByText("Compliance log")).toBeInTheDocument();

        getKycQueue.mockResolvedValue([KYC_ITEM]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByText("Alice Liddell")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(screen.getByText("1 awaiting review")).toBeInTheDocument();
        expect(getKycQueue).toHaveBeenCalledTimes(2);
    });

    it("recovers the withdrawal queue and compliance log independently", async () => {
        const user = userEvent.setup();
        getKycQueue.mockResolvedValue([]);
        getPendingWithdrawals.mockRejectedValueOnce(new Error("Service unavailable"));
        getAuditEvents.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<AdminPage />);

        expect(await screen.findByText("Could not load the withdrawal queue.")).toBeInTheDocument();
        expect(screen.getByText("Could not load the compliance log.")).toBeInTheDocument();
        expect(screen.getAllByText("Unavailable")).toHaveLength(2);
        expect(screen.getByText("Nothing is waiting. New identity submissions appear here.")).toBeInTheDocument();

        getPendingWithdrawals.mockResolvedValue([
            {
                transaction_id: "txn-1",
                user_id: "user-1",
                username: "bob",
                email: "bob@example.com",
                asset: "USD",
                amount: "2500.00",
                reference: "WD-1",
                status: "pending_review",
                created_at: "2026-01-02T03:04:05Z",
            },
        ]);
        await user.click(screen.getAllByRole("button", { name: "Try again" })[0]);

        expect(await screen.findByText("WD-1")).toBeInTheDocument();
        expect(screen.queryByText("Could not load the withdrawal queue.")).not.toBeInTheDocument();
        expect(screen.getAllByText("Unavailable")).toHaveLength(1);

        getAuditEvents.mockResolvedValue([
            {
                id: "evt-1",
                event_type: "withdrawal.approved",
                actor_user_id: "00000000-0000-0000-0000-000000000001",
                result: "success",
                metadata: { reference: "WD-1" },
                created_at: "2026-01-02T03:05:00Z",
            },
        ]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByText("withdrawal.approved")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(screen.getByText("Newest first")).toBeInTheDocument();
    });
});
