export type SocketState = "connecting" | "connected" | "disconnected" | "unavailable";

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

type SocketOptions = {
  instrumentIds?: string[];
  reconnectDelayMs?: number;
  maxReconnectAttempts?: number;
};

export function createMarketSocket(
  onMessage: (message: MarketMessage) => void,
  onState: (state: SocketState) => void,
  options: SocketOptions = {}
): () => void {
  if (typeof window === "undefined") {
    onState("unavailable");
    return () => undefined;
  }

  const reconnectDelay = options.reconnectDelayMs ?? 3000;
  const maxAttempts = options.maxReconnectAttempts ?? 5;
  let attempts = 0;
  let socket: WebSocket | null = null;
  let closedManually = false;

  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const host = window.location.host || "127.0.0.1:8080";
  const wsUrl = `${protocol}//${host}/ws/market`;

  function connect() {
    onState("connecting");
    try {
      socket = new WebSocket(wsUrl);
      socket.onopen = () => {
        attempts = 0;
        onState("connected");
        if (options.instrumentIds && options.instrumentIds.length > 0) {
          socket?.send(
            JSON.stringify({
              action: "subscribe",
              instrument_ids: options.instrumentIds,
            })
          );
        }
      };

      socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          onMessage(data);
        } catch {
          // ignore malformed payloads
        }
      };

      socket.onclose = () => {
        if (!closedManually) {
          onState("disconnected");
          if (attempts < maxAttempts) {
            attempts++;
            setTimeout(connect, reconnectDelay);
          } else {
            onState("unavailable");
          }
        }
      };

      socket.onerror = () => {
        socket?.close();
      };
    } catch {
      onState("unavailable");
    }
  }

  connect();

  return () => {
    closedManually = true;
    if (socket) {
      socket.close();
      socket = null;
    }
  };
}
