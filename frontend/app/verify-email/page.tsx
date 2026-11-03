"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";
import { Button } from "../../components/ui/Button";
import { ErrorState } from "../../components/ui/ErrorState";

export default function VerifyEmailPage() {
  const [token, setToken] = useState("");
  const [state, setState] = useState<"idle" | "working" | "done" | "failed">("idle");
  const [message, setMessage] = useState("");
  const autoStarted = useRef(false);

  async function confirm(value: string) {
    setState("working");
    setMessage("");
    try {
      await api.confirmEmailVerification(value.trim());
      setState("done");
    } catch (reason) {
      setState("failed");
      setMessage(reason instanceof Error ? reason.message : "Could not verify this address");
    }
  }

  useEffect(() => {
    const supplied = new URLSearchParams(window.location.search).get("token");
    if (!supplied || autoStarted.current) return;
    autoStarted.current = true;
    setToken(supplied);
    // A link from an email should not need a second click.
    void confirm(supplied);
  }, []);

  return (
    <main className="login">
      <section className="panel login-card">
        <div className="brand">
          Northstar
          <small>simulated markets</small>
        </div>
        <div className="eyebrow">Email confirmation</div>
        <h1>
          {state === "done"
            ? "Address verified"
            : state === "failed"
              ? "That link did not work"
              : "Verify your email"}
        </h1>

        {state === "done" && (
          <>
            <p className="muted">
              Your address is confirmed. Verify again at any time from Account.
            </p>
            <Link className="button" href="/dashboard" style={{ display: "block", marginTop: 12, textAlign: "center" }}>
              Go to the dashboard
            </Link>
          </>
        )}

        {state === "failed" && (
          <>
            <ErrorState message={message} />
            <p className="muted">
              Verification links expire and are replaced whenever a newer one is issued. Ask
              for a fresh link from Account.
            </p>
            <Link className="button secondary" href="/account" style={{ display: "block", marginTop: 12, textAlign: "center" }}>
              Open Account
            </Link>
          </>
        )}

        {(state === "idle" || state === "working") && (
          <form
            className="form-grid"
            onSubmit={(event) => {
              event.preventDefault();
              void confirm(token);
            }}
          >
            <p className="muted">Paste the token from the verification email.</p>
            <label>
              Verification token
              <input
                className="input"
                required
                value={token}
                placeholder="Paste the token"
                onChange={(event) => setToken(event.target.value)}
              />
            </label>
            <Button disabled={state === "working"}>
              {state === "working" ? "Verifying..." : "Verify address"}
            </Button>
          </form>
        )}
      </section>
    </main>
  );
}
