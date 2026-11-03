"use client";

import Link from "next/link";
import { useEffect } from "react";
import { reportError } from "../lib/errors";

/// Segment error boundary. Without one, a throw anywhere below the root layout unmounts
/// the whole tree and the reader is left with a blank page and no way back - including
/// when the failure is one bad API response in one panel.
///
/// This has to be a client component: the boundary needs `reset`, which only exists on
/// the client. It renders outside AppShell, so the recovery links are the whole
/// navigation.
export default function ErrorBoundary({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    // The digest is what ties this render to a server log line; the message alone is
    // usually enough to tell a failed fetch from a render bug.
    console.error("Console boundary caught an error", { message: error.message, digest: error.digest });
    // The query string is included because a boundary on /reset-password?token=... is a
    // very different failure from one on /markets; the reporter redacts the token.
    void reportError(error, {
      source: "boundary",
      digest: error.digest,
      route: window.location.pathname + window.location.search,
    });
  }, [error]);

  return (
    <main className="boundary" role="alert">
      <p className="eyebrow">Something broke</p>
      <h1>This screen failed to load</h1>
      <p className="muted">
        The console hit an error rendering this page. Nothing was submitted and no order was affected: this happened
        while drawing the screen, not while placing a trade.
      </p>
      {error.digest && <p className="muted">Reference: {error.digest}</p>}
      <div className="stack">
        <button className="button" onClick={reset}>
          Try again
        </button>
        <Link className="button secondary" href="/dashboard">
          Back to dashboard
        </Link>
      </div>
    </main>
  );
}
