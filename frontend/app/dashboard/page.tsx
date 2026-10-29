"use client";

import { useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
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

  useEffect(() => {
    async function load() {
      try {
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
        const res = await graphqlRequest<{ dashboard: DashboardData }>(query).catch(() => null);
        if (res?.dashboard) {
          setData(res.dashboard);
        }
        const insts = await api.getInstruments().catch(() => []);
        setInstruments(insts);
      } finally {
        setLoading(false);
      }
    }
    load();
    const interval = setInterval(load, 5000);
    return () => clearInterval(interval);
  }, []);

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
