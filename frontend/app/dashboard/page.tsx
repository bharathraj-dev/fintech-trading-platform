"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Loading } from "../../components/ui/Loading";
import { graphqlRequest } from "../../lib/graphql";
import { api } from "../../lib/api";
import type { Instrument } from "../../lib/types";

type DashboardData = {
  portfolioValue: string;
  availableCash: string;
  positionsCount: number;
  riskStatus: string;
  realizedPnl: string;
  unrealizedPnl: string;
};

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData>({
    portfolioValue: "0.00",
    availableCash: "0.00",
    positionsCount: 0,
    riskStatus: "NORMAL",
    realizedPnl: "0.00",
    unrealizedPnl: "0.00",
  });
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const query = `
      query {
        dashboard {
          portfolioValue
          availableCash
          positionsCount
          riskStatus
          realizedPnl
          unrealizedPnl
        }
      }
    `;
    const [dashboardResult, instrumentsResult] = await Promise.allSettled([
      graphqlRequest<{ dashboard: DashboardData }>(query),
      api.getInstruments(),
    ]);

    if (dashboardResult.status === "fulfilled" && dashboardResult.value.dashboard) {
      setData(dashboardResult.value.dashboard);
    }
    if (instrumentsResult.status === "fulfilled") {
      setInstruments(instrumentsResult.value);
    }

    const failed = [
      dashboardResult.status === "rejected" ? "portfolio" : null,
      instrumentsResult.status === "rejected" ? "market data" : null,
    ].filter((part): part is string => part !== null);
    setLoadError(failed.length > 0 ? `Could not load your ${failed.join(" or ")}.` : null);
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
    const interval = setInterval(load, 5000);
    return () => clearInterval(interval);
  }, [load]);

  async function retryLoad() {
    setLoading(true);
    await load();
  }

  return (
    <AppShell>
      <header className="topbar">
        <div>
          <div className="eyebrow">Overview / Trading Desk</div>
          <h1>Good morning, trader.</h1>
          <p className="muted">Live portfolio valuation, risk metrics, and market feeds.</p>
        </div>
        <StatusBadge value={data.riskStatus === "NORMAL" ? "active" : "degraded"} />
      </header>

      {loading ? (
        <Loading />
      ) : loadError ? (
        <Card title="Dashboard unavailable" eyebrow="Could not load">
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
        <>
          <div className="grid grid-4">
            <Card className="metric" eyebrow="Portfolio value">
              <strong>${data.portfolioValue}</strong>
            </Card>
            <Card className="metric" eyebrow="Available cash">
              <strong>${data.availableCash}</strong>
            </Card>
            <Card className="metric" eyebrow="Positions">
              <strong>{data.positionsCount}</strong>
            </Card>
            <Card className="metric" eyebrow="Risk status">
              <strong>
                <StatusBadge value={data.riskStatus === "NORMAL" ? "active" : "warning"} />
              </strong>
            </Card>
          </div>

          <div className="grid grid-2" style={{ marginTop: 16 }}>
            <Card title="Market overview">
              <p className="muted" style={{ marginBottom: 12 }}>
                {instruments.length} active trading instruments available.
              </p>
              <a className="button secondary" href="/markets">
                Open markets
              </a>
            </Card>
            <Card title="Recent executions">
              <p className="muted" style={{ marginBottom: 12 }}>
                Realized PnL: ${data.realizedPnl} | Unrealized PnL: ${data.unrealizedPnl}
              </p>
              <a className="button secondary" href="/orders">
                Review orders
              </a>
            </Card>
          </div>
        </>
      )}
    </AppShell>
  );
}
