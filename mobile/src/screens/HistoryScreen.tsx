import { useCallback, useEffect, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { colors, formatMoney, formatQuantity, radius, spacing, type } from "../theme";
import type { Candle, Instrument } from "../types";
import { Banner, CandleChart, Card, Empty, Loading, Screen, SectionTitle, SimulatedBadge } from "../ui";

const INTERVALS = ["1m", "5m", "1h", "1D"] as const;
type Interval = (typeof INTERVALS)[number];

/// The web dashboard draws candles in a flexbox; a phone needs the same picture from a
/// 320pt-wide column, so the chart component is shared and only the controls differ.
export function HistoryScreen({ onBack }: { onBack: () => void }) {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [interval, setInterval] = useState<Interval>("1D");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api
      .instruments()
      .then((rows) => {
        if (!active) return;
        setInstruments(rows);
        setSelected(rows[0]?.instrument_id ?? null);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load instruments");
      });
    return () => {
      active = false;
    };
  }, []);

  const load = useCallback(async () => {
    if (!selected) return;
    try {
      setCandles(await api.candles(selected, interval, 180));
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load candles");
    } finally {
      setLoading(false);
    }
  }, [selected, interval]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  const instrument = instruments.find((row) => row.instrument_id === selected) ?? null;
  const stats = useMemo(() => summarise(candles), [candles]);

  return (
    <Screen>
      <View style={styles.header}>
        <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={onBack} hitSlop={8}>
          <Text style={styles.back}>‹ Back</Text>
        </Pressable>
        <SectionTitle right={<SimulatedBadge />}>History</SectionTitle>
        <Text style={styles.subtitle}>Archived daily bars · the same series the website charts</Text>
      </View>

      <Banner text={error} />

      <Text style={styles.label}>Instrument</Text>
      <View style={styles.chips}>
        {instruments.map((row) => {
          const active = row.instrument_id === selected;
          return (
            <Pressable
              key={row.instrument_id}
              accessibilityRole="button"
              accessibilityState={{ selected: active }}
              onPress={() => setSelected(row.instrument_id)}
              style={[styles.chip, active && styles.chipActive]}
            >
              <Text style={[styles.chipLabel, active && styles.chipLabelActive]}>{row.symbol}</Text>
            </Pressable>
          );
        })}
        {instruments.length === 0 && !loading ? <Text style={styles.subtitle}>No instruments published.</Text> : null}
      </View>

      <Text style={styles.label}>Interval</Text>
      <View style={styles.chips}>
        {INTERVALS.map((value) => {
          const active = value === interval;
          return (
            <Pressable
              key={value}
              accessibilityRole="button"
              accessibilityState={{ selected: active }}
              onPress={() => setInterval(value)}
              style={[styles.chip, active && styles.chipActive]}
            >
              <Text style={[styles.chipLabel, active && styles.chipLabelActive]}>{value}</Text>
            </Pressable>
          );
        })}
      </View>

      {loading ? (
        <Loading label="Loading bars" />
      ) : candles.length === 0 ? (
        <Empty title="No bars in this window" detail="Pick another interval or instrument." />
      ) : (
        <Card>
          <CandleChart data={candles} height={200} />
          <View style={styles.stats}>
            <Stat label="Last close" value={stats.last} />
            <Stat label="Period high" value={stats.high} />
            <Stat label="Period low" value={stats.low} />
            <Stat label="Bars" value={formatQuantity(String(candles.length))} />
          </View>
          {instrument?.last_price ? (
            <Text style={styles.note}>Quoted now at {formatMoney(instrument.last_price)}</Text>
          ) : null}
        </Card>
      )}
    </Screen>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.stat}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={styles.statValue}>{value}</Text>
    </View>
  );
}

function summarise(candles: Candle[]) {
  if (candles.length === 0) return { last: "—", high: "—", low: "—" };
  const closes = candles.map((candle) => Number(candle.close)).filter((value) => Number.isFinite(value));
  const highs = candles.map((candle) => Number(candle.high ?? candle.close)).filter((value) => Number.isFinite(value));
  const lows = candles.map((candle) => Number(candle.low ?? candle.close)).filter((value) => Number.isFinite(value));
  const last = closes[closes.length - 1];
  return {
    last: Number.isFinite(last) ? formatMoney(last) : "—",
    high: highs.length ? formatMoney(Math.max(...highs)) : "—",
    low: lows.length ? formatMoney(Math.min(...lows)) : "—",
  };
}

const styles = StyleSheet.create({
  header: { gap: spacing.xs, marginBottom: spacing.md },
  back: { ...type.label, color: colors.accent },
  subtitle: { ...type.body, color: colors.muted },
  label: { ...type.label, color: colors.faint, marginTop: spacing.md, marginBottom: spacing.xs },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: spacing.xs },
  chip: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
  },
  chipActive: { borderColor: colors.accent, backgroundColor: colors.accentSoft },
  chipLabel: { ...type.label, color: colors.muted, textTransform: "none" },
  chipLabelActive: { color: colors.accent },
  stats: { flexDirection: "row", flexWrap: "wrap", gap: spacing.md, marginTop: spacing.md },
  stat: { minWidth: 120, gap: 2 },
  statLabel: { ...type.label, color: colors.faint },
  statValue: { ...type.body, color: colors.text },
  note: { ...type.caption, color: colors.faint, marginTop: spacing.sm },
});