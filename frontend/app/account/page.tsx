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
import type { AuthUser, KycStatus, UserProfile } from "../../lib/types";

const DOCUMENT_TYPES = ["passport", "national_id", "drivers_license"] as const;

type DocumentType = (typeof DOCUMENT_TYPES)[number];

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
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [passwords, setPasswords] = useState({ current: "", next: "", confirmation: "" });
  const [securityBusy, setSecurityBusy] = useState(false);
  const [securityNotice, setSecurityNotice] = useState<string | null>(null);
  const [securityError, setSecurityError] = useState<string | null>(null);
  const [verificationLink, setVerificationLink] = useState<string | null>(null);
  const [deletionPassword, setDeletionPassword] = useState("");
  const [deletionAcknowledged, setDeletionAcknowledged] = useState(false);
  const [deletionBusy, setDeletionBusy] = useState(false);
  const [deletionError, setDeletionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [nextProfile, nextKyc, nextIdentity] = await Promise.all([
      api.getProfile().catch(() => null),
      api.getKycStatus().catch(() => null),
      api.getAuthUser().catch(() => null),
    ]);
    setProfile(nextProfile);
    if (nextProfile) {
      setDisplayName(nextProfile.display_name ?? "");
      setEmail(nextProfile.email);
    }
    setKyc(nextKyc);
    setIdentity(nextIdentity);
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function saveProfile() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateProfile({
        display_name: displayName.trim() || undefined,
        email: email.trim() || undefined,
      });
      setProfile(updated);
      setNotice("Profile updated.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update profile");
    } finally {
      setBusy(false);
    }
  }

  async function submitKyc() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const status = await api.submitKyc({
        ...form,
        country: form.country.trim().toUpperCase(),
      });
      setKyc(status);
      setForm(EMPTY_KYC);
      setNotice("KYC submitted for review.");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not submit KYC");
    } finally {
      setBusy(false);
    }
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
  const kycComplete =
    form.legal_name.trim().length >= 2 &&
    form.date_of_birth.length > 0 &&
    form.country.trim().length === 2 &&
    form.document_number.trim().length >= 4;

  return (
    <AppShell>
      <h1>Account</h1>
      <p className="muted">
        Identity verification unlocks trading when the platform is configured to require it.
        Document numbers are stored masked, never in full.
      </p>

      {loading ? (
        <Loading label="Loading account" />
      ) : (
        <div className="grid">
          <Card title="Profile" eyebrow={profile ? `@${profile.username}` : "Signed in"}>
            <div className="form-grid">
              <label className="form-row">
                <span>Display name</span>
                <input
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  placeholder="Trader name"
                  disabled={busy}
                />
              </label>
              <label className="form-row">
                <span>Email</span>
                <input
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  disabled={busy}
                />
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
                    onChange={(event) => setForm({ ...form, legal_name: event.target.value })}
                    placeholder="As printed on the document"
                    disabled={busy}
                  />
                </label>
                <label className="form-row">
                  <span>Date of birth</span>
                  <input
                    type="date"
                    value={form.date_of_birth}
                    onChange={(event) => setForm({ ...form, date_of_birth: event.target.value })}
                    disabled={busy}
                  />
                </label>
                <label className="form-row">
                  <span>Country (ISO-2)</span>
                  <input
                    value={form.country}
                    onChange={(event) => setForm({ ...form, country: event.target.value })}
                    placeholder="US"
                    maxLength={2}
                    disabled={busy}
                  />
                </label>
                <label className="form-row">
                  <span>Document type</span>
                  <select
                    value={form.document_type}
                    onChange={(event) =>
                      setForm({ ...form, document_type: event.target.value as DocumentType })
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
                    onChange={(event) => setForm({ ...form, document_number: event.target.value })}
                    disabled={busy}
                  />
                </label>
              </div>
              <div className="form-row">
                <Button onClick={submitKyc} disabled={busy || !kycComplete}>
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

          {notice && <p className="muted">{notice}</p>}
          {error && <p className="error">{error}</p>}
        </div>
      )}
    </AppShell>
  );
}
