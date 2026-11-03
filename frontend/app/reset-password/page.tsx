"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";
import { Button } from "../../components/ui/Button";
import { ErrorState } from "../../components/ui/ErrorState";

export default function ResetPasswordPage() {
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [linked, setLinked] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  // Read from the address bar in an effect rather than useSearchParams: the hook would
  // force this page behind a Suspense boundary just to avoid a prerender error.
  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const supplied = query.get("token");
    if (supplied) {
      setToken(supplied);
      setLinked(true);
    }
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (password !== confirmation) {
      setError("The two passwords do not match.");
      return;
    }
    setLoading(true);
    try {
      await api.confirmPasswordReset(token.trim(), password);
      setDone(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not reset the password");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="login">
      <section className="panel login-card">
        <div className="brand">
          Northstar
          <small>simulated markets</small>
        </div>
        <div className="eyebrow">Account recovery</div>
        <h1>{done ? "Password changed" : "Choose a new password"}</h1>

        {done ? (
          <>
            <p className="muted">
              Every other session was signed out when the password changed. Sign in with the
              new password to continue.
            </p>
            <Link className="button secondary" href="/login?reset=1" style={{ display: "block", marginTop: 12, textAlign: "center" }}>
              Sign in
            </Link>
          </>
        ) : (
          <form className="form-grid" onSubmit={submit}>
            <p className="muted">
              {linked
                ? "Setting a new password signs out every other device."
                : "Paste the token from your reset email."}
            </p>
            {!linked && (
              <label>
                Reset token
                <input
                  className="input"
                  required
                  value={token}
                  placeholder="Paste the token"
                  onChange={(event) => setToken(event.target.value)}
                />
              </label>
            )}
            <label>
              New password
              <input
                className="input"
                type="password"
                minLength={12}
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </label>
            <label>
              Confirm new password
              <input
                className="input"
                type="password"
                minLength={12}
                required
                value={confirmation}
                onChange={(event) => setConfirmation(event.target.value)}
              />
            </label>
            <p className="muted">
              At least 12 characters, with upper and lower case, a digit and a symbol.
            </p>
            {error && <ErrorState message={error} />}
            <Button disabled={loading}>{loading ? "Saving..." : "Set new password"}</Button>
            <p className="muted">
              <Link href="/forgot-password">Request a new link</Link>
            </p>
          </form>
        )}
      </section>
    </main>
  );
}
