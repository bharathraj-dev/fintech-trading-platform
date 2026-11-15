"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { api } from "../../lib/api";
import { listSessions, revokeSession, type AuthSession } from "../../lib/sessions";
import {
  validateKyc,
  validateProfile,
  type KycErrors,
  type ProfileErrors,
} from "../../lib/profile-validation";
import type { AuthUser, KycStatus, UserProfile } from "../../lib/types";

const DOCUMENT_TYPES = ["passport", "national_id", "drivers_license"] as const;

type DocumentType = (typeof DOCUMENT_TYPES)[number];

type Loaded<T> = { data: T | null; error: Error | null };

async function loadSettled<T>(request: Promise<T>): Promise<Loaded<T>> {
  try {
    return { data: await request, error: null };
  } catch (cause) {
    return { data: null, error: cause instanceof Error ? cause : new Error("Request failed") };
  }
}

const EMPTY_KYC = {
  legal_name: "",
  date_of_birth: "",
  country: "",
  document_type: "passport" as DocumentType,
  document_number: "",
};

export default function AccountPage() {
  const router = useRouter();
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [identity, setIdentity] = useState<AuthUser | null>(null);
  const [kyc, setKyc] = useState<KycStatus | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [form, setForm] = useState(EMPTY_KYC);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [profileErrors, setProfileErrors] = useState<ProfileErrors>({});
  const [kycErrors, setKycErrors] = useState<KycErrors>({});
  const [passwords, setPasswords] = useState({ current: "", next: "", confirmation: "" });
  const [securityBusy, setSecurityBusy] = useState(false);
  const [securityNotice, setSecurityNotice] = useState<string | null>(null);
  const [securityError, setSecurityError] = useState<string | null>(null);
  const [verificationLink, setVerificationLink] = useState<string | null>(null);
  const [sessions, setSessions] = useState<AuthSession[]>([]);
  const [sessionsFailed, setSessionsFailed] = useState(false);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [sessionBusy, setSessionBusy] = useState<string | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [deletionPassword, setDeletionPassword] = useState("");
  const [deletionAcknowledged, setDeletionAcknowledged] = useState(false);
  const [deletionBusy, setDeletionBusy] = useState(false);
  const [deletionError, setDeletionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [profileResult, kycResult, nextIdentity, sessionsResult] = await Promise.all([
      loadSettled(api.getProfile()),
      loadSettled(api.getKycStatus()),
      api.getAuthUser().catch(() => null),
      loadSettled(listSessions()),
    ]);
    if (profileResult.data) {
      setProfile(profileResult.data);
      setDisplayName(profileResult.data.display_name ?? "");
      setEmail(profileResult.data.email);
    }
    if (kycResult.data) setKyc(kycResult.data);
    setIdentity(nextIdentity);
    if (sessionsResult.data) setSessions(sessionsResult.data);
    setSessionsFailed(sessionsResult.error !== null);

    const failed = [
      profileResult.error ? "profile" : null,
      kycResult.error ? "verification status" : null,
    ].filter((part): part is string => part !== null);
    setLoadError(
      failed.length > 0 ? `Could not load your ${failed.join(" or ")}.` : null,
    );
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function retryLoad() {
    setLoading(true);
    await load();
  }

  async function saveProfile() {
    const errors = validateProfile({ display_name: displayName, email });
    setProfileErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      // Only send what changed. Writing the same email back is harmless server-side,
      // but an untouched field should not produce an audit entry either.
      const nextName = displayName.trim();
      const nextEmail = email.trim().toLowerCase();
      const payload: { display_name?: string; email?: string } = {};
      if (nextName !== (profile?.display_name ?? "")) payload.display_name = nextName;
      if (nextEmail !== (profile?.email ?? "").toLowerCase()) payload.email = nextEmail;

      if (Object.keys(payload).length === 0) {
        setNotice("No changes to save.");
        return;
      }

      const previousEmail = (profile?.email ?? "").toLowerCase();
      const updated = await api.updateProfile(payload);
      setProfile(updated);
      setDisplayName(updated.display_name ?? "");
      setEmail(updated.email);

      if (updated.email.toLowerCase() !== previousEmail) {
        // The service clears email_verified_at when the address changes. The badge
        // reads the auth view, so refresh it or the page keeps claiming the old
        // address is verified.
        const nextIdentity = await api.getAuthUser().catch(() => null);
        if (nextIdentity) setIdentity(nextIdentity);
        setNotice("Profile updated. Verify your new email address to use it for resets and alerts.");
      } else {
        setNotice("Profile updated.");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update profile");
    } finally {
      setBusy(false);
    }
  }

  async function submitKyc() {
    const errors = validateKyc(form);
    setKycErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const status = await api.submitKyc({
        ...form,
        legal_name: form.legal_name.trim(),
        country: form.country.trim().toUpperCase(),
        document_number: form.document_number.trim(),
      });
      setKyc(status);
      setForm(EMPTY_KYC);
      setKycErrors({});
      setNotice("KYC submitted for review.");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not submit KYC");
    } finally {
      setBusy(false);
    }
  }

  function updateKycField<Field extends keyof typeof form>(field: Field, value: (typeof form)[Field]) {
    setForm((current) => ({ ...current, [field]: value }));
    setKycErrors((current) => ({ ...current, [field]: undefined }));
  }

  async function changePassword() {
    setSecurityError(null);
    setSecurityNotice(null);
    if (passwords.next !== passwords.confirmation) {
      setSecurityError("The two new passwords do not match.");
      return;
    }
    setSecurityBusy(true);
    try {
      // The service signs every other device out and hands this one a fresh pair,
      // which api.changePassword already stored.
      await api.changePassword(passwords.current, passwords.next);
      setPasswords({ current: "", next: "", confirmation: "" });
      setSecurityNotice("Password changed. Other devices were signed out.");
    } catch (cause) {
      setSecurityError(cause instanceof Error ? cause.message : "Could not change the password");
    } finally {
      setSecurityBusy(false);
    }
  }

  async function resendVerification() {
    setSecurityBusy(true);
    setSecurityError(null);
    setSecurityNotice(null);
    try {
      const result = await api.requestEmailVerification();
      setSecurityNotice(result.message);
      // Set only where the deployment exposes action tokens because it has no mailer.
      setVerificationLink(result.token ? `/verify-email?token=${encodeURIComponent(result.token)}` : null);
    } catch (cause) {
      setSecurityError(cause instanceof Error ? cause.message : "Could not send the verification link");
    } finally {
      setSecurityBusy(false);
    }
  }

  async function retrySessions() {
    setSessionsLoading(true);
    try {
      setSessions(await listSessions());
      setSessionsFailed(false);
    } catch {
      setSessionsFailed(true);
    } finally {
      setSessionsLoading(false);
    }
  }

  async function endSession(sessionId: string) {
    setSessionBusy(sessionId);
    setSessionError(null);
    try {
      await revokeSession(sessionId);
      setSessions((current) => current.filter((session) => session.id !== sessionId));
    } catch (cause) {
      setSessionError(cause instanceof Error ? cause.message : "Could not revoke that session");
    } finally {
      setSessionBusy(null);
    }
  }

  async function deleteAccount() {
    setDeletionError(null);
    setDeletionBusy(true);
    try {
      await api.deleteAccount(deletionPassword);
      // The session is revoked server-side in the same transaction, so there is nothing
      // left to sign out of locally; the cleared token sends the browser back to login.
      router.replace("/login");
    } catch (cause) {
      setDeletionError(cause instanceof Error ? cause.message : "Could not delete the account");
      setDeletionBusy(false);
    }
  }

  const kycStatus = kyc?.kyc_status ?? profile?.kyc_status ?? "unverified";
  const canSubmitKyc = kycStatus === "unverified" || kycStatus === "rejected";

  return (
    <AppShell>
      <h1>Account</h1>
      <p className="muted">
        Identity verification unlocks trading when the platform is configured to require it.
        Document numbers are stored masked, never in full.
      </p>

      {loading ? (
        <Loading label="Loading account" />
      ) : loadError ? (
        <Card title="Account unavailable" eyebrow="Could not load">
          <p className="error" role="alert">
            {loadError}
          </p>
          <p className="muted">Nothing was changed. Try again, or sign out and back in.</p>
          <div className="form-row">
            <Button className="secondary" onClick={retryLoad}>
              Try again
            </Button>
          </div>
        </Card>
      ) : (
        <div className="grid">
          <Card title="Profile" eyebrow={profile ? `@${profile.username}` : "Signed in"}>
            <div className="form-grid">
              <label className="form-row">
                <span>Display name</span>
                <input
                  value={displayName}
                  onChange={(event) => {
                    setDisplayName(event.target.value);
                    setProfileErrors((current) => ({ ...current, display_name: undefined }));
                  }}
                  placeholder="Trader name"
                  maxLength={120}
                  disabled={busy}
                />
                {profileErrors.display_name && (
                  <span className="error" role="alert">
                    {profileErrors.display_name}
                  </span>
                )}
              </label>
              <label className="form-row">
                <span>Email</span>
                <input
                  type="email"
                  value={email}
                  onChange={(event) => {
                    setEmail(event.target.value);
                    setProfileErrors((current) => ({ ...current, email: undefined }));
                  }}
                  disabled={busy}
                />
                {profileErrors.email && (
                  <span className="error" role="alert">
                    {profileErrors.email}
                  </span>
                )}
              </label>
            </div>
            <div className="form-row">
              <Button onClick={saveProfile} disabled={busy}>
                Save profile
              </Button>
            </div>
          </Card>

          <Card title="Sign-in security" eyebrow={identity?.email_verified_at ? "Email verified" : "Email unverified"}>
            {identity && (
              <p className="muted">
                {identity.email_verified_at
                  ? "Your address is confirmed. Password resets and alerts go to it."
                  : "Your address has not been confirmed yet. A reset link cannot reach an address nobody has proven they own."}
              </p>
            )}
            {identity && !identity.email_verified_at && (
              <div className="form-row">
                <Button className="secondary" onClick={resendVerification} disabled={securityBusy}>
                  {securityBusy ? "Sending..." : "Send verification link"}
                </Button>
              </div>
            )}
            {verificationLink && (
              // Blocked from session replay: the link carries the verification token.
              <p className="muted ph-no-capture">
                No mail transport is configured here, so continue on the <Link href={verificationLink}>verification page</Link>.
              </p>
            )}

            <div className="form-grid" style={{ marginTop: 18 }}>
              <label className="form-row">
                <span>Current password</span>
                <input
                  type="password"
                  value={passwords.current}
                  onChange={(event) => setPasswords({ ...passwords, current: event.target.value })}
                  disabled={securityBusy}
                />
              </label>
              <label className="form-row">
                <span>New password</span>
                <input
                  type="password"
                  minLength={12}
                  value={passwords.next}
                  onChange={(event) => setPasswords({ ...passwords, next: event.target.value })}
                  disabled={securityBusy}
                />
              </label>
              <label className="form-row">
                <span>Confirm new password</span>
                <input
                  type="password"
                  minLength={12}
                  value={passwords.confirmation}
                  onChange={(event) => setPasswords({ ...passwords, confirmation: event.target.value })}
                  disabled={securityBusy}
                />
              </label>
            </div>
            <div className="form-row">
              <Button
                onClick={changePassword}
                disabled={
                  securityBusy ||
                  !passwords.current ||
                  passwords.next.length < 12 ||
                  passwords.next !== passwords.confirmation
                }
              >
                {securityBusy ? "Saving..." : "Change password"}
              </Button>
            </div>
            {securityNotice && <p className="muted">{securityNotice}</p>}
            {securityError && <p className="error">{securityError}</p>}
            <p className="muted">
              Lost the current password? <Link href="/forgot-password">Reset it by email</Link>.
            </p>
          </Card>

          <Card
            title="Active sessions"
            eyebrow={sessionsFailed ? "Unavailable" : `${sessions.length} signed in`}
          >
            <p className="muted">
              Every device with a live session can trade as you until it expires or is revoked.
              Signing one out also kills its refresh token, so it cannot come back.
            </p>
            {sessionsFailed ? (
              <>
                <p className="error" role="alert">
                  Could not load your active sessions.
                </p>
                <div className="form-row">
                  <Button className="secondary" onClick={retrySessions} disabled={sessionsLoading}>
                    {sessionsLoading ? "Retrying..." : "Try again"}
                  </Button>
                </div>
              </>
            ) : sessions.length === 0 ? (
              <p className="muted">No active sessions.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Started</th>
                      <th>Expires</th>
                      <th>Device</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {sessions.map((session) => (
                      <tr key={session.id}>
                        <td>{new Date(session.issued_at).toLocaleString()}</td>
                        <td>{new Date(session.expires_at).toLocaleString()}</td>
                        <td>{session.current ? "This device" : "Another device"}</td>
                        <td>
                          {session.current ? (
                            <span className="muted">Current</span>
                          ) : (
                            <Button
                              className="secondary"
                              onClick={() => endSession(session.id)}
                              disabled={sessionBusy === session.id}
                            >
                              {sessionBusy === session.id ? "Signing out..." : "Sign out"}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {sessionError && <p className="error">{sessionError}</p>}
          </Card>

          <Card title="Verification" eyebrow={`Status: ${kycStatus}`}>
            {kyc?.submission ? (
              <div className="table-wrap">
                <table>
                  <tbody>
                    <tr>
                      <th>Legal name</th>
                      <td>{kyc.submission.legal_name}</td>
                    </tr>
                    <tr>
                      <th>Country</th>
                      <td>{kyc.submission.country}</td>
                    </tr>
                    <tr>
                      <th>Document</th>
                      <td>
                        {kyc.submission.document_type} ending {kyc.submission.document_last4}
                      </td>
                    </tr>
                    <tr>
                      <th>Review</th>
                      <td>
                        <StatusBadge value={kyc.submission.status} />
                      </td>
                    </tr>
                    {kyc.submission.reviewer_note && (
                      <tr>
                        <th>Reviewer note</th>
                        <td>{kyc.submission.reviewer_note}</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="muted">No submission on file yet.</p>
            )}
          </Card>

          {canSubmitKyc && (
            <Card title="Submit identity documents" eyebrow="KYC">
              <div className="form-grid">
                <label className="form-row">
                  <span>Legal name</span>
                  <input
                    value={form.legal_name}
                    onChange={(event) => updateKycField("legal_name", event.target.value)}
                    placeholder="As printed on the document"
                    disabled={busy}
                  />
                  {kycErrors.legal_name && (
                    <span className="error" role="alert">
                      {kycErrors.legal_name}
                    </span>
                  )}
                </label>
                <label className="form-row">
                  <span>Date of birth</span>
                  <input
                    type="date"
                    value={form.date_of_birth}
                    onChange={(event) => updateKycField("date_of_birth", event.target.value)}
                    disabled={busy}
                  />
                  {kycErrors.date_of_birth && (
                    <span className="error" role="alert">
                      {kycErrors.date_of_birth}
                    </span>
                  )}
                </label>
                <label className="form-row">
                  <span>Country (ISO-2)</span>
                  <input
                    value={form.country}
                    onChange={(event) => updateKycField("country", event.target.value)}
                    placeholder="US"
                    maxLength={2}
                    disabled={busy}
                  />
                  {kycErrors.country && (
                    <span className="error" role="alert">
                      {kycErrors.country}
                    </span>
                  )}
                </label>
                <label className="form-row">
                  <span>Document type</span>
                  <select
                    value={form.document_type}
                    onChange={(event) =>
                      updateKycField("document_type", event.target.value as DocumentType)
                    }
                    disabled={busy}
                  >
                    {DOCUMENT_TYPES.map((type) => (
                      <option key={type} value={type}>
                        {type}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="form-row">
                  <span>Document number</span>
                  <input
                    value={form.document_number}
                    onChange={(event) => updateKycField("document_number", event.target.value)}
                    disabled={busy}
                  />
                  {kycErrors.document_number && (
                    <span className="error" role="alert">
                      {kycErrors.document_number}
                    </span>
                  )}
                </label>
              </div>
              <div className="form-row">
                <Button onClick={submitKyc} disabled={busy}>
                  Submit for review
                </Button>
              </div>
            </Card>
          )}

          <Card title="Delete account" eyebrow="Cannot be undone">
            <p className="muted">
              This closes the account, erases your display name, username and email address, deletes
              your password and signs you out on every device. Your simulated balances and trade
              history stay in the ledger, which is append-only and cannot be rewritten, but nothing
              in it will identify you afterwards.
            </p>
            <div className="form-grid">
              <label className="form-row">
                <span>Password</span>
                <input
                  type="password"
                  value={deletionPassword}
                  onChange={(event) => setDeletionPassword(event.target.value)}
                  disabled={deletionBusy}
                />
              </label>
            </div>
            <label className="form-row">
              <span>
                <input
                  type="checkbox"
                  checked={deletionAcknowledged}
                  onChange={(event) => setDeletionAcknowledged(event.target.checked)}
                  disabled={deletionBusy}
                />{" "}
                I understand this cannot be undone.
              </span>
            </label>
            <div className="form-row">
              <Button
                className="secondary"
                onClick={deleteAccount}
                disabled={deletionBusy || !deletionPassword || !deletionAcknowledged}
              >
                {deletionBusy ? "Deleting..." : "Delete my account"}
              </Button>
            </div>
            {deletionError && <p className="error">{deletionError}</p>}
          </Card>

          <p className="muted">
            Questions about your data, a deletion you already made, or a simulated fill? Read the{" "}
            <Link href="/privacy">privacy policy</Link> or{" "}
            <Link href="/support">contact support</Link>.
          </p>

          {notice && <p className="muted">{notice}</p>}
          {error && <p className="error">{error}</p>}
        </div>
      )}
    </AppShell>
  );
}
