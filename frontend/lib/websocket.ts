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
  depth?: number;
  reconnectDelayMs?: number;
  maxReconnectAttempts?: number;
  maxReconnectDelayMs?: number;
  staleAfterMs?: number;
};

const STABLE_CONNECTION_MS = 5000;

export function createMarketSocket(
  onMessage: (message: MarketMessage) => void,
  onState: (state: SocketState) => void,
  options: SocketOptions = {}
): () => void {
  if (typeof window === "undefined") {
    onState("unavailable");
    return () => undefined;
  }

  const baseDelay = options.reconnectDelayMs ?? 1000;
  const maxAttempts = options.maxReconnectAttempts ?? 8;
  const maxDelay = options.maxReconnectDelayMs ?? 30000;
  const staleAfter = options.staleAfterMs ?? 45000;
  let attempts = 0;
  let socket: WebSocket | null = null;
  let closedManually = false;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let staleTimer: ReturnType<typeof setInterval> | null = null;
  let openedAt = 0;
  let lastMessageAt = 0;
  // Per-instrument resume cursor. A single subscription can safely ask the server to
  // replay from its last sequence; a multi-instrument one cannot, because the server
  // takes one cursor for every stream and a higher cursor would force a resync.
  let lastSequences = new Map<string, number>();

  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const host = window.location.host || "127.0.0.1:8080";
  const wsUrl = `${protocol}//${host}/ws/market`;

  function clearReconnect(): void {
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function clearStaleWatch(): void {
    if (staleTimer !== null) {
      clearInterval(staleTimer);
      staleTimer = null;
    }
  }

  function scheduleReconnect(): void {
    if (closedManually) return;
    if (attempts >= maxAttempts) {
      onState("unavailable");
      return;
    }
    const exponential = Math.min(baseDelay * 2 ** attempts, maxDelay);
    const jitter = Math.floor(Math.random() * Math.min(1000, Math.max(1, exponential * 0.2)));
    attempts++;
    reconnectTimer = setTimeout(connect, exponential + jitter);
  }

  function subscribe(activeSocket: WebSocket): void {
    if (!options.instrumentIds || options.instrumentIds.length === 0) return;
    const payload: Record<string, unknown> = {
      action: "subscribe",
      instrument_ids: options.instrumentIds,
    };
    if (options.depth !== undefined) {
      payload.depth = options.depth;
    }
    if (options.instrumentIds.length === 1) {
      const sequence = lastSequences.get(options.instrumentIds[0]);
      if (sequence !== undefined) payload.from_sequence = sequence;
    }
    activeSocket.send(JSON.stringify(payload));
  }

  function connect(): void {
    reconnectTimer = null;
    onState("connecting");
    let activeSocket: WebSocket;
    try {
      activeSocket = new WebSocket(wsUrl);
    } catch {
      scheduleReconnect();
      return;
    }
    socket = activeSocket;

    activeSocket.onopen = () => {
      openedAt = Date.now();
      lastMessageAt = Date.now();
      onState("connected");
      subscribe(activeSocket);
      clearStaleWatch();
      staleTimer = setInterval(() => {
        // A half-open socket never fires onclose. Treat a quiet feed as dead and
        // force the close handler, which owns reconnection.
        if (Date.now() - lastMessageAt > staleAfter) activeSocket.close();
      }, Math.min(staleAfter, 15000));
    };

    activeSocket.onmessage = (event) => {
      lastMessageAt = Date.now();
      try {
        const data = JSON.parse(event.data) as MarketMessage;
        if (data.type === "resync_required") {
          lastSequences = new Map();
        } else if (typeof data.sequence === "number" && typeof data.instrument_id === "string") {
          lastSequences.set(data.instrument_id, data.sequence);
        }
        onMessage(data);
      } catch {
        // ignore malformed payloads
      }
    };

    activeSocket.onclose = () => {
      if (socket !== activeSocket) return;
      clearStaleWatch();
      socket = null;
      if (closedManually) return;
      onState("disconnected");
      // Only reset the budget after the connection proved stable; otherwise a server
      // that accepts and immediately closes would cause a tight reconnect loop.
      if (openedAt > 0 && Date.now() - openedAt > STABLE_CONNECTION_MS) attempts = 0;
      scheduleReconnect();
    };

    activeSocket.onerror = () => activeSocket.close();
  }

  connect();

  return () => {
    closedManually = true;
    clearReconnect();
    clearStaleWatch();
    if (socket) {
      socket.close();
      socket = null;
    }
  };
}
