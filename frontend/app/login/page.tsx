"use client";

import { useState } from "react";
import { Button } from "../../components/ui/Button";
import { ContractNotice } from "../../components/ui/ContractNotice";
import { ErrorState } from "../../components/ui/ErrorState";

export default function LoginPage() {
    const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [registering, setRegistering] = useState(false); const [error, setError] = useState("");
    function submit(event: React.FormEvent) { event.preventDefault(); if (!email || !password) setError("Enter an email and password to validate this form."); else setError("Authentication is unavailable until the auth-service contract is implemented."); }
    return <main className="login"><section className="panel login-card"><div className="brand">Northstar<small>simulated markets</small></div><div className="eyebrow">Secure simulator access</div><h1>{registering ? "Create access" : "Welcome back"}</h1><p className="muted">No authentication request is sent until the auth-service session contract exists.</p><ContractNotice dependency="auth-service login, registration, and session schema" /><form className="form-grid" onSubmit={submit}><label>Email<input className="input" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Password<input className="input" type="password" minLength={8} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>{error && <ErrorState message={error} />}<Button disabled>{registering ? "Register unavailable" : "Sign in unavailable"}</Button></form><button className="button secondary" style={{ marginTop: 12, width: "100%" }} onClick={() => setRegistering(!registering)}>{registering ? "Use existing access" : "Create a simulator account"}</button></section></main>;
}