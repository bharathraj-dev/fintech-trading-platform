import { useEffect, useMemo, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { api } from "../api";
import { formatMoney, formatPercent, colors, radius, spacing, type } from "../theme";
import type { Instrument } from "../types";
import { Banner, Badge, Empty, Loading, Screen, SectionTitle } from "../ui";

export function MarketsScreen({
  onOpenInstrument,
  onOpenDepth,
}: {
  onOpenInstrument: (instrument: Instrument) => void;
  onOpenDepth: (instrument: Instrument) => void;
}) {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const rows = await api.instruments();
        if (active) setInstruments(rows);
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load markets");
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    const timer = setInterval(load, 10000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return instruments;
    return instruments.filter(
      (instrument) =>
        instrument.symbol.toLowerCase().includes(needle) ||
        instrument.base_asset.toLowerCase().includes(needle),
    );
  }, [instruments, query]);

  return (
    <Screen scroll={false}>
      <View style={styles.header}>
        <SectionTitle>Markets</SectionTitle>
        <Text style={styles.subtitle}>Simulated order book · prices are not a live feed</Text>
        <TextInput
          value={query}
          onChangeText={setQuery}
          placeholder="Search symbol or asset"
          placeholderTextColor={colors.faint}
          autoCapitalize="characters"
          autoCorrect={false}
          style={styles.search}
        />
      </View>
      <Banner text={error} />
      {loading ? (
        <Loading label="Loading instruments" />
      ) : (
        <FlatList
          data={filtered}
          keyExtractor={(item) => item.instrument_id}
          contentContainerStyle={styles.list}
          ListEmptyComponent={<Empty title="No instruments match" detail="Try a different symbol." />}
          renderItem={({ item }) => {
            const change = Number(item.price_change_24h ?? 0);
            return (
              <Pressable
                accessibilityRole="button"
                onPress={() => onOpenInstrument(item)}
                onLongPress={() => onOpenDepth(item)}
                style={({ pressed }) => [styles.row, pressed && { opacity: 0.7 }]}
              >
                <View style={styles.rowLeft}>
                  <Text style={styles.symbol}>{item.symbol}</Text>
                  <Text style={styles.venue}>
                    {item.base_asset} / {item.quote_asset}
                  </Text>
                </View>
                <View style={styles.rowRight}>
                  <Text style={styles.price}>{formatMoney(item.last_price)}</Text>
                  <Badge
                    label={formatPercent(item.price_change_24h)}
                    tone={change > 0 ? "up" : change < 0 ? "down" : "neutral"}
                  />
                  <Pressable
                    accessibilityLabel={`View depth for ${item.symbol}`}
                    onPress={(e) => {
                      e.stopPropagation();
                      onOpenDepth(item);
                    }}
                    style={styles.depthButton}
                    hitSlop={8}
                  >
                    <Text style={styles.depthButtonText}>Depth</Text>
                  </Pressable>
                </View>
              </Pressable>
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
  search: {
    marginTop: spacing.sm,
    minHeight: 44,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    color: colors.text,
    paddingHorizontal: spacing.md,
    fontSize: 15,
  },
  list: { padding: spacing.lg, gap: spacing.sm },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  rowLeft: { gap: 2 },
  rowRight: { alignItems: "flex-end", gap: 6 },
  symbol: { ...type.body, fontWeight: "700", color: colors.text, fontSize: 16 },
  venue: { color: colors.faint, fontSize: 12 },
  price: { ...type.body, color: colors.text, fontVariant: ["tabular-nums"] },
  depthButton: { paddingHorizontal: spacing.sm, paddingVertical: spacing.xs, borderRadius: radius.sm, backgroundColor: colors.accentSoft, borderWidth: 1, borderColor: colors.accent },
  depthButtonText: { ...type.label, fontSize: 10, color: colors.accent, textTransform: "none" },
});
