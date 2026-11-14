import { getBaseUrl } from "./session";

export type SocketState = "connecting" | "connected" | "disconnected" | "unavailable";

export type MarketMessage = {
  type?: string;
  instrument_id?: string;
  sequence?: number;
  last_price?: string;
  bid_price?: string;
  ask_price?: string;
  [key: string]: unknown;
};

const STABLE_CONNECTION_MS = 5000;

export function marketSocketUrl(): string {
  const base = getBaseUrl().replace(/^http/, "ws");
  return `${base}/ws/market`;
}

/// Mirrors the web client's behaviour: exponential backoff with jitter, a stale-feed
/// watchdog for handset networks that drop half-open sockets, and a resume cursor so a
/// short gap replays instead of leaving a hole in the chart.
export function createMarketSocket(
  onMessage: (message: MarketMessage) => void,
  onState: (state: SocketState) => void,
  instrumentIds: string[],
): () => void {
  const maxAttempts = 8;
  let attempts = 0;
  let socket: WebSocket | null = null;
  let closedManually = false;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let staleTimer: ReturnType<typeof setInterval> | null = null;
  let openedAt = 0;
  let lastMessageAt = 0;
  let lastSequence: number | undefined;

  function clearTimers(): void {
    if (reconnectTimer) clearTimeout(reconnectTimer);
    if (staleTimer) clearInterval(staleTimer);
    reconnectTimer = null;
    staleTimer = null;
  }

  function scheduleReconnect(): void {
    if (closedManually) return;
    if (attempts >= maxAttempts) {
      onState("unavailable");
      return;
    }
    const delay = Math.min(1000 * 2 ** attempts, 30000);
    const jitter = Math.floor(Math.random() * Math.min(1000, Math.max(1, delay * 0.2)));
    attempts += 1;
    reconnectTimer = setTimeout(connect, delay + jitter);
  }

  function connect(): void {
    reconnectTimer = null;
    onState("connecting");
    let activeSocket: WebSocket;
    try {
      activeSocket = new WebSocket(marketSocketUrl());
    } catch {
      scheduleReconnect();
      return;
    }
    socket = activeSocket;

    activeSocket.onopen = () => {
      openedAt = Date.now();
      lastMessageAt = Date.now();
      onState("connected");
      const payload: Record<string, unknown> = {
        action: "subscribe",
        instrument_ids: instrumentIds,
      };
      if (lastSequence !== undefined) payload.from_sequence = lastSequence;
      activeSocket.send(JSON.stringify(payload));

      if (staleTimer) clearInterval(staleTimer);
      staleTimer = setInterval(() => {
        if (Date.now() - lastMessageAt > 45000) activeSocket.close();
      }, 15000);
    };

    activeSocket.onmessage = (event) => {
      lastMessageAt = Date.now();
      try {
        const data = JSON.parse(String(event.data)) as MarketMessage;
        if (data.type === "resync_required") lastSequence = undefined;
        else if (typeof data.sequence === "number") lastSequence = data.sequence;
        onMessage(data);
      } catch {
        // Ignore a malformed frame rather than tearing down a working feed.
      }
    };

    activeSocket.onclose = () => {
      if (socket !== activeSocket) return;
      clearTimers();
      socket = null;
      if (closedManually) return;
      onState("disconnected");
      if (openedAt > 0 && Date.now() - openedAt > STABLE_CONNECTION_MS) attempts = 0;
      scheduleReconnect();
    };

    activeSocket.onerror = () => activeSocket.close();
  }

  connect();

  return () => {
    closedManually = true;
    clearTimers();
    if (socket) {
      socket.close();
      socket = null;
    }
  };
}
