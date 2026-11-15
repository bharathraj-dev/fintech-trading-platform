import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { supportEmail } from "../../lib/support";

describe("supportEmail", () => {
  const originalSupportEmail = process.env.SUPPORT_EMAIL;
  const originalNextPublicEmail = process.env.NEXT_PUBLIC_SUPPORT_EMAIL;

  beforeEach(() => {
    delete process.env.SUPPORT_EMAIL;
    delete process.env.NEXT_PUBLIC_SUPPORT_EMAIL;
  });

  afterEach(() => {
    if (originalSupportEmail !== undefined) {
      process.env.SUPPORT_EMAIL = originalSupportEmail;
    } else {
      delete process.env.SUPPORT_EMAIL;
    }
    if (originalNextPublicEmail !== undefined) {
      process.env.NEXT_PUBLIC_SUPPORT_EMAIL = originalNextPublicEmail;
    } else {
      delete process.env.NEXT_PUBLIC_SUPPORT_EMAIL;
    }
  });

  it("returns null when neither env var is defined", () => {
    expect(supportEmail()).toBeNull();
  });

  it("returns valid email from SUPPORT_EMAIL", () => {
    process.env.SUPPORT_EMAIL = "help@example.com";
    expect(supportEmail()).toBe("help@example.com");
  });

  it("returns valid email from NEXT_PUBLIC_SUPPORT_EMAIL when SUPPORT_EMAIL is absent", () => {
    process.env.NEXT_PUBLIC_SUPPORT_EMAIL = "support@example.com";
    expect(supportEmail()).toBe("support@example.com");
  });

  it("trims whitespace from environment variable", () => {
    process.env.SUPPORT_EMAIL = "   ops@example.com   ";
    expect(supportEmail()).toBe("ops@example.com");
  });

  it("rejects invalid email formats", () => {
    process.env.SUPPORT_EMAIL = "not-an-email";
    expect(supportEmail()).toBeNull();

    process.env.SUPPORT_EMAIL = "missingdomain@";
    expect(supportEmail()).toBeNull();

    process.env.SUPPORT_EMAIL = "@domain.com";
    expect(supportEmail()).toBeNull();
  });
});
