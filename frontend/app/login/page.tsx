"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "../../lib/api";
import { trackEvent } from "../../lib/analytics";
import { Button } from "../../components/ui/Button";
import { ErrorState } from "../../components/ui/ErrorState";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);

  // The recovery screens send the reader back here once they succeed.
  useEffect(() => {
    const reason = new URLSearchParams(window.location.search).get("reset");
    if (reason) setNotice("Password updated. Sign in with the new password.");
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setLoading(true);

    try {
      // register() and login() persist the access and refresh tokens themselves, so
      // storing the access token again here would only be a second place to keep in sync.
      if (registering) {
        const u = username.trim() || email.split("@")[0].replace(/[^a-zA-Z0-9_]/g, "_");
        await api.register(u, email, password);
      } else {
        await api.login(email, password);
      }
      // Marks the entry into the console in any recording that is already running. No
      // address or username is sent: the event name is enough to link the replay.
      trackEvent(registering ? "user_signed_up" : "user_signed_in", { method: "password" });
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed. Check your credentials.");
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
        <div className="eyebrow">Secure simulator access</div>
        <h1>{registering ? "Create access" : "Welcome back"}</h1>
        <p className="muted">Enter your credentials to access the Northstar trading platform.</p>

        <form className="form-grid" onSubmit={submit}>
          {registering && (
            <label>
              Username
              <input
                className="input"
                type="text"
                required
                value={username}
                placeholder="e.g. trader_pro"
                onChange={(e) => setUsername(e.target.value)}
              />
            </label>
          )}
          <label>
            Email
            <input
              className="input"
              type="email"
              required
              value={email}
              placeholder="trader@example.com"
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label>
            Password
            <input
              className="input"
              type="password"
              minLength={registering ? 12 : 1}
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {notice && <p className="muted">{notice}</p>}
          {error && <ErrorState message={error} />}
          <Button disabled={loading}>
            {loading ? "Authenticating..." : registering ? "Create Account" : "Sign In"}
          </Button>
          {!registering && (
            <p className="muted">
              <Link href="/forgot-password">Forgot your password?</Link>
            </p>
          )}
        </form>

        <button
          className="button secondary"
          style={{ marginTop: 12, width: "100%" }}
          onClick={() => {
            setRegistering(!registering);
            setError("");
            setNotice("");
          }}
        >
          {registering ? "Already have an account? Sign in" : "Create a simulator account"}
        </button>

        <p className="muted" style={{ marginTop: 16, fontSize: 13 }}>
          Simulated trading only, no real money. By using Northstar you accept the{" "}
          <Link href="/terms">terms of use</Link> and the <Link href="/privacy">privacy policy</Link>.
        </p>
      </section>
    </main>
  );
}
