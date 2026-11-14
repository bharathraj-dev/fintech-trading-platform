import { api } from "./api";
import { getToken } from "./auth";

export type AuthSession = {
  id: string;
  user_id: string;
  issued_at: string;
  expires_at: string;
  revoked_at: string | null;
  current: boolean;
};

async function send(path: string, token: string | undefined, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return fetch(path, { ...init, headers });
}

/// Session management lives beside the REST client rather than in it: `api.ts` is a
/// shared file. Refresh is still delegated to `api.getAuthUser`, which owns the single
/// in-flight rotation, so revoking a session cannot race a REST poll into a bad refresh.
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response = await send(path, getToken(), init);
  if (response.status === 401) {
    const refreshed = await api.getAuthUser().catch(() => null);
    if (!refreshed) throw new Error("Your session has ended. Sign in again.");
    response = await send(path, getToken(), init);
  }
  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") message = body.detail;
      else if (body?.detail?.message) message = body.detail.message;
    } catch {
      // keep the status-based message
    }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function listSessions(): Promise<AuthSession[]> {
  return request<AuthSession[]>("/api/auth/sessions");
}

export function revokeSession(sessionId: string): Promise<void> {
  return request<void>(`/api/auth/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
}
