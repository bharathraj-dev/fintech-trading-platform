import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const { getBalances, graphqlRequest } = vi.hoisted(() => ({
    getBalances: vi.fn(),
    graphqlRequest: vi.fn(),
}));

vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/api", () => ({ api: { getBalances } }));

vi.mock("../../lib/graphql", () => ({ graphqlRequest }));

import PortfolioPage from "../../app/portfolio/page";

const PORTFOLIO = {
    dashboard: {
        portfolioValue: "12500.00",
        realizedPnl: "150.00",
        unrealizedPnl: "-25.00",
    },
    positions: [
        {
            instrumentId: "instrument-1",
            symbol: "BTC-USD",
            quantity: "0.5",
            averageEntryPrice: "10000.00",
            markPrice: "10200.00",
            marketValue: "5100.00",
            realizedPnl: "0.00",
            unrealizedPnl: "100.00",
        },
    ],
};

const BALANCE = { asset: "USD", available: "3200.00", locked: "0.00", total: "3200.00" };

describe("Portfolio page", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        getBalances.mockResolvedValue([BALANCE]);
    });

    it("shows a load-failure state and retries the portfolio fetch", async () => {
        const user = userEvent.setup();
        graphqlRequest.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<PortfolioPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load portfolio.");
        expect(screen.getByText("Portfolio unavailable")).toBeInTheDocument();

        graphqlRequest.mockResolvedValue(PORTFOLIO);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect((await screen.findAllByText("$12500.00")).length).toBeGreaterThan(0);
        expect((await screen.findAllByText("BTC-USD")).length).toBeGreaterThan(0);
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(graphqlRequest).toHaveBeenCalledTimes(2);
    });

    it("names a failed wallet fetch without losing the positions", async () => {
        const user = userEvent.setup();
        graphqlRequest.mockResolvedValue(PORTFOLIO);
        getBalances.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<PortfolioPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load wallet balances.");

        getBalances.mockResolvedValue([BALANCE]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect((await screen.findAllByText("$12500.00")).length).toBeGreaterThan(0);
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
});
