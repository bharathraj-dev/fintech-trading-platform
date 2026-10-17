"use client";

const TOKEN_KEY = "northstar_access_token";

export function getToken(): string | undefined {
  if (typeof window === "undefined") return undefined;
  return window.sessionStorage.getItem(TOKEN_KEY) ?? undefined;
}

export function storeToken(token: string): void { window.sessionStorage.setItem(TOKEN_KEY, token); }
export function clearToken(): void { window.sessionStorage.removeItem(TOKEN_KEY); }
export function isAuthenticated(): boolean { return Boolean(getToken()); }