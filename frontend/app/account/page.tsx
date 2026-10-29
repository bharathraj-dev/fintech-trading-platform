"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { api } from "../../lib/api";
import type { KycStatus, UserProfile } from "../../lib/types";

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
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [kyc, setKyc] = useState<KycStatus | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [form, setForm] = useState(EMPTY_KYC);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [nextProfile, nextKyc] = await Promise.all([
      api.getProfile().catch(() => null),
      api.getKycStatus().catch(() => null),
    ]);
    setProfile(nextProfile);
    if (nextProfile) {
      setDisplayName(nextProfile.display_name ?? "");
      setEmail(nextProfile.email);
    }
    setKyc(nextKyc);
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

          {notice && <p className="muted">{notice}</p>}
          {error && <p className="error">{error}</p>}
        </div>
      )}
    </AppShell>
  );
}
