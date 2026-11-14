"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import type { AuditEvent, KycQueueItem, WithdrawalReview } from "../../lib/types";

function describe(event: AuditEvent): string {
  if (!event.metadata) return event.resource_id ?? "-";
  const text = JSON.stringify(event.metadata);
  return text.length > 88 ? `${text.slice(0, 88)}...` : text;
}

export default function AdminPage() {
  const [role, setRole] = useState<string | null>(null);
  const [queue, setQueue] = useState<WithdrawalReview[]>([]);
  const [kycQueue, setKycQueue] = useState<KycQueueItem[]>([]);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [kycNotes, setKycNotes] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [queueFailed, setQueueFailed] = useState(false);
  const [queueLoading, setQueueLoading] = useState(false);
  const [kycFailed, setKycFailed] = useState(false);
  const [kycLoading, setKycLoading] = useState(false);
  const [eventsFailed, setEventsFailed] = useState(false);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    try {
      setQueue(await api.getPendingWithdrawals());
      setQueueFailed(false);
    } catch {
      setQueueFailed(true);
    }
  }, []);

  const loadKycQueue = useCallback(async () => {
    try {
      setKycQueue(await api.getKycQueue());
      setKycFailed(false);
    } catch {
      setKycFailed(true);
    }
  }, []);

  const loadEvents = useCallback(async () => {
    try {
      setEvents(await api.getAuditEvents({ limit: 40 }));
      setEventsFailed(false);
    } catch {
      setEventsFailed(true);
    }
  }, []);

  const load = useCallback(async () => {
    const profile = await api.getProfile().catch(() => null);
    setRole(profile?.role ?? "trader");
    if (profile?.role === "admin") {
      await Promise.all([loadQueue(), loadKycQueue(), loadEvents()]);
    }
    setLoading(false);
  }, [loadEvents, loadKycQueue, loadQueue]);

  useEffect(() => {
    void load();
  }, [load]);

  async function retryQueue() {
    setQueueLoading(true);
    try {
      await loadQueue();
    } finally {
      setQueueLoading(false);
    }
  }

  async function retryKycQueue() {
    setKycLoading(true);
    try {
      await loadKycQueue();
    } finally {
      setKycLoading(false);
    }
  }

  async function retryEvents() {
    setEventsLoading(true);
    try {
      await loadEvents();
    } finally {
      setEventsLoading(false);
    }
  }

  async function decide(item: WithdrawalReview, approve: boolean) {
    setBusyId(item.transaction_id);
    setError(null);
    setNotice(null);
    try {
      const note = notes[item.transaction_id];
      const result = approve
        ? await api.approveWithdrawal(item.transaction_id, note)
        : await api.rejectWithdrawal(item.transaction_id, note);
      setNotice(
        `${approve ? "Approved" : "Rejected"} ${result.amount} ${result.asset} for ${item.username}`
      );
      setNotes((current) => {
        const next = { ...current };
        delete next[item.transaction_id];
        return next;
      });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The decision could not be recorded");
    } finally {
      setBusyId(null);
    }
  }

  async function decideKyc(item: KycQueueItem, decision: "verified" | "rejected") {
    setBusyId(item.id);
    setError(null);
    setNotice(null);
    try {
      await api.reviewKyc(item.user_id, decision, kycNotes[item.id]);
      setNotice(
        `${decision === "verified" ? "Verified" : "Rejected"} identity for ${item.username}`
      );
      setKycNotes((current) => {
        const next = { ...current };
        delete next[item.id];
        return next;
      });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The decision could not be recorded");
    } finally {
      setBusyId(null);
    }
  }

  if (loading) {
    return (
      <AppShell>
        <Loading label="Loading operator console" />
      </AppShell>
    );
  }

  if (role !== "admin") {
    return (
      <AppShell>
        <h1>Operator console</h1>
        <Card title="Operator access required" eyebrow="Restricted">
          <p className="muted">
            Withdrawal review and the compliance log are limited to platform operators. This account
            holds the <strong>trader</strong> role, and the endpoints behind this page reject it
            independently of what the browser renders.
          </p>
        </Card>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <h1>Operator console</h1>
      <p className="muted">
        Withdrawals at or above the review threshold hold their amount in locked until an operator
        decides. The decision, the money movement and the audit entry commit together, so the log
        can never claim a payout the wallet did not make. Identity submissions are decided here in
        the same way; with <code>KYC_PROVIDER=webhook</code> an automated provider can also decide
        them, and both paths write the same audit event.
      </p>

      {notice && <p className="muted">{notice}</p>}
      {error && <p className="error">{error}</p>}

      <div className="grid">
        <Card
          title="Withdrawal queue"
          eyebrow={queueFailed ? "Unavailable" : `${queue.length} awaiting review`}
        >
          {queueFailed ? (
            <>
              <p className="error" role="alert">
                Could not load the withdrawal queue.
              </p>
              <div className="form-row">
                <Button className="secondary" onClick={retryQueue} disabled={queueLoading}>
                  {queueLoading ? "Retrying..." : "Try again"}
                </Button>
              </div>
            </>
          ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Requested</th>
                  <th>User</th>
                  <th>Amount</th>
                  <th>Reference</th>
                  <th>Decision</th>
                </tr>
              </thead>
              <tbody>
                {queue.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted">
                      Nothing is waiting. New withdrawal requests appear here.
                    </td>
                  </tr>
                )}
                {queue.map((item) => (
                  <tr key={item.transaction_id}>
                    <td>{new Date(item.created_at).toLocaleString()}</td>
                    <td>
                      {item.username}
                      <small className="muted"> {item.email}</small>
                    </td>
                    <td>
                      {item.amount} {item.asset}
                    </td>
                    <td>{item.reference ?? "-"}</td>
                    <td>
                      <div className="form-row">
                        <input
                          value={notes[item.transaction_id] ?? ""}
                          onChange={(event) =>
                            setNotes((current) => ({
                              ...current,
                              [item.transaction_id]: event.target.value,
                            }))
                          }
                          placeholder="note (optional)"
                          maxLength={255}
                          disabled={busyId === item.transaction_id}
                        />
                        <Button
                          onClick={() => decide(item, true)}
                          disabled={busyId === item.transaction_id}
                        >
                          Approve
                        </Button>
                        <Button
                          className="secondary"
                          onClick={() => decide(item, false)}
                          disabled={busyId === item.transaction_id}
                        >
                          Reject
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
        </Card>

        <Card
          title="KYC queue"
          eyebrow={kycFailed ? "Unavailable" : `${kycQueue.length} awaiting review`}
        >
          {kycFailed ? (
            <>
              <p className="error" role="alert">
                Could not load the KYC queue.
              </p>
              <div className="form-row">
                <Button className="secondary" onClick={retryKycQueue} disabled={kycLoading}>
                  {kycLoading ? "Retrying..." : "Try again"}
                </Button>
              </div>
            </>
          ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Submitted</th>
                  <th>User</th>
                  <th>Applicant</th>
                  <th>Document</th>
                  <th>Decision</th>
                </tr>
              </thead>
              <tbody>
                {kycQueue.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted">
                      Nothing is waiting. New identity submissions appear here.
                    </td>
                  </tr>
                )}
                {kycQueue.map((item) => (
                  <tr key={item.id}>
                    <td>{new Date(item.submitted_at).toLocaleString()}</td>
                    <td>
                      {item.username}
                      <small className="muted"> {item.email}</small>
                    </td>
                    <td>
                      {item.legal_name}
                      <small className="muted"> {item.country}</small>
                    </td>
                    <td>
                      {item.document_type}
                      <small className="muted"> ****{item.document_last4}</small>
                    </td>
                    <td>
                      <div className="form-row">
                        <input
                          value={kycNotes[item.id] ?? ""}
                          onChange={(event) =>
                            setKycNotes((current) => ({
                              ...current,
                              [item.id]: event.target.value,
                            }))
                          }
                          placeholder="note (optional)"
                          maxLength={1000}
                          disabled={busyId === item.id}
                        />
                        <Button
                          onClick={() => decideKyc(item, "verified")}
                          disabled={busyId === item.id}
                        >
                          Verify
                        </Button>
                        <Button
                          className="secondary"
                          onClick={() => decideKyc(item, "rejected")}
                          disabled={busyId === item.id}
                        >
                          Reject
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
        </Card>

        <Card
          title="Compliance log"
          eyebrow={eventsFailed ? "Unavailable" : "Newest first"}
        >
          {eventsFailed ? (
            <>
              <p className="error" role="alert">
                Could not load the compliance log.
              </p>
              <div className="form-row">
                <Button className="secondary" onClick={retryEvents} disabled={eventsLoading}>
                  {eventsLoading ? "Retrying..." : "Try again"}
                </Button>
              </div>
            </>
          ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Event</th>
                  <th>Result</th>
                  <th>Actor</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {events.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted">
                      No audit events recorded yet.
                    </td>
                  </tr>
                )}
                {events.map((event) => (
                  <tr key={event.id}>
                    <td>{new Date(event.created_at).toLocaleString()}</td>
                    <td>{event.event_type}</td>
                    <td className={event.result === "success" ? "" : "error"}>{event.result}</td>
                    <td>{event.actor_user_id ? event.actor_user_id.slice(0, 8) : "system"}</td>
                    <td>
                      <small>{describe(event)}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
        </Card>
      </div>
    </AppShell>
  );
}
