import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const { graphqlRequest, getInstruments } = vi.hoisted(() => ({
    graphqlRequest: vi.fn(),
    getInstruments: vi.fn(),
}));

vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/graphql", () => ({ graphqlRequest }));

vi.mock("../../lib/api", () => ({ api: { getInstruments } }));

import DashboardPage from "../../app/dashboard/page";

const DASHBOARD = {
    portfolioValue: "12500.00",
    availableCash: "3200.00",
    positionsCount: 2,
    riskStatus: "NORMAL",
    realizedPnl: "150.00",
    unrealizedPnl: "-25.00",
};

const INSTRUMENT = {
    instrument_id: "instrument-1",
    symbol: "BTC-USD",
    base_asset: "BTC",
    quote_asset: "USD",
};

describe("Dashboard page", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        getInstruments.mockResolvedValue([INSTRUMENT]);
    });

    it("shows a load-failure state and retries the portfolio fetch", async () => {
        const user = userEvent.setup();
        graphqlRequest.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<DashboardPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load your portfolio.");
        expect(screen.getByText("Dashboard unavailable")).toBeInTheDocument();

        graphqlRequest.mockResolvedValue({ dashboard: DASHBOARD });
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByText("$12500.00")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(graphqlRequest).toHaveBeenCalledTimes(2);
    });

    it("names a failed market-data fetch and recovers on retry", async () => {
        const user = userEvent.setup();
        graphqlRequest.mockResolvedValue({ dashboard: DASHBOARD });
        getInstruments.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<DashboardPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load your market data.");

        getInstruments.mockResolvedValue([INSTRUMENT]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByText(/1 active trading instruments available/)).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
});
