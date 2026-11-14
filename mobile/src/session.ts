import { readItem, removeItem, writeItem } from "./storage";
import type { AuthUser, SessionTokens } from "./types";

const ACCESS_KEY = "northstar_access_token";
const REFRESH_KEY = "northstar_refresh_token";
const EXPIRES_KEY = "northstar_refresh_expires_at";
const USER_KEY = "northstar_auth_user";
const BASE_KEY = "northstar_api_base";

/// A build without EXPO_PUBLIC_API_URL still has to run, because the server address is
/// editable on the sign-in screen. It is a placeholder rather than a guess, so the app
/// can tell the reader to set it instead of failing against an invented host.
export const PLACEHOLDER_BASE_URL = "https://northstar.example";

export const DEFAULT_BASE_URL = process.env.EXPO_PUBLIC_API_URL || PLACEHOLDER_BASE_URL;

export type Session = {
  accessToken: string;
  refreshToken: string;
  refreshExpiresAt?: string;
  user: AuthUser;
};

/// The REST client needs a token synchronously on every call, so the session is
/// hydrated once at boot and then held in module state as well as on disk.
let session: Session | null = null;
let baseUrl = DEFAULT_BASE_URL;
let expiredHandler: (() => void) | null = null;

export function getSession(): Session | null {
  return session;
}

export function getAccessToken(): string | undefined {
  return session?.accessToken;
}

export function getRefreshToken(): string | undefined {
  return session?.refreshToken;
}

export function getBaseUrl(): string {
  return baseUrl;
}

/// True while the app is still pointed at the placeholder, which means the build was not
/// given a deployment to talk to. The sign-in screen uses this to explain the empty
/// server field rather than letting a login fail against a host that does not exist.
export function isPlaceholderBaseUrl(): boolean {
  return baseUrl === PLACEHOLDER_BASE_URL;
}

export function setBaseUrl(value: string): void {
  baseUrl = value.replace(/\/+$/, "");
  void writeItem(BASE_KEY, baseUrl);
}

export function onSessionExpired(handler: (() => void) | null): void {
  expiredHandler = handler;
}

export function notifySessionExpired(): void {
  session = null;
  expiredHandler?.();
}

export async function hydrate(): Promise<Session | null> {
  const storedBase = await readItem(BASE_KEY);
  if (storedBase) baseUrl = storedBase;

  const [access, refresh, expiry, userJson] = await Promise.all([
    readItem(ACCESS_KEY),
    readItem(REFRESH_KEY),
    readItem(EXPIRES_KEY),
    readItem(USER_KEY),
  ]);
  if (!access || !refresh) return null;

  let user: AuthUser | null = null;
  if (userJson) {
    try {
      user = JSON.parse(userJson) as AuthUser;
    } catch {
      user = null;
    }
  }
  session = {
    accessToken: access,
    refreshToken: refresh,
    refreshExpiresAt: expiry ?? undefined,
    user: user ?? { id: "", username: "", email: "", status: "active" },
  };
  return session;
}

export async function saveSession(tokens: SessionTokens): Promise<void> {
  session = {
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
    refreshExpiresAt: tokens.refresh_expires_at,
    user: tokens.user,
  };
  await Promise.all([
    writeItem(ACCESS_KEY, tokens.access_token),
    writeItem(REFRESH_KEY, tokens.refresh_token),
    tokens.refresh_expires_at
      ? writeItem(EXPIRES_KEY, tokens.refresh_expires_at)
      : removeItem(EXPIRES_KEY),
    writeItem(USER_KEY, JSON.stringify(tokens.user)),
  ]);
}

export async function updateStoredUser(user: AuthUser): Promise<void> {
  if (!session) return;
  session = { ...session, user };
  await writeItem(USER_KEY, JSON.stringify(user));
}

export async function clearSession(): Promise<void> {
  session = null;
  await Promise.all([
    removeItem(ACCESS_KEY),
    removeItem(REFRESH_KEY),
    removeItem(EXPIRES_KEY),
    removeItem(USER_KEY),
  ]);
}
