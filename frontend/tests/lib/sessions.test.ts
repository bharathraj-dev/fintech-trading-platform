import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { getAuthUser } = vi.hoisted(() => ({ getAuthUser: vi.fn() }));

vi.mock("../../lib/api", () => ({ api: { getAuthUser } }));

import { listSessions, revokeSession } from "../../lib/sessions";

function jsonResponse(body: unknown, status: number) {
    return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
    } as Response;
}

function authHeader(init: RequestInit | undefined): string | undefined {
    return new Headers(init?.headers).get("Authorization") ?? undefined;
}

describe("session management client", () => {
    beforeEach(() => {
        window.localStorage.clear();
        getAuthUser.mockReset();
        vi.stubGlobal("fetch", vi.fn());
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it("lists sessions with the caller's bearer token", async () => {
        window.localStorage.setItem("northstar_access_token", "access-token");
        vi.mocked(fetch).mockResolvedValueOnce(
            jsonResponse([{ id: "s1", current: true, issued_at: "2026-11-01T00:00:00Z", expires_at: "2026-12-01T00:00:00Z" }], 200),
        );

        const sessions = await listSessions();

        expect(sessions[0].current).toBe(true);
        expect(authHeader(vi.mocked(fetch).mock.calls[0][1])).toBe("Bearer access-token");
    });

    it("refreshes through the REST client once and retries", async () => {
        window.localStorage.setItem("northstar_access_token", "stale-token");
        getAuthUser.mockImplementation(async () => {
            window.localStorage.setItem("northstar_access_token", "fresh-token");
            return { id: "user-1" };
        });
        vi.mocked(fetch)
            .mockResolvedValueOnce(jsonResponse({}, 401))
            .mockResolvedValueOnce(jsonResponse([], 200));

        await listSessions();

        expect(getAuthUser).toHaveBeenCalledTimes(1);
        expect(authHeader(vi.mocked(fetch).mock.calls[1][1])).toBe("Bearer fresh-token");
    });

    it("does not retry when the session cannot be revived", async () => {
        window.localStorage.setItem("northstar_access_token", "stale-token");
        getAuthUser.mockResolvedValue(null);
        vi.mocked(fetch).mockResolvedValueOnce(jsonResponse({}, 401));

        await expect(listSessions()).rejects.toThrow("Your session has ended");
        expect(fetch).toHaveBeenCalledTimes(1);
    });

    it("revokes a session with DELETE and accepts the empty 204 body", async () => {
        window.localStorage.setItem("northstar_access_token", "access-token");
        vi.mocked(fetch).mockResolvedValueOnce({ ok: true, status: 204, json: async () => null } as Response);

        await expect(revokeSession("session-1")).resolves.toBeUndefined();

        const init = vi.mocked(fetch).mock.calls[0][1];
        expect(init?.method).toBe("DELETE");
        expect(String(vi.mocked(fetch).mock.calls[0][0])).toContain("/api/auth/sessions/session-1");
    });
});
