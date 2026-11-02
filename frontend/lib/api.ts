import { getToken } from "./auth";
import type {
  AuditEvent,
  AuthUser,
  Balance,
  Candle,
  FundingResult,
  FundingTransaction,
  Instrument,
  KycStatus,
  KycSubmission,
  MarketSnapshot,
  Order,
  UserProfile,
  WithdrawalReview,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8080";

function getHeaders(token?: string, idempotencyKey?: string): HeadersInit {
  const activeToken = token || getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (activeToken) {
    headers["Authorization"] = `Bearer ${activeToken}`;
  }
  if (idempotencyKey) {
    headers["X-Idempotency-Key"] = idempotencyKey;
  }
  return headers;
}

// The order endpoints name a few fields differently from the Order type (id/order_id,
// order_type/type) and send money as either strings or numbers.
type RawOrderRow = {
  id?: string;
  order_id?: string;
  instrument_id: string;
  side: string;
  order_type?: string;
  type?: string;
  quantity: string | number;
  limit_price?: string | number | null;
  executed_quantity?: string | number | null;
  state: string;
  created_at?: string;
};

export const api = {
  // Auth
  login: async (email: string, password: string): Promise<{ access_token: string; user: AuthUser }> => {
    const res = await fetch(`${API_BASE}/api/auth/login`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) {
      throw new Error(await detailOf(res, "Invalid login credentials"));
    }
    return res.json();
  },

  register: async (username: string, email: string, password: string): Promise<{ access_token: string; user: AuthUser }> => {
    const res = await fetch(`${API_BASE}/api/auth/register`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ username, email, password }),
    });
    if (!res.ok) {
      throw new Error(await detailOf(res, "Registration failed"));
    }
    return res.json();
  },

  logout: async (): Promise<void> => {
    await fetch(`${API_BASE}/api/auth/logout`, {
      method: "POST",
      headers: getHeaders(),
    });
  },

  // Instruments & Market Data
  getInstruments: async (): Promise<Instrument[]> => {
    const res = await fetch(`${API_BASE}/api/market/instruments`, {
      headers: getHeaders(),
    });
    if (!res.ok) return [];
    const data = await res.json();
    return data.instruments || data;
  },

  getMarketSnapshot: async (instrumentId: string): Promise<MarketSnapshot | null> => {
    const res = await fetch(`${API_BASE}/api/market/snapshot/${instrumentId}`, {
      headers: getHeaders(),
    });
    if (!res.ok) return null;
    return res.json();
  },

  // `interval` is the API's parameter name; sending `timeframe` was silently
  // rejected with a 422 and every caller swallowed it, so charts started empty.
  getCandles: async (instrumentId: string, interval = "1m", limit?: number): Promise<Candle[]> => {
    const query = new URLSearchParams({ interval });
    if (limit) query.set("limit", String(limit));
    const res = await fetch(`${API_BASE}/api/market/candles/${instrumentId}?${query.toString()}`, {
      headers: getHeaders(),
    });
    if (!res.ok) return [];
    return res.json();
  },

  // Multi-year daily bars backed by the history seeder (~3,900 rows for 15 years).
  getDailyHistory: async (instrumentId: string, limit = 4000): Promise<Candle[]> =>
    api.getCandles(instrumentId, "1d", limit),

  // Platform assistant. Server decides whether a model or the local engine answers.
  chatAgent: async (
    message: string
  ): Promise<{ answer: string; provider: string; intent: string; tools: string[]; suggestions: string[] }> => {
    const res = await fetch(`${API_BASE}/api/agent/chat`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ message }),
    });
    if (!res.ok) throw new Error(`Assistant failed with HTTP ${res.status}`);
    return res.json();
  },

  // Orders
  getOrders: async (instrumentId?: string): Promise<Order[]> => {
    const url = new URL(`${API_BASE}/api/orders`);
    if (instrumentId) url.searchParams.set("instrument_id", instrumentId);
    const res = await fetch(url.toString(), {
      headers: getHeaders(),
    });
    if (!res.ok) return [];
    const orders = await res.json();
    return orders.map((o: RawOrderRow) => ({
      order_id: o.id || o.order_id,
      instrument_id: o.instrument_id,
      side: o.side,
      type: o.order_type || o.type,
      quantity: String(o.quantity),
      limit_price: o.limit_price ? String(o.limit_price) : undefined,
      executed_quantity: o.executed_quantity ? String(o.executed_quantity) : "0",
      state: o.state,
      created_at: o.created_at,
    }));
  },

  createOrder: async (order: {
    instrument_id: string;
    side: "BUY" | "SELL" | "buy" | "sell";
    type: "LIMIT" | "MARKET" | "limit" | "market";
    quantity: string;
    limit_price?: string;
  }): Promise<Order> => {
    const res = await fetch(`${API_BASE}/api/orders`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({
        instrument_id: order.instrument_id,
        side: order.side.toLowerCase(),
        type: order.type.toLowerCase(),
        quantity: order.quantity,
        limit_price: order.limit_price,
      }),
    });
    if (!res.ok) {
      throw new Error(await detailOf(res, "Order submission failed"));
    }
    const o = await res.json();
    return {
      order_id: o.id || o.order_id,
      instrument_id: o.instrument_id,
      side: o.side,
      type: o.order_type || o.type,
      quantity: String(o.quantity),
      limit_price: o.limit_price ? String(o.limit_price) : undefined,
      executed_quantity: o.executed_quantity ? String(o.executed_quantity) : "0",
      state: o.state,
      created_at: o.created_at,
    };
  },

  cancelOrder: async (orderId: string): Promise<void> => {
    const res = await fetch(`${API_BASE}/api/orders/${orderId}/cancel`, {
      method: "POST",
      headers: getHeaders(),
    });
    if (!res.ok) {
      throw new Error(await detailOf(res, "Failed to cancel order"));
    }
  },

  // Balances & Portfolio
  getBalances: async (): Promise<Balance[]> => {
    const res = await fetch(`${API_BASE}/api/wallet/balances`, {
      headers: getHeaders(),
    });
    if (!res.ok) return [];
    const data = await res.json();
    return data.balances || [];
  },

  // Funding
  deposit: async (asset: string, amount: string): Promise<FundingResult> => {
    return fund("/api/wallet/deposits", asset, amount);
  },

  withdraw: async (asset: string, amount: string): Promise<FundingResult> => {
    return fund("/api/wallet/withdrawals", asset, amount);
  },

  getFundingHistory: async (): Promise<FundingTransaction[]> => {
    const res = await fetch(`${API_BASE}/api/wallet/transactions`, { headers: getHeaders() });
    if (!res.ok) return [];
    const data = await res.json();
    return data.transactions || [];
  },

  // Account & KYC
  getProfile: async (): Promise<UserProfile | null> => {
    const res = await fetch(`${API_BASE}/api/users/me`, { headers: getHeaders() });
    if (!res.ok) return null;
    return res.json();
  },

  updateProfile: async (payload: { display_name?: string; email?: string }): Promise<UserProfile> => {
    const res = await fetch(`${API_BASE}/api/users/me`, {
      method: "PATCH",
      headers: getHeaders(),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not update profile"));
    return res.json();
  },

  getKycStatus: async (): Promise<KycStatus> => {
    const res = await fetch(`${API_BASE}/api/users/me/kyc`, { headers: getHeaders() });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load KYC status"));
    return res.json();
  },

  submitKyc: async (payload: KycSubmission): Promise<KycStatus> => {
    const res = await fetch(`${API_BASE}/api/users/me/kyc`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not submit KYC"));
    return res.json();
  },

  // Operator surface. Every call below is rejected with 403 ADMIN_REQUIRED for a
  // trader account, so the page guard is convenience, not the control.
  getPendingWithdrawals: async (): Promise<WithdrawalReview[]> => {
    const res = await fetch(`${API_BASE}/api/wallet/admin/withdrawals?status=pending`, {
      headers: getHeaders(),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load the withdrawal queue"));
    const data = await res.json();
    return data.withdrawals || [];
  },

  approveWithdrawal: async (transactionId: string, note?: string): Promise<FundingResult> => {
    const res = await fetch(`${API_BASE}/api/wallet/admin/withdrawals/${transactionId}/approve`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ note: note || null }),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not approve the withdrawal"));
    return res.json();
  },

  rejectWithdrawal: async (transactionId: string, note?: string): Promise<FundingResult> => {
    const res = await fetch(`${API_BASE}/api/wallet/admin/withdrawals/${transactionId}/reject`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ note: note || null }),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not reject the withdrawal"));
    return res.json();
  },

  getAuditEvents: async (params?: { eventType?: string; limit?: number }): Promise<AuditEvent[]> => {
    const query = new URLSearchParams();
    if (params?.eventType) query.set("event_type", params.eventType);
    query.set("limit", String(params?.limit ?? 50));
    const res = await fetch(`${API_BASE}/api/users/admin/audit-events?${query.toString()}`, {
      headers: getHeaders(),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load the audit log"));
    return res.json();
  },
};

/// FastAPI answers simple failures with a string and money-path failures with
/// `{ code, message }`, while validation failures arrive as a list of errors. Passing
/// the object straight to `Error` would render "[object Object]" in the UI.
async function detailOf(res: Response, fallback: string): Promise<string> {
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: string } | undefined;
    return first?.msg || fallback;
  }
  if (detail && typeof detail === "object") return detail.message || detail.code || fallback;
  return fallback;
}

/// Funding endpoints are idempotent per key; a fresh key per submission keeps
/// an accidental double-click from debiting twice.
async function fund(path: string, asset: string, amount: string): Promise<FundingResult> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: getHeaders(undefined, crypto.randomUUID()),
    body: JSON.stringify({ asset, amount, idempotency_key: crypto.randomUUID() }),
  });
  if (!res.ok) throw new Error(await detailOf(res, "Funding request failed"));
  return res.json();
}
