export type SocketState = "unavailable";

export type MarketMessage = {
    type?: string;
    instrument_id?: string;
    symbol?: string;
    bid_price?: string;
    ask_price?: string;
    last_price?: string;
    sequence?: number;
    [key: string]: unknown;
};

type SocketOptions = { instrumentIds?: string[]; reconnectDelayMs?: number; maxReconnectAttempts?: number };

export function createMarketSocket(_onMessage: (message: MarketMessage) => void, onState: (state: SocketState) => void, _options: SocketOptions = {}): () => void {
    onState("unavailable");
    return () => undefined;
}
