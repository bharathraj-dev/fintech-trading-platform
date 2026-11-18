import {
  clearSession,
  getAccessToken,
  getBaseUrl,
  getRefreshToken,
  getSession,
  notifySessionExpired,
  saveSession,
  updateStoredUser,
} from "./session";
import type {
  AgentReply,
  AuthUser,
  Balance,
  Candle,
  Dashboard,
  FundingTransaction,
  Instrument,
  KycStatus,
  LegalPath,
  MarketMessage,
  MarketSnapshot,
  NotificationFeed,
  Order,
  SessionTokens,
  UserProfile,
} from "./types";

/// Hermes does not guarantee `crypto.randomUUID`, and an idempotency key only has to be
/// unique per client, not cryptographically strong.
export function uuid(): string {
  const template = "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx";
  return template.replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === "x" ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}

type RequestOptions = {
  auth?: boolean;
  retry?: boolean;
  idempotencyKey?: string;
  timeoutMs?: number;
};

function headersFor(token?: string, idempotencyKey?: string): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (idempotencyKey) headers["X-Idempotency-Key"] = idempotencyKey;
  return headers;
}

/// One shared refresh, exactly like the web client. Several screens poll at once and a
/// token that expires produces a 401 storm; a second rotation would be treated as a
/// replay and revoke the session family.
let refreshing: Promise<boolean> | null = null;

async function performRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return false;
  try {
    const response = await fetch(`${getBaseUrl()}/api/auth/refresh`, {
      method: "POST",
      headers: headersFor(),
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!response.ok) return false;
    const tokens = (await response.json()) as Partial<SessionTokens>;
    const existing = getSession();
    if (!tokens.access_token || !tokens.refresh_token || !existing) return false;
    await saveSession({
      access_token: tokens.access_token,
      refresh_token: tokens.refresh_token,
      expires_at: tokens.expires_at,
      refresh_expires_at: tokens.refresh_expires_at,
      user: existing.user,
    });
    return true;
  } catch {
    return false;
  }
}

function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    refreshing = performRefresh().finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

async function send(path: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${getBaseUrl()}${path}`, { ...init, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function request(path: string, init: RequestInit = {}, options: RequestOptions = {}): Promise<Response> {
  const { auth = true, retry = true, idempotencyKey, timeoutMs = 20000 } = options;
  const response = await send(
    path,
    {
      ...init,
      headers: {
        ...headersFor(auth ? getAccessToken() : undefined, idempotencyKey),
        ...(init.headers as Record<string, string> | undefined),
      },
    },
    timeoutMs,
  );
  if (response.status !== 401 || !auth || !retry) return response;
  if (!(await refreshSession())) {
    await clearSession();
    notifySessionExpired();
    return response;
  }
  return send(
    path,
    {
      ...init,
      headers: {
        ...headersFor(getAccessToken(), idempotencyKey),
        ...(init.headers as Record<string, string> | undefined),
      },
    },
    timeoutMs,
  );
}

async function detailOf(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as
    | { detail?: unknown }
    | null;
  const detail = body?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: string } | undefined;
    return first?.msg || fallback;
  }
  if (detail && typeof detail === "object") {
    const record = detail as { message?: string; code?: string };
    return record.message || record.code || fallback;
  }
  return fallback;
}

async function getJson<T>(path: string, options?: RequestOptions): Promise<T> {
  const response = await request(path, { method: "GET" }, options);
  if (!response.ok) throw new Error(await detailOf(response, `Request failed (${response.status})`));
  return (await response.json()) as T;
}

async function postJson<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
  const response = await request(
    path,
    { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) },
    options,
  );
  if (!response.ok) throw new Error(await detailOf(response, `Request failed (${response.status})`));
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

type RawOrderRow = {
  id?: string;
  order_id?: string;
  instrument_id: string;
  symbol?: string;
  side: string;
  order_type?: string;
  type?: string;
  quantity: string | number;
  limit_price?: string | number | null;
  executed_quantity?: string | number | null;
  state: string;
  revision?: number | null;
  created_at?: string;
};

function toOrder(row: RawOrderRow): Order {
  return {
    order_id: row.id || row.order_id || "",
    instrument_id: row.instrument_id,
    symbol: row.symbol,
    side: row.side,
    type: row.order_type || row.type || "limit",
    quantity: String(row.quantity),
    limit_price: row.limit_price === null || row.limit_price === undefined ? undefined : String(row.limit_price),
    executed_quantity:
      row.executed_quantity === null || row.executed_quantity === undefined
        ? "0"
        : String(row.executed_quantity),
    state: row.state,
    revision: row.revision ?? 1,
    created_at: row.created_at,
  };
}

export const api = {
  login: async (email: string, password: string): Promise<SessionTokens> => {
    const tokens = await postJson<SessionTokens>(
      "/api/auth/login",
      { email, password },
      { auth: false, retry: false, timeoutMs: 15000 },
    );
    await saveSession(tokens);
    return tokens;
  },

  register: async (username: string, email: string, password: string): Promise<SessionTokens> => {
    const tokens = await postJson<SessionTokens>(
      "/api/auth/register",
      { username, email, password },
      { auth: false, retry: false, timeoutMs: 20000 },
    );
    await saveSession(tokens);
    return tokens;
  },

  logout: async (): Promise<void> => {
    const refreshToken = getRefreshToken();
    try {
      await request(
        "/api/auth/logout",
        {
          method: "POST",
          body: refreshToken ? JSON.stringify({ refresh_token: refreshToken }) : undefined,
        },
        { auth: Boolean(getAccessToken()), retry: false },
      );
    } catch {
      // A phone that lost connectivity still clears its own copy below.
    }
    await clearSession();
  },

  me: async (): Promise<AuthUser | null> => {
    const response = await request("/api/auth/me", { method: "GET" });
    if (!response.ok) return null;
    const user = (await response.json()) as AuthUser;
    await updateStoredUser(user);
    return user;
  },

  instruments: async (): Promise<Instrument[]> => {
    const data = await getJson<{ instruments?: Instrument[] } | Instrument[]>(
      "/api/market/instruments",
      { auth: false },
    );
    return Array.isArray(data) ? data : data.instruments || [];
  },

  candles: async (instrumentId: string, interval = "1m", limit = 120): Promise<Candle[]> => {
    return getJson<Candle[]>(
      `/api/market/candles/${encodeURIComponent(instrumentId)}?interval=${interval}&limit=${limit}`,
      { auth: false },
    );
  },

  orders: async (): Promise<Order[]> => {
    const rows = await getJson<RawOrderRow[]>("/api/orders?limit=50");
    return rows.map(toOrder);
  },

  createOrder: async (order: {
    instrument_id: string;
    side: "buy" | "sell";
    type: "market" | "limit";
    quantity: string;
    limit_price?: string;
  }): Promise<Order> => {
    const row = await postJson<RawOrderRow>("/api/orders", order, { idempotencyKey: uuid() });
    return toOrder(row);
  },

  cancelOrder: async (orderId: string): Promise<void> => {
    await postJson<void>(`/api/orders/${encodeURIComponent(orderId)}/cancel`);
  },

  balances: async (): Promise<Balance[]> => {
    const data = await getJson<{ balances?: Balance[] }>("/api/wallet/balances");
    return data.balances || [];
  },

  fundingHistory: async (): Promise<FundingTransaction[]> => {
    const data = await getJson<{ transactions?: FundingTransaction[] }>("/api/wallet/transactions");
    return data.transactions || [];
  },

  /// The wallet schema requires `idempotency_key` in the body, and the edge also accepts
  /// it as a header. Both are sent: a retry after a timeout must not credit twice.
  deposit: async (asset: string, amount: string): Promise<FundingTransaction> => {
    const idempotencyKey = uuid();
    return postJson<FundingTransaction>(
      "/api/wallet/deposits",
      { asset, amount, idempotency_key: idempotencyKey },
      { idempotencyKey },
    );
  },

  profile: async (): Promise<UserProfile | null> => {
    const response = await request("/api/users/me", { method: "GET" });
    if (!response.ok) return null;
    return (await response.json()) as UserProfile;
  },

  deleteAccount: async (password: string): Promise<void> => {
    const response = await request("/api/users/me", {
      method: "DELETE",
      body: JSON.stringify({ password }),
    });
    if (!response.ok) throw new Error(await detailOf(response, "Could not delete the account"));
    await clearSession();
  },

  notifications: async (limit = 30): Promise<NotificationFeed> => {
    return getJson<NotificationFeed>(`/api/users/me/notifications?limit=${limit}`);
  },

  kycStatus: async (): Promise<KycStatus> => {
    return getJson<KycStatus>("/api/users/me/kyc");
  },

  chat: async (message: string): Promise<AgentReply> => {
    return postJson<AgentReply>("/api/agent/chat", { message }, { timeoutMs: 30000 });
  },

  suggestions: async (): Promise<string[]> => {
    const data = await getJson<{ suggestions?: string[] }>("/api/agent/suggestions", { auth: false });
    return data.suggestions || [];
  },

  dashboard: async (): Promise<Dashboard> => {
    const query = `query MobileDashboard {
      dashboard {
        portfolioValue
        availableCash
        positionsCount
        realizedPnl
        unrealizedPnl
        totalExposure
      }
      positions {
        instrumentId
        symbol
        quantity
        averageEntryPrice
        markPrice
        marketValue
        realizedPnl
        unrealizedPnl
      }
    }`;
    const response = await request("/graphql", {
      method: "POST",
      body: JSON.stringify({ query, variables: {} }),
    });
    if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
    const payload = (await response.json()) as {
      data?: Dashboard;
      errors?: { message?: string }[];
    };
    if (payload.errors?.length) throw new Error(payload.errors[0].message || "Dashboard error");
    if (!payload.data) throw new Error("Dashboard returned no data");
    return payload.data;
  },

  /// Legal documents are served by the same web deployment the stores link to, so the
  /// app never shows a policy that has drifted from the published one.
  legalDocument: async (path: LegalPath): Promise<string> => {
    const response = await send(path, { method: "GET", headers: { Accept: "text/html" } }, 20000);
    if (!response.ok) throw new Error(`Could not load ${path} (${response.status})`);
    const html = await response.text();
    return htmlToText(html);
  },

  /// Market data — the websocket is created lazily when the first subscription happens.
  /// Callers must invoke the returned cleanup function when they unsubscribe.
  getMarketSnapshot: async (instrumentId: string): Promise<MarketSnapshot | null> => {
    const response = await request(`/api/market/snapshot/${encodeURIComponent(instrumentId)}`, { method: "GET" });
    if (!response.ok) return null;
    return (await response.json()) as MarketSnapshot;
  },

  createMarketSocket: (
    onMessage: (msg: MarketMessage) => void,
    onStateChange: (state: "connecting" | "open" | "closed") => void,
    options: { instrumentIds: string[]; depth: number }
  ): () => void => {
    const ws = new WebSocket(`${getBaseUrl().replace(/^http/, "ws")}/ws/market`);
    let closed = false;

    ws.onopen = () => {
      onStateChange("open");
      ws.send(JSON.stringify({ action: "subscribe", instrument_ids: options.instrumentIds, depth: options.depth }));
    };
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        onMessage(msg);
      } catch {
        // Ignore invalid messages
      }
    };
    ws.onclose = () => {
      if (!closed) onStateChange("closed");
    };
    ws.onerror = () => {
      onStateChange("closed");
    };

    return () => {
      closed = true;
      ws.close();
    };
  },
};

/// A tiny HTML-to-text pass: the policy pages are server-rendered semantic markup, so
/// stripping tags and collapsing whitespace yields readable copy without a renderer.
function htmlToText(html: string): string {
  return html
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<\/(p|div|h1|h2|h3|li|section|tr)>/gi, "\n")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/[ \t]+/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}
