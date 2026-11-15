import { useCallback, useEffect, useState } from "react";
import { RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { getSession } from "../session";
import { colors, formatMoney, formatPercent, signedColor, spacing, type } from "../theme";
import type { Dashboard, NotificationItem } from "../types";
import { Badge, Banner, Button, Card, Empty, Loading, Row, Screen, SectionTitle, SimulatedBadge } from "../ui";

export function DashboardScreen({
  onGoToMarkets,
  onOpenPortfolio,
  onOpenFunding,
  onOpenNotifications,
  onSignOut,
}: {
  onGoToMarkets: () => void;
  onOpenPortfolio: () => void;
  onOpenFunding: () => void;
  onOpenNotifications: () => void;
  onSignOut: () => void;
}) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const user = getSession()?.user;

  const load = useCallback(async () => {
    try {
      const [dashboard, feed] = await Promise.all([
        api.dashboard(),
        api.notifications(8).catch(() => ({ notifications: [] })),
      ]);
      setData(dashboard);
      setNotifications(feed.notifications);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load the dashboard");
    } finally {
      setLoading(false);
      setRefreshing(false);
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
    <Screen scroll={false}>
      <ScrollView
        style={styles.grow}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              setRefreshing(true);
              void load();
            }}
            tintColor={colors.accent}
          />
        }
        contentContainerStyle={styles.scroll}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.greetingRow}>
          <View>
            <Text style={styles.greeting}>Hello, {user?.username || "trader"}</Text>
            <Text style={styles.sub}>Paper trading portfolio</Text>
          </View>
          <SimulatedBadge />
        </View>

        <Banner text={error} />

        {loading ? (
          <Loading label="Loading portfolio" />
        ) : (
          <>
            <Card style={styles.hero}>
              <Text style={styles.heroLabel}>PORTFOLIO VALUE</Text>
              <Text style={styles.heroValue}>{formatMoney(summary?.portfolioValue)}</Text>
              <View style={styles.heroMeta}>
                <Badge
                  label={formatPercent(
                    Number(summary?.unrealizedPnl ?? 0) === 0
                      ? 0
                      : (Number(summary?.unrealizedPnl ?? 0) /
                          Math.max(1, Number(summary?.portfolioValue ?? 1))) *
                          100,
                  )}
                  tone={Number(summary?.unrealizedPnl ?? 0) >= 0 ? "up" : "down"}
                />
                <Text style={styles.heroMetaText}>
                  {formatMoney(summary?.unrealizedPnl)} unrealised
                </Text>
              </View>
            </Card>

            <Card>
              <Row label="Available cash" value={formatMoney(summary?.availableCash)} />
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
              <Row label="Open positions" value={String(summary?.positionsCount ?? positions.length)} />
            </Card>

            <View style={styles.quickLinks}>
              <Text onPress={onOpenFunding} style={styles.link}>
                Funding
              </Text>
              <Text onPress={onOpenNotifications} style={styles.link}>
                Notifications
              </Text>
            </View>

            <SectionTitle
              right={
                <View style={styles.links}>
                  <Text onPress={onOpenPortfolio} style={styles.link}>
                    Portfolio
                  </Text>
                  <Text onPress={onGoToMarkets} style={styles.link}>
                    Trade
                  </Text>
                </View>
              }
            >
              Positions
            </SectionTitle>
            {positions.length === 0 ? (
              <Empty title="No positions yet" detail="Place a simulated order from Markets to get started." />
            ) : (
              positions.slice(0, 5).map((position) => (
                <Card key={position.instrumentId}>
                  <View style={styles.positionHead}>
                    <Text style={styles.positionSymbol}>
                      {position.symbol || position.instrumentId.slice(0, 8)}
                    </Text>
                    <Text
                      style={[styles.positionPnl, { color: signedColor(position.unrealizedPnl) }]}
                    >
                      {formatMoney(position.unrealizedPnl)}
                    </Text>
                  </View>
                  <Row label="Quantity" value={formatMoney(position.quantity, 4)} />
                  <Row label="Average entry" value={formatMoney(position.averageEntryPrice)} />
                  <Row label="Mark price" value={formatMoney(position.markPrice)} />
                  <Row label="Market value" value={formatMoney(position.marketValue)} />
                </Card>
              ))
            )}

            <SectionTitle
              right={
                <Text onPress={onOpenNotifications} style={styles.link}>
                  See all
                </Text>
              }
            >
              Recent activity
            </SectionTitle>
            {notifications.length === 0 ? (
              <Empty title="Nothing yet" detail="Order, funding and account events appear here." />
            ) : (
              <Card>
                {notifications.map((item, index) => (
                  <View key={item.id} style={[styles.notification, index > 0 && styles.notificationBorder]}>
                    <View style={styles.notificationHead}>
                      <Text style={styles.notificationTitle}>{item.title}</Text>
                      <Badge
                        label={item.result}
                        tone={item.result === "success" ? "up" : item.result === "denied" ? "down" : "neutral"}
                      />
                    </View>
                    <Text style={styles.notificationBody}>{item.message}</Text>
                  </View>
                ))}
              </Card>
            )}
          </>
        )}

        <Button label="Sign out" variant="secondary" compact onPress={onSignOut} />
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  grow: { flex: 1 },
  scroll: { gap: spacing.lg, paddingBottom: spacing.xxl },
  greetingRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", gap: spacing.md },
  greeting: { ...type.title, color: colors.text },
  sub: { color: colors.faint, fontSize: 12, marginTop: 2 },
  hero: { backgroundColor: colors.surfaceAlt },
  heroLabel: { ...type.label, color: colors.muted, letterSpacing: 1.2 },
  heroValue: { fontSize: 34, fontWeight: "700", color: colors.text, fontVariant: ["tabular-nums"] },
  heroMeta: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  heroMetaText: { color: colors.muted, fontSize: 12 },
  positionHead: { flexDirection: "row", justifyContent: "space-between" },
  positionSymbol: { ...type.body, fontWeight: "700", color: colors.text, fontSize: 16 },
  positionPnl: { ...type.body, fontWeight: "700" },
  notification: { paddingVertical: spacing.sm, gap: 2 },
  notificationBorder: { borderTopWidth: 1, borderTopColor: colors.border },
  notificationHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  notificationTitle: { ...type.body, fontWeight: "600", color: colors.text, flex: 1, paddingRight: spacing.sm },
  notificationBody: { fontSize: 12, color: colors.muted, lineHeight: 17 },
  links: { flexDirection: "row", gap: spacing.lg },
  quickLinks: { flexDirection: "row", gap: spacing.lg, marginTop: -spacing.xs },
  link: { color: colors.accent, fontWeight: "600" },
});
