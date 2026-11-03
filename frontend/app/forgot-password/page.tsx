"use client";

import { useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";
import { Button } from "../../components/ui/Button";
import { ErrorState } from "../../components/ui/ErrorState";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [devToken, setDevToken] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const result = await api.requestPasswordReset(email.trim());
      setSent(result.message || "If that address belongs to an account, a reset link is on its way.");
      // Development builds have no mail transport, so the service hands the token back
      // and this link stands in for the email. Production leaves it null.
      setDevToken(result.token ?? null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not start the reset");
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
        <h1>Reset your password</h1>

        {sent ? (
          <>
            <p className="muted">{sent}</p>
            <p className="muted">
              The link is valid for one hour and can be used once. Requesting another one
              cancels the previous link.
            </p>
            {devToken && (
              <p className="muted">
                No mail transport is configured on this deployment, so continue here:{" "}
                <Link href={`/reset-password?token=${encodeURIComponent(devToken)}`}>
                  open the reset page
                </Link>
              </p>
            )}
            <Link className="button secondary" href="/login" style={{ display: "block", marginTop: 12, textAlign: "center" }}>
              Back to sign in
            </Link>
          </>
        ) : (
          <form className="form-grid" onSubmit={submit}>
            <p className="muted">
              Enter the address on your account and we will send a single-use link to set a
              new password.
            </p>
            <label>
              Email
              <input
                className="input"
                type="email"
                required
                value={email}
                placeholder="trader@example.com"
                onChange={(event) => setEmail(event.target.value)}
              />
            </label>
            {error && <ErrorState message={error} />}
            <Button disabled={loading}>{loading ? "Sending..." : "Send reset link"}</Button>
            <p className="muted">
              <Link href="/login">Back to sign in</Link>
            </p>
          </form>
        )}
      </section>
    </main>
  );
}
