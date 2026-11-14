import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";

const { getAuthUser } = vi.hoisted(() => ({ getAuthUser: vi.fn() }));

vi.mock("../../lib/api", () => ({ api: { getAuthUser } }));

import { graphqlRequest } from "../../lib/graphql";

function jsonResponse(body: unknown, status: number) {
    return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
    } as Response;
}

function authHeader(init: RequestInit | undefined): string | undefined {
    return (init?.headers as Record<string, string> | undefined)?.Authorization;
}

describe("graphqlRequest authentication", () => {
    beforeEach(() => {
        window.localStorage.clear();
        getAuthUser.mockReset();
        vi.stubGlobal("fetch", vi.fn());
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it("uses the REST client's refresh, then retries once with the new token", async () => {
        window.localStorage.setItem("northstar_access_token", "stale-token");
        getAuthUser.mockImplementation(async () => {
            window.localStorage.setItem("northstar_access_token", "fresh-token");
            return { id: "user-1" };
        });
        vi.mocked(fetch)
            .mockResolvedValueOnce(jsonResponse({ detail: { code: "INVALID_TOKEN" } }, 401))
            .mockResolvedValueOnce(jsonResponse({ data: { dashboard: { positionsCount: 2 } } }, 200));

        const data = await graphqlRequest("{ dashboard { positionsCount } }");

        expect(data).toEqual({ dashboard: { positionsCount: 2 } });
        expect(getAuthUser).toHaveBeenCalledTimes(1);
        expect(authHeader(vi.mocked(fetch).mock.calls[0][1])).toBe("Bearer stale-token");
        expect(authHeader(vi.mocked(fetch).mock.calls[1][1])).toBe("Bearer fresh-token");
    });

    it("reports the 401 when the session cannot be revived", async () => {
        window.localStorage.setItem("northstar_access_token", "stale-token");
        getAuthUser.mockResolvedValue(null);
        vi.mocked(fetch).mockResolvedValueOnce(jsonResponse({}, 401));

        await expect(graphqlRequest("{ dashboard { positionsCount } }")).rejects.toThrow(
            "GraphQL request failed with HTTP 401",
        );
        expect(fetch).toHaveBeenCalledTimes(1);
    });

    it("does not try to refresh a caller-supplied token", async () => {
        vi.mocked(fetch).mockResolvedValueOnce(jsonResponse({}, 401));

        await expect(graphqlRequest("{ dashboard { positionsCount } }", {}, "explicit")).rejects.toThrow(
            "GraphQL request failed with HTTP 401",
        );
        expect(getAuthUser).not.toHaveBeenCalled();
    });
});
