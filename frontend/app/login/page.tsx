"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "../../lib/api";
import { storeToken } from "../../lib/auth";
import { Button } from "../../components/ui/Button";
import { ErrorState } from "../../components/ui/ErrorState";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setLoading(true);

    try {
      if (registering) {
        const u = username.trim() || email.split("@")[0].replace(/[^a-zA-Z0-9_]/g, "_");
        const res = await api.register(u, email, password);
        storeToken(res.access_token);
        router.push("/dashboard");
      } else {
        const res = await api.login(email, password);
        storeToken(res.access_token);
        router.push("/dashboard");
      }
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
              minLength={8}
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && <ErrorState message={error} />}
          <Button disabled={loading}>
            {loading ? "Authenticating..." : registering ? "Create Account" : "Sign In"}
          </Button>
        </form>

        <button
          className="button secondary"
          style={{ marginTop: 12, width: "100%" }}
          onClick={() => {
            setRegistering(!registering);
            setError("");
          }}
        >
          {registering ? "Already have an account? Sign in" : "Create a simulator account"}
        </button>
      </section>
    </main>
  );
}
