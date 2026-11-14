import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const {
    replace,
    getProfile,
    getKycStatus,
    getAuthUser,
    updateProfile,
    submitKyc,
    listSessions,
    revokeSession,
} = vi.hoisted(() => ({
    replace: vi.fn(),
    getProfile: vi.fn(),
    getKycStatus: vi.fn(),
    getAuthUser: vi.fn(),
    updateProfile: vi.fn(),
    submitKyc: vi.fn(),
    listSessions: vi.fn(),
    revokeSession: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));

vi.mock("next/link", () => ({
    default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

// The page-level test is about the account form, not the shell's route guard.
vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/api", () => ({
    api: {
        getProfile,
        getKycStatus,
        getAuthUser,
        updateProfile,
        submitKyc,
        deleteAccount: vi.fn(),
        changePassword: vi.fn(),
        requestEmailVerification: vi.fn(),
    },
}));

vi.mock("../../lib/sessions", () => ({ listSessions, revokeSession }));

import AccountPage from "../../app/account/page";

const PROFILE = {
    id: "user-1",
    username: "trader",
    email: "trader@example.com",
    display_name: "Trader One",
    status: "active",
    kyc_status: "verified",
    created_at: "2026-01-01T00:00:00Z",
};

const IDENTITY = {
    id: "user-1",
    username: "trader",
    email: "trader@example.com",
    status: "active",
    email_verified_at: "2026-01-01T00:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
};

const VERIFIED_KYC = { user_id: "user-1", kyc_status: "verified", submission: null };

const UNVERIFIED_KYC = { user_id: "user-1", kyc_status: "unverified", submission: null };

const PENDING_KYC = {
    user_id: "user-1",
    kyc_status: "pending",
    submission: {
        id: "submission-1",
        user_id: "user-1",
        legal_name: "Ada Lovelace",
        country: "GB",
        document_type: "passport",
        document_last4: "4567",
        status: "pending",
        reviewer_note: null,
        submitted_at: "2026-11-11T00:00:00Z",
        reviewed_at: null,
    },
};

async function renderPage(kyc: unknown = VERIFIED_KYC) {
    getKycStatus.mockResolvedValue(kyc);
    render(<AccountPage />);
    await screen.findByDisplayValue("Trader One");
}

async function fillKycForm(dateOfBirth: string) {
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Legal name"), "Ada Lovelace");
    fireEvent.change(screen.getByLabelText("Date of birth"), { target: { value: dateOfBirth } });
    await user.type(screen.getByLabelText("Country (ISO-2)"), "gb");
    await user.type(screen.getByLabelText("Document number"), "P1234567");
    return user;
}

describe("Account / profile page", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        window.localStorage.clear();
        getProfile.mockResolvedValue(PROFILE);
        getKycStatus.mockResolvedValue(VERIFIED_KYC);
        getAuthUser.mockResolvedValue(IDENTITY);
        listSessions.mockResolvedValue([]);
    });

    it("loads the profile into the editable fields", async () => {
        await renderPage();

        expect(screen.getByLabelText("Display name")).toHaveValue("Trader One");
        expect(screen.getByLabelText("Email")).toHaveValue("trader@example.com");
        expect(getProfile).toHaveBeenCalledTimes(1);
    });

    it("shows a load-failure state and recovers when the profile request is retried", async () => {
        const user = userEvent.setup();
        getProfile.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<AccountPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load your profile.");
        expect(screen.getByText("Account unavailable")).toBeInTheDocument();
        expect(getProfile).toHaveBeenCalledTimes(1);

        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByDisplayValue("Trader One")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(getProfile).toHaveBeenCalledTimes(2);
    });

    it("reports a failed KYC load instead of implying there is no submission", async () => {
        getKycStatus.mockRejectedValue(new Error("Service unavailable"));
        render(<AccountPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent(
            "Could not load your verification status.",
        );
        expect(screen.getByText("Account unavailable")).toBeInTheDocument();
        expect(screen.queryByText("No submission on file yet.")).not.toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "Submit for review" })).not.toBeInTheDocument();
    });

    it("blocks an invalid email locally and never calls the API", async () => {
        const user = userEvent.setup();
        await renderPage();

        await user.clear(screen.getByLabelText("Email"));
        await user.type(screen.getByLabelText("Email"), "not-an-email");
        await user.click(screen.getByRole("button", { name: "Save profile" }));

        expect(screen.getByRole("alert")).toHaveTextContent("Enter a valid email address.");
        expect(updateProfile).not.toHaveBeenCalled();
    });

    it("sends only the changed field, trimmed", async () => {
        const user = userEvent.setup();
        updateProfile.mockResolvedValue({ ...PROFILE, display_name: "Ada Lovelace" });
        await renderPage();

        await user.clear(screen.getByLabelText("Display name"));
        await user.type(screen.getByLabelText("Display name"), "  Ada Lovelace  ");
        await user.click(screen.getByRole("button", { name: "Save profile" }));

        await waitFor(() => expect(updateProfile).toHaveBeenCalledWith({ display_name: "Ada Lovelace" }));
        expect(await screen.findByText("Profile updated.")).toBeInTheDocument();
        expect(screen.getByLabelText("Display name")).toHaveValue("Ada Lovelace");
    });

    it("says so when there is nothing to save instead of writing an unchanged profile", async () => {
        const user = userEvent.setup();
        await renderPage();

        await user.click(screen.getByRole("button", { name: "Save profile" }));

        expect(await screen.findByText("No changes to save.")).toBeInTheDocument();
        expect(updateProfile).not.toHaveBeenCalled();
    });

    it("refreshes the auth view after an email change so the verified badge cannot go stale", async () => {
        const user = userEvent.setup();
        updateProfile.mockResolvedValue({ ...PROFILE, email: "ada@new.example" });
        getAuthUser.mockResolvedValue({ ...IDENTITY, email: "ada@new.example", email_verified_at: null });
        await renderPage();

        await user.clear(screen.getByLabelText("Email"));
        await user.type(screen.getByLabelText("Email"), "ada@new.example");
        await user.click(screen.getByRole("button", { name: "Save profile" }));

        await waitFor(() => expect(updateProfile).toHaveBeenCalledWith({ email: "ada@new.example" }));
        expect(getAuthUser).toHaveBeenCalled();
        expect(await screen.findByText(/Verify your new email address/)).toBeInTheDocument();
        expect(screen.getByText("Email unverified")).toBeInTheDocument();
    });

    it("surfaces the service's message when the save is refused", async () => {
        const user = userEvent.setup();
        updateProfile.mockRejectedValue(new Error("Email address is already in use"));
        await renderPage();

        await user.clear(screen.getByLabelText("Email"));
        await user.type(screen.getByLabelText("Email"), "taken@example.com");
        await user.click(screen.getByRole("button", { name: "Save profile" }));

        expect(await screen.findByText("Email address is already in use")).toBeInTheDocument();
    });

    it("rejects an underage KYC application before it reaches the API", async () => {
        const user = userEvent.setup();
        await renderPage(UNVERIFIED_KYC);
        await fillKycForm("2015-01-01");

        await user.click(screen.getByRole("button", { name: "Submit for review" }));

        expect(screen.getByRole("alert")).toHaveTextContent(
            "You must be at least 18 years old to verify your identity.",
        );
        expect(submitKyc).not.toHaveBeenCalled();
    });

    it("normalises a valid KYC application and reloads the status after submitting", async () => {
        submitKyc.mockResolvedValue(PENDING_KYC);
        await renderPage(UNVERIFIED_KYC);
        const user = await fillKycForm("1990-12-10");
        // The page reloads its status after a successful submission.
        getKycStatus.mockResolvedValue(PENDING_KYC);

        await user.click(screen.getByRole("button", { name: "Submit for review" }));

        await waitFor(() =>
            expect(submitKyc).toHaveBeenCalledWith({
                legal_name: "Ada Lovelace",
                date_of_birth: "1990-12-10",
                country: "GB",
                document_type: "passport",
                document_number: "P1234567",
            }),
        );
        expect(await screen.findByText("KYC submitted for review.")).toBeInTheDocument();
        expect(screen.getByText("Status: pending")).toBeInTheDocument();
    });

    it("shows and retries a failed sessions load without hiding the rest of the page", async () => {
        const user = userEvent.setup();
        listSessions.mockRejectedValueOnce(new Error("Service unavailable"));
        await renderPage();

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load your active sessions.");
        expect(screen.getByText("Unavailable")).toBeInTheDocument();
        expect(screen.queryByText("No active sessions.")).not.toBeInTheDocument();
        expect(screen.getByLabelText("Display name")).toHaveValue("Trader One");

        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByText("No active sessions.")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(listSessions).toHaveBeenCalledTimes(2);
    });

    it("revokes another device's session and drops its row", async () => {
        const user = userEvent.setup();
        listSessions.mockResolvedValue([
            {
                id: "session-1",
                user_id: "user-1",
                issued_at: "2026-11-01T00:00:00Z",
                expires_at: "2026-12-01T00:00:00Z",
                revoked_at: null,
                current: false,
            },
        ]);
        revokeSession.mockResolvedValue(undefined);
        await renderPage();

        await user.click(await screen.findByRole("button", { name: "Sign out" }));

        await waitFor(() => expect(revokeSession).toHaveBeenCalledWith("session-1"));
        expect(screen.queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
        expect(screen.getByText("No active sessions.")).toBeInTheDocument();
    });
});
