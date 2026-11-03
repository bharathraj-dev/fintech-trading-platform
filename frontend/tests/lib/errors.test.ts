import { afterEach, describe, expect, it, vi } from "vitest";

import { buildErrorPayload, errorReportingConfigured, redactUrl, reportError } from "../../lib/errors";

describe("redactUrl", () => {
  it("removes an action token from a reset link", () => {
    expect(redactUrl("/reset-password?token=supersecret")).toBe("/reset-password?token=[redacted]");
  });

  it("removes every secret parameter while keeping the path", () => {
    const redacted = redactUrl("/verify-email?token=abc&email=trader%40example.com");

    expect(redacted).toBe("/verify-email?token=[redacted]&email=[redacted]");
  });

  it("leaves an ordinary route untouched", () => {
    expect(redactUrl("/markets?symbol=AAPL")).toBe("/markets?symbol=AAPL");
  });
});

describe("buildErrorPayload", () => {
  it("redacts a token that leaked into the error message itself", () => {
    const payload = buildErrorPayload(new Error("failed to load /reset-password?token=leaked"), {
      source: "boundary",
    });

    expect(payload.message).toContain("token=[redacted]");
    expect(payload.message).not.toContain("leaked");
  });

  it("carries the source, digest and redacted route", () => {
    const payload = buildErrorPayload(new Error("boom"), {
      source: "server",
      digest: "1234",
      route: "/account?token=abc",
      tags: { method: "GET" },
    });

    expect(payload.source).toBe("server");
    expect(payload.digest).toBe("1234");
    expect(payload.route).toBe("/account?token=[redacted]");
    expect(payload.tags).toEqual({ method: "GET" });
    expect(payload.at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it("handles a thrown value that is not an Error", () => {
    expect(buildErrorPayload("plain string", { source: "client" }).message).toBe("plain string");
  });
});

describe("reportError", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("does nothing when no collector is configured", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await reportError(new Error("boom"), { source: "client" });

    expect(errorReportingConfigured()).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("posts a redacted payload once a collector is configured", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("NEXT_PUBLIC_ERROR_REPORT_URL", "https://collector.example/errors");

    await reportError(new Error("failed on /orders?token=secret"), { source: "boundary", route: "/orders?token=secret" });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://collector.example/errors");
    expect(init.method).toBe("POST");
    // A session cookie has no business travelling to a collector.
    expect(init.credentials).toBe("omit");
    expect(init.body).not.toContain("secret");
  });

  it("swallows a failed delivery instead of breaking the page", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    vi.stubEnv("NEXT_PUBLIC_ERROR_REPORT_URL", "https://collector.example/errors");

    await expect(reportError(new Error("boom"), { source: "client" })).resolves.toBeUndefined();
  });
});
