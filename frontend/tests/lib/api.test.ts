import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../lib/api";

function jsonResponse(body: unknown, status: number) {
    return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
    } as Response;
}

function unparseableResponse(status: number) {
    return {
        ok: false,
        status,
        json: async () => {
            throw new SyntaxError("Unexpected end of JSON input");
        },
    } as unknown as Response;
}

const ORDER = { instrument_id: "instr-1", side: "BUY", type: "LIMIT", quantity: "1", limit_price: "100" } as const;

/**
 * Regression cover for the error path that used to render "[object Object]".
 * FastAPI returns four different shapes in `detail`; a structured one being
 * passed straight into `new Error()` produced an unreadable message in the UI.
 */
describe("api.createOrder error surfacing", () => {
    beforeEach(() => {
        vi.stubGlobal("fetch", vi.fn());
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it("surfaces the message from a structured detail object", async () => {
        vi.mocked(fetch).mockResolvedValue(
            jsonResponse(
                {
                    detail: {
                        code: "SELF_TRADE_PREVENTED",
                        message: "Order would have matched your own resting order; cancel that order first",
                    },
                },
                409,
            ),
        );

        await expect(api.createOrder(ORDER)).rejects.toThrow(
            "Order would have matched your own resting order; cancel that order first",
        );
    });

    it("falls back to the detail code when a structured detail carries no message", async () => {
        vi.mocked(fetch).mockResolvedValue(jsonResponse({ detail: { code: "INSUFFICIENT_FUNDS" } }, 409));

        await expect(api.createOrder(ORDER)).rejects.toThrow("INSUFFICIENT_FUNDS");
    });

    it("surfaces the first message from a 422 validation array", async () => {
        vi.mocked(fetch).mockResolvedValue(jsonResponse({ detail: [{ msg: "quantity must be positive" }] }, 422));

        await expect(api.createOrder(ORDER)).rejects.toThrow("quantity must be positive");
    });

    it("surfaces a plain string detail unchanged", async () => {
        vi.mocked(fetch).mockResolvedValue(jsonResponse({ detail: "instrument is not tradable" }, 400));

        await expect(api.createOrder(ORDER)).rejects.toThrow("instrument is not tradable");
    });

    it("uses the caller's fallback when the body is not JSON", async () => {
        vi.mocked(fetch).mockResolvedValue(unparseableResponse(502));

        await expect(api.createOrder(ORDER)).rejects.toThrow("Order submission failed");
    });

    it("never produces the string representation of an object", async () => {
        vi.mocked(fetch).mockResolvedValue(jsonResponse({ detail: { code: "X", message: "" } }, 409));

        await expect(api.createOrder(ORDER)).rejects.not.toThrow("[object Object]");
    });
});
