import { useEffect, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { colors, spacing, type } from "../theme";
import type { DecimalValue, MarketMessage } from "../types";
import { Screen, SectionTitle, SimulatedBadge } from "../ui";

type Level = { price: DecimalValue; quantity: DecimalValue; order_count?: number };

export function DepthScreen({ instrument, onBack }: { instrument: { instrument_id: string; symbol: string }; onBack: () => void }) {
  const [bids, setBids] = useState<Level[]>([]);
  const [asks, setAsks] = useState<Level[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | null = null;

    async function load() {
      try {
        const snap = await api.getMarketSnapshot(instrument.instrument_id);
        if (!active) return;
        if (snap) {
          setBids(snap.bids?.map((b) => Array.isArray(b) ? { price: String(b[0]), quantity: String(b[1]) } : { price: String(b.price), quantity: String(b.quantity), order_count: b.order_count }) || []);
          setAsks(snap.asks?.map((a) => Array.isArray(a) ? { price: String(a[0]), quantity: String(a[1]) } : { price: String(a.price), quantity: String(a.quantity), order_count: a.order_count }) || []);
        }
        setError(null);
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load order book");
      } finally {
        if (active) setLoading(false);
      }
    }

    load();

    const cleanup = api.createMarketSocket(
      (msg: MarketMessage) => {
        if ("instrument_id" in msg && msg.instrument_id === instrument.instrument_id || !("instrument_id" in msg)) {
          if ("bids" in msg && Array.isArray(msg.bids)) {
            setBids(msg.bids.map((b) => Array.isArray(b) ? { price: String(b[0]), quantity: String(b[1]) } : { price: String(b.price), quantity: String(b.quantity), order_count: b.order_count }));
          }
          if ("asks" in msg && Array.isArray(msg.asks)) {
            setAsks(msg.asks.map((a) => Array.isArray(a) ? { price: String(a[0]), quantity: String(a[1]) } : { price: String(a.price), quantity: String(a.quantity), order_count: a.order_count }));
          }
        }
      },
      () => {},
      { instrumentIds: [instrument.instrument_id], depth: 10 }
    );

    unsubscribe = cleanup;

    return () => {
      active = false;
      unsubscribe?.();
    };
  }, [instrument.instrument_id]);

  const cumBids: (Level & { total: number })[] = bids.reduce((acc, lvl) => {
    const q = Number(lvl.quantity) || 0;
    const running = (acc[acc.length - 1]?.total ?? 0) + q;
    return [...acc, { ...lvl, total: running }];
  }, [] as (Level & { total: number })[]);
  const cumAsks: (Level & { total: number })[] = asks.reduce((acc, lvl) => {
    const q = Number(lvl.quantity) || 0;
    const running = (acc[acc.length - 1]?.total ?? 0) + q;
    return [...acc, { ...lvl, total: running }];
  }, [] as (Level & { total: number })[]);

  const maxBidTotal = cumBids.length > 0 ? cumBids[cumBids.length - 1].total : 0;
  const maxAskTotal = cumAsks.length > 0 ? cumAsks[cumAsks.length - 1].total : 0;
  const maxVolume = Math.max(maxBidTotal, maxAskTotal, 1);

  return (
    <Screen>
      <View style={styles.header}>
        <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={onBack} hitSlop={8}>
          <Text style={styles.back}>‹ Back</Text>
        </Pressable>
        <SectionTitle right={<SimulatedBadge />}>
          Depth: {instrument.symbol}
        </SectionTitle>
        <Text style={styles.subtitle}>Real-time Level 2 · {bids.length} bids · {asks.length} asks</Text>
      </View>

      {loading ? (
        <Text style={styles.loading}>Loading order book…</Text>
      ) : error ? (
        <Text style={styles.error}>{error}</Text>
      ) : (
        <View style={styles.columns}>
          <View style={styles.column}>
            <Text style={styles.columnTitle}>Bids</Text>
            <FlatList
              data={cumBids}
              keyExtractor={(_, i) => `bid-${i}`}
              renderItem={({ item }) => {
                const pct = Math.min(100, Math.round((item.total / maxVolume) * 100));
                return (
                  <View style={[styles.row, { backgroundColor: `rgba(16, 185, 129, ${0.06 + pct * 0.001})` }]}>
                    <View style={styles.bar}><View style={{ width: `${pct}%`, height: "100%", backgroundColor: "rgba(16, 185, 129, 0.2)" }} /></View>
                    <Text style={styles.price}>{item.price}</Text>
                    <Text style={styles.size}>{item.quantity}</Text>
                    <Text style={styles.orders}>{item.order_count ?? "—"}</Text>
                    <Text style={styles.total}>{item.total.toFixed(2)}</Text>
                  </View>
                );
              }}
              ListEmptyComponent={<Text style={styles.empty}>No active bids</Text>}
              contentContainerStyle={styles.list}
            />
          </View>

          <View style={styles.column}>
            <Text style={styles.columnTitle}>Asks</Text>
            <FlatList
              data={cumAsks}
              keyExtractor={(_, i) => `ask-${i}`}
              renderItem={({ item }) => {
                const pct = Math.min(100, Math.round((item.total / maxVolume) * 100));
                return (
                  <View style={[styles.row, { backgroundColor: `rgba(239, 68, 68, ${0.06 + pct * 0.001})` }]}>
                    <View style={styles.bar}><View style={{ width: `${pct}%`, height: "100%", backgroundColor: "rgba(239, 68, 68, 0.2)" }} /></View>
                    <Text style={{ ...styles.price, color: colors.down }}>{item.price}</Text>
                    <Text style={styles.size}>{item.quantity}</Text>
                    <Text style={styles.orders}>{item.order_count ?? "—"}</Text>
                    <Text style={styles.total}>{item.total.toFixed(2)}</Text>
                  </View>
                );
              }}
              ListEmptyComponent={<Text style={styles.empty}>No active asks</Text>}
              contentContainerStyle={styles.list}
            />
          </View>
        </View>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: { gap: spacing.xs, marginBottom: spacing.md },
  back: { ...type.label, color: colors.accent },
  subtitle: { ...type.caption, color: colors.muted },
  loading: { ...type.body, color: colors.muted, textAlign: "center", marginTop: spacing.lg },
  error: { ...type.body, color: colors.down, textAlign: "center", marginTop: spacing.lg },
  columns: { flexDirection: "row", flex: 1, gap: spacing.md },
  column: { flex: 1, gap: spacing.xs },
  columnTitle: { ...type.label, color: colors.faint, textAlign: "center" },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.xs, paddingHorizontal: spacing.xs, paddingVertical: 4 },
  bar: { position: "absolute", left: 0, top: 0, bottom: 0, zIndex: 0 },
  price: { ...type.mono, fontSize: 11, color: colors.text, width: 70, textAlign: "right", zIndex: 1 },
  size: { ...type.mono, fontSize: 11, color: colors.text, width: 70, textAlign: "right", zIndex: 1 },
  orders: { ...type.mono, fontSize: 10, color: colors.faint, width: 36, textAlign: "right", zIndex: 1 },
  total: { ...type.mono, fontSize: 10, color: colors.muted, width: 60, textAlign: "right", zIndex: 1 },
  empty: { ...type.caption, color: colors.faint, textAlign: "center", marginTop: spacing.md },
  list: { paddingBottom: spacing.lg },
});