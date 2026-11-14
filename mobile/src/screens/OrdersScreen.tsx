import { useCallback, useEffect, useState } from "react";
import { Alert, FlatList, Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { colors, formatMoney, formatQuantity, spacing, type } from "../theme";
import type { Order } from "../types";
import { Badge, Banner, Empty, Loading, Screen, SectionTitle } from "../ui";

const LIVE_STATES = new Set(["accepted", "partially_filled", "pending"]);

function toneFor(state: string): "up" | "down" | "warning" | "info" | "neutral" {
  if (state === "filled") return "up";
  if (state === "rejected" || state === "cancelled") return "down";
  if (state === "expired") return "warning";
  if (state === "partially_filled") return "info";
  return "neutral";
}

export function OrdersScreen({ refreshKey }: { refreshKey: number }) {
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setOrders(await api.orders());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load orders");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 10000);
    return () => clearInterval(timer);
  }, [load, refreshKey]);

  function confirmCancel(order: Order) {
    Alert.alert("Cancel order", `Cancel the ${order.side} ${order.quantity} order?`, [
      { text: "Keep", style: "cancel" },
      {
        text: "Cancel order",
        style: "destructive",
        onPress: async () => {
          setBusyId(order.order_id);
          try {
            await api.cancelOrder(order.order_id);
            await load();
          } catch (cause) {
            setError(cause instanceof Error ? cause.message : "Could not cancel the order");
          } finally {
            setBusyId(null);
          }
        },
      },
    ]);
  }

  return (
    <Screen scroll={false}>
      <View style={styles.header}>
        <SectionTitle>Orders</SectionTitle>
        <Text style={styles.subtitle}>Newest first · engine state can lag by up to 60s</Text>
      </View>
      <Banner text={error} />
      {loading ? (
        <Loading label="Loading orders" />
      ) : (
        <FlatList
          data={orders}
          keyExtractor={(item) => item.order_id}
          contentContainerStyle={styles.list}
          ListEmptyComponent={<Empty title="No orders yet" detail="Your simulated orders will appear here." />}
          renderItem={({ item }) => {
            const filled = Number(item.executed_quantity ?? 0);
            const total = Number(item.quantity);
            const progress = total > 0 ? Math.min(100, (filled / total) * 100) : 0;
            return (
              <View style={styles.card}>
                <View style={styles.cardHead}>
                  <View style={styles.cardTitleRow}>
                    <Text style={styles.side}>{item.side.toUpperCase()}</Text>
                    <Text style={styles.symbol}>{item.symbol || item.instrument_id.slice(0, 8)}</Text>
                  </View>
                  <Badge label={item.state.replace("_", " ")} tone={toneFor(item.state)} />
                </View>
                <View style={styles.metaRow}>
                  <Text style={styles.meta}>
                    {item.type} · {formatQuantity(item.quantity)}
                    {item.limit_price ? ` @ ${formatMoney(item.limit_price)}` : ""}
                  </Text>
                  <Text style={styles.meta}>{formatQuantity(filled)} filled</Text>
                </View>
                {progress > 0 && progress < 100 ? (
                  <View style={styles.track}>
                    <View style={[styles.fill, { width: `${progress}%` }]} />
                  </View>
                ) : null}
                {LIVE_STATES.has(item.state) ? (
                  <Pressable
                    onPress={() => confirmCancel(item)}
                    disabled={busyId === item.order_id}
                    style={({ pressed }) => [styles.cancel, pressed && { opacity: 0.6 }]}
                  >
                    <Text style={styles.cancelText}>
                      {busyId === item.order_id ? "Cancelling…" : "Cancel"}
                    </Text>
                  </Pressable>
                ) : null}
              </View>
            );
          }}
        />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: { paddingHorizontal: spacing.lg, paddingTop: spacing.md, gap: spacing.xs },
  subtitle: { color: colors.faint, fontSize: 12 },
  list: { padding: spacing.lg, gap: spacing.sm },
  card: {
    backgroundColor: colors.surface,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  cardHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  cardTitleRow: { flexDirection: "row", alignItems: "baseline", gap: spacing.sm },
  side: { fontSize: 12, fontWeight: "800", color: colors.accent, letterSpacing: 1 },
  symbol: { ...type.body, fontWeight: "700", color: colors.text, fontSize: 16 },
  metaRow: { flexDirection: "row", justifyContent: "space-between" },
  meta: { color: colors.muted, fontSize: 12 },
  track: { height: 4, borderRadius: 2, backgroundColor: colors.surfaceAlt, overflow: "hidden" },
  fill: { height: 4, backgroundColor: colors.accent },
  cancel: { alignSelf: "flex-start", paddingVertical: 4 },
  cancelText: { color: colors.down, fontWeight: "600", fontSize: 13 },
});
