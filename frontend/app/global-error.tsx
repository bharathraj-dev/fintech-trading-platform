"use client";

import { useEffect } from "react";
import { reportError } from "../lib/errors";

/// Last-resort boundary: this one catches a failure in the root layout itself, which a
/// normal error.tsx cannot, and it has to render its own <html> because the layout that
/// would normally provide one is exactly what failed.
export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    // This one means the root layout itself failed, which for every route is the most
    // severe thing that can report itself.
    void reportError(error, { source: "client", digest: error.digest, tags: { scope: "root-layout" } });
  }, [error]);

  return (
    <html lang="en">
      <body>
        <main className="boundary" role="alert">
          <p className="eyebrow">Northstar</p>
          <h1>The console could not start</h1>
          <p className="muted">
            The application shell failed to render. Reloading usually clears it; if it keeps happening, the deployment
            is misconfigured rather than your account.
          </p>
          {error.digest && <p className="muted">Reference: {error.digest}</p>}
          <button className="button" onClick={reset}>
            Reload
          </button>
        </main>
      </body>
    </html>
  );
}
