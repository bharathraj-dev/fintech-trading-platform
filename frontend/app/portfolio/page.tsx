"use client";

import { useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { PositionTable } from "../../components/portfolio/PositionTable";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import { graphqlRequest } from "../../lib/graphql";
import type { Balance, GraphqlPosition, Position } from "../../lib/types";

export default function PortfolioPage() {
  const [balances, setBalances] = useState<Balance[]>([]);
  const [positions, setPositions] = useState<Position[]>([]);
  const [metrics, setMetrics] = useState({
    portfolioValue: "0.00",
    totalExposure: "0.00",
    realizedPnl: "0.00",
    unrealizedPnl: "0.00",
  });
  const [loading, setLoading] = useState(true);

  async function loadData() {
    try {
      const [walletBalances, gqlRes] = await Promise.all([
        api.getBalances().catch(() => []),
        graphqlRequest<{
          dashboard: {
            portfolioValue: string;
            realizedPnl: string;
            unrealizedPnl: string;
          };
          positions: GraphqlPosition[];
        }>(`
          query {
            dashboard {
              portfolioValue
              realizedPnl
              unrealizedPnl
            }
            positions {
              instrumentId
              symbol
              quantity
              averageEntryPrice
              markPrice
              marketValue
              realizedPnl
              unrealizedPnl
            }
          }
        `).catch(() => null),
      ]);

      setBalances(walletBalances);
      if (gqlRes?.dashboard) {
        setMetrics({
          portfolioValue: gqlRes.dashboard.portfolioValue,
          totalExposure: gqlRes.dashboard.portfolioValue,
          realizedPnl: gqlRes.dashboard.realizedPnl,
          unrealizedPnl: gqlRes.dashboard.unrealizedPnl,
        });
      }
      if (gqlRes?.positions) {
        setPositions(
          gqlRes.positions.map((p) => ({
            instrument_id: p.instrumentId,
            symbol: p.symbol,
            quantity: p.quantity,
            average_entry_price: p.averageEntryPrice,
            mark_price: p.markPrice,
            market_value: p.marketValue,
            realized_pnl: p.realizedPnl,
            unrealized_pnl: p.unrealizedPnl,
          }))
        );
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
    const interval = setInterval(loadData, 5000);
    return () => clearInterval(interval);
  }, []);

  return (
    <AppShell>
      <header className="topbar">
        <div>
          <div className="eyebrow">Authoritative account state</div>
          <h1>Portfolio</h1>
          <p className="muted">Live holdings, margin reserves, and PnL breakdown.</p>
        </div>
      </header>

      {loading ? (
        <Loading />
      ) : (
        <>
          <div className="grid grid-4">
            <Card className="metric" eyebrow="Portfolio value">
              <strong>${metrics.portfolioValue}</strong>
            </Card>
            <Card className="metric" eyebrow="Total exposure">
              <strong>${metrics.totalExposure}</strong>
            </Card>
            <Card className="metric" eyebrow="Realized P/L">
              <strong>${metrics.realizedPnl}</strong>
            </Card>
            <Card className="metric" eyebrow="Unrealized P/L">
              <strong>${metrics.unrealizedPnl}</strong>
            </Card>
          </div>

          <Card title="Positions">
            <PositionTable positions={positions} />
          </Card>

          <Card title="Wallet balances">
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
                  {balances.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="muted" style={{ textAlign: "center" }}>
                        No wallet balances found.
                      </td>
                    </tr>
                  ) : (
                    balances.map((balance) => (
                      <tr key={balance.asset}>
                        <td>{balance.asset}</td>
                        <td>{balance.available}</td>
                        <td>{balance.locked}</td>
                        <td>{balance.total}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </AppShell>
  );
}
