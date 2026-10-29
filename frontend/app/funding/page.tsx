"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import type { Balance, FundingTransaction } from "../../lib/types";

const ASSETS = ["USD", "BTC", "ETH"];
const STATUS_LABEL: Record<string, string> = {
  pending: "pending review",
  completed: "completed",
  rejected: "rejected",
  failed: "failed",
};

export default function FundingPage() {
  const [balances, setBalances] = useState<Balance[]>([]);
  const [history, setHistory] = useState<FundingTransaction[]>([]);
  const [asset, setAsset] = useState("USD");
  const [amount, setAmount] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [nextBalances, nextHistory] = await Promise.all([
      api.getBalances().catch(() => []),
      api.getFundingHistory().catch(() => []),
    ]);
    setBalances(nextBalances);
    setHistory(nextHistory);
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function move(direction: "deposit" | "withdraw") {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result =
        direction === "deposit" ? await api.deposit(asset, amount) : await api.withdraw(asset, amount);
      setNotice(
        result.status === "pending"
          ? `Withdrawal of ${result.amount} ${result.asset} is held for operator review;` +
            ` ${result.balance.locked} ${result.asset} is locked until it is approved.`
          : `${direction === "deposit" ? "Deposited" : "Withdrew"} ${result.amount} ${result.asset}` +
            ` (available ${result.balance.available})`
      );
      setAmount("");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Funding request failed");
    } finally {
      setBusy(false);
    }
  }

  const isValid = Number(amount) > 0;

  return (
    <AppShell>
      <h1>Funding</h1>
      <p className="muted">
        Deposits and withdrawals post balanced double-entry ledger transactions. Each submission
        carries its own idempotency key, so a retried request is applied exactly once. Withdrawals
        are held against a locked balance until an operator approves them.
      </p>

      {loading ? (
        <Loading label="Loading balances" />
      ) : (
        <div className="grid">
          <Card title="Move funds" eyebrow="Wallet">
            <div className="form-grid">
              <label className="form-row">
                <span>Asset</span>
                <select value={asset} onChange={(event) => setAsset(event.target.value)} disabled={busy}>
                  {ASSETS.map((code) => (
                    <option key={code} value={code}>
                      {code}
                    </option>
                  ))}
                </select>
              </label>
              <label className="form-row">
                <span>Amount</span>
                <input
                  type="number"
                  min="0"
                  step="0.00000001"
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
                  placeholder="0.00"
                  disabled={busy}
                />
              </label>
            </div>
            <div className="form-row">
              <Button onClick={() => move("deposit")} disabled={busy || !isValid}>
                Deposit
              </Button>
              <Button className="secondary" onClick={() => move("withdraw")} disabled={busy || !isValid}>
                Withdraw
              </Button>
            </div>
            {notice && <p className="muted">{notice}</p>}
            {error && <p className="error">{error}</p>}
          </Card>

          <Card title="Balances" eyebrow="Available and locked">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Asset</th>
                    <th>Available</th>
                    <th>Locked</th>
                    <th>Total</th>
                  </tr>
                </thead>
                <tbody>
                  {balances.length === 0 && (
                    <tr>
                      <td colSpan={4} className="muted">
                        No balances yet. Make a deposit to open an account.
                      </td>
                    </tr>
                  )}
                  {balances.map((balance) => (
                    <tr key={balance.asset}>
                      <td>{balance.asset}</td>
                      <td>{balance.available}</td>
                      <td>{balance.locked}</td>
                      <td>{balance.total}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="Funding history" eyebrow="Most recent first">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Direction</th>
                    <th>Amount</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {history.length === 0 && (
                    <tr>
                      <td colSpan={4} className="muted">
                        No funding transactions recorded.
                      </td>
                    </tr>
                  )}
                  {history.map((entry) => (
                    <tr key={entry.id}>
                      <td>{new Date(entry.created_at).toLocaleString()}</td>
                      <td>{entry.direction}</td>
                      <td>
                        {entry.amount} {entry.asset}
                      </td>
                      <td>{STATUS_LABEL[entry.status] ?? entry.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}
    </AppShell>
  );
}
