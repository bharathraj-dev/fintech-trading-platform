import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMarketSocket } from "../../lib/websocket";

class MockSocket {
    static instances: MockSocket[] = [];
    url: string;
    sent: string[] = [];
    closed = false;
    onopen: (() => void) | null = null;
    onmessage: ((event: { data: string }) => void) | null = null;
    onclose: (() => void) | null = null;
    onerror: (() => void) | null = null;

    constructor(url: string) {
        this.url = url;
        MockSocket.instances.push(this);
    }

    send(data: string): void {
        this.sent.push(data);
    }

    close(): void {
        if (this.closed) return;
        this.closed = true;
        this.onclose?.();
    }

    open(): void {
        this.onopen?.();
    }

    message(payload: unknown): void {
        this.onmessage?.({ data: JSON.stringify(payload) });
    }
}

describe("createMarketSocket", () => {
    beforeEach(() => {
        MockSocket.instances = [];
        vi.useFakeTimers();
        vi.spyOn(Math, "random").mockReturnValue(0);
        vi.stubGlobal("WebSocket", MockSocket);
    });

    afterEach(() => {
        vi.useRealTimers();
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
    });

    it("subscribes to the requested instruments on open", () => {
        const dispose = createMarketSocket(vi.fn(), vi.fn(), { instrumentIds: ["inst-1"] });
        const socket = MockSocket.instances[0];

        socket.open();

        expect(JSON.parse(socket.sent[0])).toEqual({
            action: "subscribe",
            instrument_ids: ["inst-1"],
        });
        dispose();
    });

    it("resumes from the last sequence after a dropped connection", () => {
        const dispose = createMarketSocket(vi.fn(), vi.fn(), {
            instrumentIds: ["inst-1"],
            reconnectDelayMs: 10,
        });
        const first = MockSocket.instances[0];
        first.open();
        first.message({ type: "tick", instrument_id: "inst-1", sequence: 7 });

        first.close();
        vi.advanceTimersByTime(10);

        expect(MockSocket.instances).toHaveLength(2);
        const second = MockSocket.instances[1];
        second.open();

        expect(JSON.parse(second.sent[0])).toEqual({
            action: "subscribe",
            instrument_ids: ["inst-1"],
            from_sequence: 7,
        });
        dispose();
    });

    it("forgets the cursor when the server asks for a resync", () => {
        const dispose = createMarketSocket(vi.fn(), vi.fn(), {
            instrumentIds: ["inst-1"],
            reconnectDelayMs: 10,
        });
        const first = MockSocket.instances[0];
        first.open();
        first.message({ type: "tick", instrument_id: "inst-1", sequence: 12 });
        first.message({ type: "resync_required", instrument_id: "inst-1" });

        first.close();
        vi.advanceTimersByTime(10);
        MockSocket.instances[1].open();

        expect(JSON.parse(MockSocket.instances[1].sent[0])).not.toHaveProperty("from_sequence");
        dispose();
    });

    it("does not reconnect after disposal", () => {
        const dispose = createMarketSocket(vi.fn(), vi.fn(), {
            instrumentIds: ["inst-1"],
            reconnectDelayMs: 10,
        });
        const socket = MockSocket.instances[0];
        socket.open();

        dispose();
        vi.advanceTimersByTime(100000);

        expect(MockSocket.instances).toHaveLength(1);
    });
});
