import { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { colors, formatMoney, signedColor, spacing, type } from "../theme";
import type { Balance, Dashboard } from "../types";
import { Banner, Card, Empty, Loading, Row, Screen, SectionTitle, SimulatedBadge } from "../ui";

export function PortfolioScreen() {
  const [data, setData] = useState<Dashboard | null>(null);
  const [balances, setBalances] = useState<Balance[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [dashboard, wallet] = await Promise.all([api.dashboard(), api.balances()]);
      setData(dashboard);
      setBalances(wallet);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load the portfolio");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 20000);
    return () => clearInterval(timer);
  }, [load]);

  const summary = data?.dashboard;
  const positions = data?.positions ?? [];

  return (
    <Screen>
      <View style={styles.header}>
        <SectionTitle>Portfolio</SectionTitle>
        <SimulatedBadge />
      </View>
      <Banner text={error} />
      {loading ? (
        <Loading label="Loading portfolio" />
      ) : (
        <>
          <Card>
            <Text style={styles.heroLabel}>TOTAL VALUE</Text>
            <Text style={styles.heroValue}>{formatMoney(summary?.portfolioValue)}</Text>
            <Row label="Available cash" value={formatMoney(summary?.availableCash)} />
            <Row
              label="Total exposure"
              value={formatMoney(summary?.totalExposure)}
            />
            <Row
              label="Realised P&L"
              value={formatMoney(summary?.realizedPnl)}
              valueColor={signedColor(summary?.realizedPnl)}
            />
            <Row
              label="Unrealised P&L"
              value={formatMoney(summary?.unrealizedPnl)}
              valueColor={signedColor(summary?.unrealizedPnl)}
            />
          </Card>

          <SectionTitle>Holdings</SectionTitle>
          {balances.length === 0 ? (
            <Empty title="No balances" detail="Simulated deposits create a wallet account." />
          ) : (
            balances.map((balance) => (
              <Card key={balance.asset}>
                <View style={styles.balanceHead}>
                  <Text style={styles.asset}>{balance.asset}</Text>
                  <Text style={styles.total}>{formatMoney(balance.total, 4)}</Text>
                </View>
                <Row label="Available" value={formatMoney(balance.available, 4)} />
                <Row label="Locked in orders" value={formatMoney(balance.locked, 4)} />
              </Card>
            ))
          )}

          <SectionTitle>Open positions</SectionTitle>
          {positions.length === 0 ? (
            <Empty title="Flat" detail="No open positions right now." />
          ) : (
            positions.map((position) => (
              <Card key={position.instrumentId}>
                <View style={styles.balanceHead}>
                  <Text style={styles.asset}>{position.symbol || position.instrumentId.slice(0, 8)}</Text>
                  <Text style={[styles.total, { color: signedColor(position.unrealizedPnl) }]}>
                    {formatMoney(position.unrealizedPnl)}
                  </Text>
                </View>
                <Row label="Quantity" value={formatMoney(position.quantity, 6)} />
                <Row label="Entry" value={formatMoney(position.averageEntryPrice)} />
                <Row label="Mark" value={formatMoney(position.markPrice)} />
                <Row label="Market value" value={formatMoney(position.marketValue)} />
                <Row
                  label="Realised"
                  value={formatMoney(position.realizedPnl)}
                  valueColor={signedColor(position.realizedPnl)}
                />
              </Card>
            ))
          )}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: { gap: spacing.sm },
  heroLabel: { ...type.label, color: colors.muted, letterSpacing: 1.2 },
  heroValue: { fontSize: 30, fontWeight: "700", color: colors.text, fontVariant: ["tabular-nums"] },
  balanceHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  asset: { ...type.body, fontWeight: "700", color: colors.text, fontSize: 16 },
  total: { ...type.body, fontWeight: "600", color: colors.text },
});
