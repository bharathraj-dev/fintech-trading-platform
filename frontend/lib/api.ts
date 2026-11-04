"use client";

import { clearToken, getRefreshToken, getToken, storeSession } from "./auth";
import type {
  AuditEvent,
  AuthUser,
  Balance,
  Candle,
  FundingResult,
  FundingTransaction,
  Instrument,
  KycQueueItem,
  KycStatus,
  KycSubmission,
  MarketSnapshot,
  NotificationFeed,
  Order,
  UserProfile,
  WithdrawalReview,
} from "./types";

// Empty by default: the console is served from the same origin as the API, so a relative
// path follows whatever scheme, host and port the page was loaded from. That is what lets
// the same bundle work over plain HTTP and over the TLS edge without a rebuild, and it
// keeps every call same-origin, so no CORS preflight is involved.
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";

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

/// In flight refresh, shared by every caller. The order pages poll every few seconds
/// and a token that expires produces several 401s at once; without this each one would
/// rotate the token and all but the first would be refused as a replay.
let refreshing: Promise<boolean> | null = null;

async function performRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return false;
  try {
    const response = await fetch(`${API_BASE}/api/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!response.ok) return false;
    storeSession(await response.json());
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

function expireSession(): void {
  clearToken();
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event("northstar:auth-expired"));
  }
}

/// One retry, not a loop: a 401 after a successful refresh is a real refusal (the
/// session was revoked, the account was suspended), and retrying it forever would
/// hammer the auth service.
async function request(path: string, init: RequestInit = {}, allowRetry = true): Promise<Response> {
  const response = await fetch(`${API_BASE}${path}`, init);
  if (response.status !== 401 || !allowRetry) return response;
  if (!(await refreshSession())) {
    expireSession();
    return response;
  }
  // getHeaders() captured the token that just failed, so the retry needs the new one.
  const headers = new Headers(init.headers);
  const activeToken = getToken();
  if (activeToken) headers.set("Authorization", `Bearer ${activeToken}`);
  return fetch(`${API_BASE}${path}`, { ...init, headers });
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
  revision?: number | null;
  replaces_order_id?: string | null;
  created_at?: string;
};

function toOrder(row: RawOrderRow): Order {
  return {
    order_id: row.id || row.order_id || "",
    instrument_id: row.instrument_id,
    side: row.side,
    type: row.order_type || row.type || "limit",
    quantity: String(row.quantity),
    limit_price: row.limit_price ? String(row.limit_price) : undefined,
    executed_quantity: row.executed_quantity ? String(row.executed_quantity) : "0",
    state: row.state,
    revision: row.revision ?? 1,
    replaces_order_id: row.replaces_order_id ?? null,
    created_at: row.created_at,
  };
}

export type AuthTokens = { access_token: string; refresh_token: string; expires_at?: string; refresh_expires_at?: string; user: AuthUser };

export const api = {
  // Auth
  login: async (email: string, password: string): Promise<AuthTokens> => {
    const res = await request(
      "/api/auth/login",
      {
        method: "POST",
        headers: getHeaders(),
        body: JSON.stringify({ email, password }),
      },
      false,
    );
    if (!res.ok) {
      throw new Error(await detailOf(res, "Invalid login credentials"));
    }
    const tokens = await res.json();
    storeSession(tokens);
    return tokens;
  },

  register: async (username: string, email: string, password: string): Promise<AuthTokens> => {
    const res = await request(
      "/api/auth/register",
      {
        method: "POST",
        headers: getHeaders(),
        body: JSON.stringify({ username, email, password }),
      },
      false,
    );
    if (!res.ok) {
      throw new Error(await detailOf(res, "Registration failed"));
    }
    const tokens = await res.json();
    storeSession(tokens);
    return tokens;
  },

  logout: async (): Promise<void> => {
    const refreshToken = getRefreshToken();
    await request(
      "/api/auth/logout",
      {
        method: "POST",
        headers: getHeaders(),
        // Sent because the access token may already be expired; the refresh token is
        // what lets a returning browser revoke the session it is throwing away.
        body: refreshToken ? JSON.stringify({ refresh_token: refreshToken }) : undefined,
      },
      false,
    );
    clearToken();
  },

  /// The auth service's own view of the caller. Needed because /api/users/me is the
  /// trading profile and does not carry email_verified_at.
  getAuthUser: async (): Promise<AuthUser | null> => {
    const res = await request("/api/auth/me", { headers: getHeaders() });
    if (!res.ok) return null;
    return res.json();
  },

  requestPasswordReset: async (email: string): Promise<{ message: string; token?: string | null }> => {
    const res = await request(
      "/api/auth/password-reset/request",
      { method: "POST", headers: getHeaders(), body: JSON.stringify({ email }) },
      false,
    );
    if (!res.ok) throw new Error(await detailOf(res, "Could not start the reset"));
    return res.json();
  },

  confirmPasswordReset: async (token: string, newPassword: string): Promise<void> => {
    const res = await request(
      "/api/auth/password-reset/confirm",
      { method: "POST", headers: getHeaders(), body: JSON.stringify({ token, new_password: newPassword }) },
      false,
    );
    if (!res.ok) throw new Error(await detailOf(res, "Could not reset the password"));
  },

  requestEmailVerification: async (): Promise<{ message: string; token?: string | null }> => {
    const res = await request("/api/auth/email-verification/request", {
      method: "POST",
      headers: getHeaders(),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not send the verification link"));
    return res.json();
  },

  confirmEmailVerification: async (token: string): Promise<void> => {
    const res = await request(
      "/api/auth/email-verification/confirm",
      { method: "POST", headers: getHeaders(), body: JSON.stringify({ token }) },
      false,
    );
    if (!res.ok) throw new Error(await detailOf(res, "Could not verify this address"));
  },

  changePassword: async (currentPassword: string, newPassword: string): Promise<void> => {
    const res = await request("/api/auth/password-change", {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not change the password"));
    // The other devices are signed out now; this one gets a fresh pair.
    storeSession(await res.json());
  },

  // Instruments & Market Data
  getInstruments: async (): Promise<Instrument[]> => {
    const res = await request("/api/market/instruments", { headers: getHeaders() });
    if (!res.ok) return [];
    const data = await res.json();
    return data.instruments || data;
  },

  getMarketSnapshot: async (instrumentId: string): Promise<MarketSnapshot | null> => {
    const res = await request(`/api/market/snapshot/${instrumentId}`, { headers: getHeaders() });
    if (!res.ok) return null;
    return res.json();
  },

  // `interval` is the API's parameter name; sending `timeframe` was silently
  // rejected with a 422 and every caller swallowed it, so charts started empty.
  getCandles: async (instrumentId: string, interval = "1m", limit?: number): Promise<Candle[]> => {
    const query = new URLSearchParams({ interval });
    if (limit) query.set("limit", String(limit));
    const res = await request(`/api/market/candles/${instrumentId}?${query.toString()}`, {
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
    const res = await request("/api/agent/chat", {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ message }),
    });
    if (!res.ok) throw new Error(`Assistant failed with HTTP ${res.status}`);
    return res.json();
  },

  // Orders
  getOrders: async (instrumentId?: string): Promise<Order[]> => {
    const query = instrumentId ? `?${new URLSearchParams({ instrument_id: instrumentId }).toString()}` : "";
    const res = await request(`/api/orders${query}`, { headers: getHeaders() });
    if (!res.ok) return [];
    const orders = await res.json();
    return orders.map(toOrder);
  },

  createOrder: async (order: {
    instrument_id: string;
    side: "BUY" | "SELL" | "buy" | "sell";
    type: "LIMIT" | "MARKET" | "limit" | "market";
    quantity: string;
    limit_price?: string;
  }): Promise<Order> => {
    const res = await request("/api/orders", {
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
    return toOrder(await res.json());
  },

  /// Resize or re-price a resting order. The exchange cannot change an order in place
  /// without losing its queue position, so the service cancels the original and
  /// submits a replacement: the returned order is a new one that points back at it.
  amendOrder: async (
    orderId: string,
    changes: { quantity: string; limit_price?: string },
  ): Promise<Order> => {
    const res = await request(`/api/orders/${orderId}/amend`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ ...changes, correlation_id: crypto.randomUUID() }),
    });
    if (!res.ok) {
      throw new Error(await detailOf(res, "Amend failed"));
    }
    return toOrder(await res.json());
  },

  cancelOrder: async (orderId: string): Promise<void> => {
    const res = await request(`/api/orders/${orderId}/cancel`, {
      method: "POST",
      headers: getHeaders(),
    });
    if (!res.ok) {
      throw new Error(await detailOf(res, "Failed to cancel order"));
    }
  },

  // Balances & Portfolio
  getBalances: async (): Promise<Balance[]> => {
    const res = await request("/api/wallet/balances", { headers: getHeaders() });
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
    const res = await request("/api/wallet/transactions", { headers: getHeaders() });
    if (!res.ok) return [];
    const data = await res.json();
    return data.transactions || [];
  },

  // Account & KYC
  getProfile: async (): Promise<UserProfile | null> => {
    const res = await request("/api/users/me", { headers: getHeaders() });
    if (!res.ok) return null;
    return res.json();
  },

  updateProfile: async (payload: { display_name?: string; email?: string }): Promise<UserProfile> => {
    const res = await request("/api/users/me", {
      method: "PATCH",
      headers: getHeaders(),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not update profile"));
    return res.json();
  },

  deleteAccount: async (password: string): Promise<void> => {
    const res = await request("/api/users/me", {
      method: "DELETE",
      headers: getHeaders(),
      body: JSON.stringify({ password }),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not delete the account"));
    // The session this tab was using is revoked in the same transaction that closes
    // the account, so the stored token is already dead. Clearing it avoids the console
    // retrying a credential that can only ever be rejected.
    clearToken();
  },

  getNotifications: async (params?: {
    limit?: number;
    before?: string;
  }): Promise<NotificationFeed> => {
    const query = new URLSearchParams();
    query.set("limit", String(params?.limit ?? 30));
    if (params?.before) query.set("before", params.before);
    const res = await request(`/api/users/me/notifications?${query.toString()}`, {
      headers: getHeaders(),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load notifications"));
    return res.json();
  },

  getKycStatus: async (): Promise<KycStatus> => {
    const res = await request("/api/users/me/kyc", { headers: getHeaders() });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load KYC status"));
    return res.json();
  },

  submitKyc: async (payload: KycSubmission): Promise<KycStatus> => {
    const res = await request("/api/users/me/kyc", {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not submit KYC"));
    return res.json();
  },

  // Operator surface. Every call below is rejected with 403 ADMIN_REQUIRED for a
  // trader account, so the page guard is convenience, not the control.
  getKycQueue: async (): Promise<KycQueueItem[]> => {
    const res = await request("/api/users/admin/kyc-submissions?status=pending", {
      headers: getHeaders(),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load the KYC queue"));
    return res.json();
  },

  reviewKyc: async (
    userId: string,
    decision: "verified" | "rejected",
    note?: string
  ): Promise<KycStatus> => {
    const res = await request(`/api/users/admin/kyc-submissions/${userId}`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ status: decision, reviewer_note: note || null }),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not record the KYC decision"));
    return res.json();
  },

  getPendingWithdrawals: async (): Promise<WithdrawalReview[]> => {
    const res = await request("/api/wallet/admin/withdrawals?status=pending", {
      headers: getHeaders(),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not load the withdrawal queue"));
    const data = await res.json();
    return data.withdrawals || [];
  },

  approveWithdrawal: async (transactionId: string, note?: string): Promise<FundingResult> => {
    const res = await request(`/api/wallet/admin/withdrawals/${transactionId}/approve`, {
      method: "POST",
      headers: getHeaders(),
      body: JSON.stringify({ note: note || null }),
    });
    if (!res.ok) throw new Error(await detailOf(res, "Could not approve the withdrawal"));
    return res.json();
  },

  rejectWithdrawal: async (transactionId: string, note?: string): Promise<FundingResult> => {
    const res = await request(`/api/wallet/admin/withdrawals/${transactionId}/reject`, {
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
    const res = await request(`/api/users/admin/audit-events?${query.toString()}`, {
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
  const res = await request(path, {
    method: "POST",
    headers: getHeaders(undefined, crypto.randomUUID()),
    body: JSON.stringify({ asset, amount, idempotency_key: crypto.randomUUID() }),
  });
  if (!res.ok) throw new Error(await detailOf(res, "Funding request failed"));
  return res.json();
}
