import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

const { getInstruments, getOrders, cancelOrder, amendOrder } = vi.hoisted(() => ({
    getInstruments: vi.fn(),
    getOrders: vi.fn(),
    cancelOrder: vi.fn(),
    amendOrder: vi.fn(),
}));

vi.mock("../../components/AppShell", () => ({
    AppShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../../lib/api", () => ({
    api: { getInstruments, getOrders, cancelOrder, amendOrder },
}));

import OrdersPage from "../../app/orders/page";

const INSTRUMENT = {
    instrument_id: "instrument-1",
    symbol: "BTC-USD",
    base_asset: "BTC",
    quote_asset: "USD",
};

const ORDER = {
    order_id: "order-1",
    instrument_id: "instrument-1",
    symbol: "ETH-USD",
    side: "BUY",
    type: "LIMIT",
    quantity: "2",
    limit_price: "100.00",
    executed_quantity: "0",
    state: "accepted",
};

describe("Orders page", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        getInstruments.mockResolvedValue([INSTRUMENT]);
    });

    it("shows a load-failure state and retries the order fetch", async () => {
        const user = userEvent.setup();
        getOrders.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<OrdersPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load order history.");
        expect(screen.getByText("Orders unavailable")).toBeInTheDocument();

        getOrders.mockResolvedValue([ORDER]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect((await screen.findAllByText("ETH-USD")).length).toBeGreaterThan(0);
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
        expect(getOrders).toHaveBeenCalledTimes(2);
    });

    it("names a failed instrument fetch without losing the order history", async () => {
        const user = userEvent.setup();
        getOrders.mockResolvedValue([ORDER]);
        getInstruments.mockRejectedValueOnce(new Error("Service unavailable"));
        render(<OrdersPage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Could not load instruments.");

        getInstruments.mockResolvedValue([INSTRUMENT]);
        await user.click(screen.getByRole("button", { name: "Try again" }));

        expect(await screen.findByRole("button", { name: "Submit order" })).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
});
