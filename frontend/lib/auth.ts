"use client";

const TOKEN_KEY = "northstar_access_token";
const REFRESH_KEY = "northstar_refresh_token";
const REFRESH_EXPIRES_KEY = "northstar_refresh_expires_at";

export type SessionTokens = {
  access_token: string;
  refresh_token: string;
  expires_at?: string;
  refresh_expires_at?: string;
};

/// localStorage rather than sessionStorage: the refresh token is the whole reason a
/// closed browser no longer costs a sign-in, and sessionStorage is wiped when the tab
/// closes. Both values are readable by script, which they already were - the access
/// token was also written to a non-HttpOnly cookie.
export function getToken(): string | undefined {
  if (typeof window === "undefined") return undefined;
  return window.localStorage.getItem(TOKEN_KEY) ?? undefined;
}

export function getRefreshToken(): string | undefined {
  if (typeof window === "undefined") return undefined;
  return window.localStorage.getItem(REFRESH_KEY) ?? undefined;
}

export function getRefreshExpiry(): string | undefined {
  if (typeof window === "undefined") return undefined;
  return window.localStorage.getItem(REFRESH_EXPIRES_KEY) ?? undefined;
}

export function storeSession(tokens: SessionTokens): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_KEY, tokens.access_token);
  window.localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  if (tokens.refresh_expires_at) {
    window.localStorage.setItem(REFRESH_EXPIRES_KEY, tokens.refresh_expires_at);
  }
  document.cookie = `${TOKEN_KEY}=${encodeURIComponent(tokens.access_token)}; path=/; SameSite=Lax`;
}

export function clearToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(REFRESH_KEY);
  window.localStorage.removeItem(REFRESH_EXPIRES_KEY);
  document.cookie = `${TOKEN_KEY}=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT`;
}

export function isAuthenticated(): boolean {
  return Boolean(getToken() || getRefreshToken());
}
