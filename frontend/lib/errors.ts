/// Error reporting for the console, with no vendor SDK.
///
/// A boundary that only calls console.error is invisible in production: nobody is
/// watching a browser console, and the server-side equivalent is a line in a container
/// log that scrolls away. This posts a small JSON record to a collector instead, and is
/// deliberately silent when no collector is configured, so a build without one behaves
/// exactly as before.
///
/// Swapping in Sentry later is a change to this file and nothing else: install
/// `@sentry/nextjs`, call `Sentry.captureException` where `deliver` posts, and keep the
/// redaction below, because a report is an outbound copy of user data.
///
/// No "use client" directive: `instrumentation.ts` imports this on the server.

export type ErrorSource = "client" | "server" | "boundary";

export type ErrorContext = {
  source: ErrorSource;
  route?: string;
  digest?: string;
  tags?: Record<string, string>;
};

export type ErrorPayload = {
  message: string;
  stack?: string;
  digest?: string;
  source: ErrorSource;
  route?: string;
  tags?: Record<string, string>;
  at: string;
};

/// Reset and verification links carry their action token in the query string, and the
/// console's own API puts the address there too. A report that kept either would copy a
/// live credential into a third-party log, so both are dropped before anything leaves.
const SECRET_QUERY = /([?&](token|access_token|refresh_token|email)=)[^&]+/gi;

export function redactUrl(value: string): string {
  return value.replace(SECRET_QUERY, "$1[redacted]");
}

/// Server-side code reads the private name first: NEXT_PUBLIC_* is inlined at build
/// time, so a deployment that changes collector without rebuilding would keep posting to
/// the old one.
function collectorUrl(): string {
  const value =
    (typeof process !== "undefined" ? process.env.ERROR_REPORT_URL : undefined) ||
    (typeof process !== "undefined" ? process.env.NEXT_PUBLIC_ERROR_REPORT_URL : undefined) ||
    "";
  return value.trim();
}

export function errorReportingConfigured(): boolean {
  return collectorUrl().length > 0;
}

export function buildErrorPayload(error: unknown, context: ErrorContext): ErrorPayload {
  const message = error instanceof Error ? error.message : String(error);
  return {
    // An Error message can itself contain a URL with a token in it, so the redaction
    // applies to the message as well as to the route.
    message: redactUrl(message),
    stack: error instanceof Error && error.stack ? redactUrl(error.stack) : undefined,
    digest: context.digest,
    source: context.source,
    route: context.route ? redactUrl(context.route) : undefined,
    tags: context.tags,
    at: new Date().toISOString(),
  };
}

export async function reportError(error: unknown, context: ErrorContext): Promise<void> {
  const endpoint = collectorUrl();
  if (!endpoint) return;

  const payload = buildErrorPayload(error, context);
  try {
    await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      // keepalive lets the request finish while the page is being torn down, and
      // omitting credentials keeps a session cookie off a cross-origin collector.
      keepalive: true,
      credentials: "omit",
    });
  } catch {
    // Reporting must never break the page it is reporting about, and a failed report has
    // nowhere better to go than the console.
    console.error("Could not deliver the error report", payload.message);
  }
}
