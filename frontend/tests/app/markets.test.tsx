import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const { getInstruments, getCandles, getMarketSnapshot } = vi.hoisted(() => ({
    getInstruments: vi.fn(),
    getCandles: vi.fn(),
    getMarketSnapshot: vi.fn(),
}));

vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/websocket", () => ({
    createMarketSocket: () => () => {},
}));

vi.mock("../../lib/api", () => ({ api: { getInstruments, getCandles, getMarketSnapshot } }));

import MarketsPage from "../../app/markets/page";

const INSTRUMENT = {
    instrument_id: "instrument-1",
    symbol: "BTC-USD",
    base_asset: "BTC",
    quote_asset: "USD",
};

describe("Markets page", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        getCandles.mockResolvedValue([]);
        getMarketSnapshot.mockResolvedValue(null);
    });

    it("shows a load-failure state and retries the instrument fetch", async () => {
        const user = userEvent.setup();
        getInstruments.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<MarketsPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load the instrument board.");
        expect(screen.getByText("Markets unavailable")).toBeInTheDocument();

        getInstruments.mockResolvedValue([INSTRUMENT]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect((await screen.findAllByText("BTC-USD")).length).toBeGreaterThan(0);
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(getInstruments).toHaveBeenCalledTimes(2);
    });
});
