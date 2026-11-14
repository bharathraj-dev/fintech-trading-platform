import React from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type TextInputProps,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { colors, radius, spacing, type } from "./theme";
import type { Candle } from "./types";

export function Screen({
  children,
  scroll = true,
  padded = true,
}: {
  children: React.ReactNode;
  scroll?: boolean;
  padded?: boolean;
}) {
  const content = <View style={[padded && styles.padded, styles.grow]}>{children}</View>;
  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      {scroll ? (
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          {content}
        </ScrollView>
      ) : (
        content
      )}
    </SafeAreaView>
  );
}

export function Card({ children, style }: { children: React.ReactNode; style?: object }) {
  return <View style={[styles.card, style]}>{children}</View>;
}

export function Button({
  label,
  onPress,
  variant = "primary",
  loading = false,
  disabled = false,
  compact = false,
}: {
  label: string;
  onPress: () => void;
  variant?: "primary" | "secondary" | "danger" | "ghost";
  loading?: boolean;
  disabled?: boolean;
  compact?: boolean;
}) {
  const isDisabled = disabled || loading;
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={isDisabled}
      style={({ pressed }) => [
        styles.button,
        compact && styles.buttonCompact,
        variant === "primary" && styles.buttonPrimary,
        variant === "secondary" && styles.buttonSecondary,
        variant === "danger" && styles.buttonDanger,
        variant === "ghost" && styles.buttonGhost,
        (pressed || isDisabled) && styles.buttonDimmed,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={variant === "primary" ? colors.bg : colors.text} size="small" />
      ) : (
        <Text
          style={[
            styles.buttonLabel,
            variant === "primary" && { color: colors.bg },
            variant === "danger" && { color: colors.white },
          ]}
        >
          {label}
        </Text>
      )}
    </Pressable>
  );
}

export function Field({
  label,
  hint,
  ...props
}: TextInputProps & { label: string; hint?: string }) {
  return (
    <View style={styles.field}>
      <Text style={styles.fieldLabel}>{label}</Text>
      <TextInput
        placeholderTextColor={colors.faint}
        autoCapitalize="none"
        autoCorrect={false}
        style={styles.input}
        {...props}
      />
      {hint ? <Text style={styles.fieldHint}>{hint}</Text> : null}
    </View>
  );
}

export function Row({
  label,
  value,
  valueColor,
  bold = false,
}: {
  label: string;
  value: string;
  valueColor?: string;
  bold?: boolean;
}) {
  return (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={[styles.rowValue, bold && styles.rowValueBold, valueColor ? { color: valueColor } : null]}>
        {value}
      </Text>
    </View>
  );
}

export function SectionTitle({ children, right }: { children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <View style={styles.sectionTitleRow}>
      <Text style={styles.sectionTitle}>{children}</Text>
      {right}
    </View>
  );
}

export function Badge({ label, tone = "neutral" }: { label: string; tone?: "neutral" | "up" | "down" | "warning" | "info" }) {
  const toneColor =
    tone === "up"
      ? colors.up
      : tone === "down"
        ? colors.down
        : tone === "warning"
          ? colors.warning
          : tone === "info"
            ? colors.accent
            : colors.muted;
  return (
    <View style={[styles.badge, { borderColor: toneColor }]}>
      <Text style={[styles.badgeText, { color: toneColor }]}>{label.toUpperCase()}</Text>
    </View>
  );
}

export function SimulatedBadge() {
  return (
    <View style={styles.simulated}>
      <Text style={styles.simulatedText}>SIMULATED MONEY</Text>
    </View>
  );
}

export function Banner({ text, tone = "error" }: { text: string | null; tone?: "error" | "notice" }) {
  if (!text) return null;
  return (
    <View style={[styles.banner, tone === "error" ? styles.bannerError : styles.bannerNotice]}>
      <Text style={[styles.bannerText, { color: tone === "error" ? colors.down : colors.up }]}>{text}</Text>
    </View>
  );
}

export function Empty({ title, detail }: { title: string; detail?: string }) {
  return (
    <View style={styles.empty}>
      <Text style={styles.emptyTitle}>{title}</Text>
      {detail ? <Text style={styles.emptyDetail}>{detail}</Text> : null}
    </View>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <View style={styles.loading}>
      <ActivityIndicator color={colors.accent} />
      <Text style={styles.loadingText}>{label}</Text>
    </View>
  );
}

export function Divider() {
  return <View style={styles.divider} />;
}

/// Candles are drawn with plain Views instead of adding a native SVG dependency to a
/// first release. The geometry is the only thing that matters: wick from high to low,
/// body from open to close, coloured by direction.
export function CandleChart({ data, height = 180 }: { data: Candle[]; height?: number }) {
  const [width, setWidth] = React.useState(0);
  if (data.length === 0) return <Empty title="No candles yet" detail="The simulator has not printed a bar for this range." />;

  const highs = data.map((candle) => Number(candle.high ?? candle.close));
  const lows = data.map((candle) => Number(candle.low ?? candle.close));
  const max = Math.max(...highs);
  const min = Math.min(...lows);
  const range = max - min || 1;
  const slot = width > 0 ? width / data.length : 0;
  const bodyWidth = Math.max(1.5, slot * 0.62);
  const y = (value: number) => ((max - value) / range) * (height - 8);

  return (
    <View style={{ height }} onLayout={(event) => setWidth(event.nativeEvent.layout.width)}>
      {width > 0 &&
        data.map((candle, index) => {
          const open = Number(candle.open ?? candle.close);
          const close = Number(candle.close);
          const high = y(Number(candle.high ?? close));
          const low = y(Number(candle.low ?? close));
          const bodyTop = Math.min(y(open), y(close));
          const bodyHeight = Math.max(1, Math.abs(y(open) - y(close)));
          const up = close >= open;
          const left = index * slot + (slot - bodyWidth) / 2;
          const wickLeft = index * slot + slot / 2 - 0.5;
          return (
            <React.Fragment key={`${candle.open_time}-${index}`}>
              <View
                style={{
                  position: "absolute",
                  left: wickLeft,
                  top: high,
                  width: 1,
                  height: Math.max(1, low - high),
                  backgroundColor: up ? colors.up : colors.down,
                  opacity: 0.7,
                }}
              />
              <View
                style={{
                  position: "absolute",
                  left,
                  top: bodyTop,
                  width: bodyWidth,
                  height: bodyHeight,
                  backgroundColor: up ? colors.up : colors.down,
                  borderRadius: 1,
                }}
              />
            </React.Fragment>
          );
        })}
    </View>
  );
}

export function Sparkline({ values, height = 34 }: { values: number[]; height?: number }) {
  const [width, setWidth] = React.useState(0);
  if (values.length < 2) return <View style={{ height }} />;
  const max = Math.max(...values);
  const min = Math.min(...values);
  const range = max - min || 1;
  const slot = width > 0 ? width / values.length : 0;
  const up = values[values.length - 1] >= values[0];
  return (
    <View style={{ height }} onLayout={(event) => setWidth(event.nativeEvent.layout.width)}>
      {width > 0 &&
        values.map((value, index) => {
          const barHeight = Math.max(2, ((value - min) / range) * (height - 4));
          return (
            <View
              key={index}
              style={{
                position: "absolute",
                left: index * slot,
                bottom: 0,
                width: Math.max(1, slot * 0.6),
                height: barHeight,
                backgroundColor: up ? colors.up : colors.down,
                opacity: 0.55,
              }}
            />
          );
        })}
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  grow: { flexGrow: 1 },
  scrollContent: { flexGrow: 1, paddingBottom: spacing.xxl },
  padded: { paddingHorizontal: spacing.lg, paddingTop: spacing.md, gap: spacing.lg },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  button: {
    minHeight: 48,
    borderRadius: radius.md,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.lg,
  },
  buttonCompact: { minHeight: 38, paddingHorizontal: spacing.md },
  buttonPrimary: { backgroundColor: colors.accent },
  buttonSecondary: { backgroundColor: colors.surfaceAlt, borderWidth: 1, borderColor: colors.border },
  buttonDanger: { backgroundColor: "#B3261E" },
  buttonGhost: { backgroundColor: "transparent" },
  buttonDimmed: { opacity: 0.6 },
  buttonLabel: { ...type.body, fontWeight: "700", color: colors.text },
  field: { gap: spacing.xs },
  fieldLabel: { ...type.label, color: colors.muted, textTransform: "uppercase" },
  input: {
    minHeight: 48,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surfaceAlt,
    color: colors.text,
    paddingHorizontal: spacing.md,
    fontSize: 16,
  },
  fieldHint: { fontSize: 12, color: colors.faint },
  row: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingVertical: 6 },
  rowLabel: { ...type.body, color: colors.muted },
  rowValue: { ...type.body, color: colors.text, fontVariant: ["tabular-nums"] },
  rowValueBold: { fontWeight: "700" },
  sectionTitleRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: spacing.xs,
  },
  sectionTitle: { ...type.title, color: colors.text },
  badge: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
    alignSelf: "flex-start",
  },
  badgeText: { fontSize: 10, fontWeight: "700", letterSpacing: 0.6 },
  simulated: {
    alignSelf: "flex-start",
    backgroundColor: colors.accentSoft,
    borderRadius: radius.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
  },
  simulatedText: { fontSize: 10, fontWeight: "800", letterSpacing: 0.8, color: colors.accent },
  banner: { borderRadius: radius.sm, borderWidth: 1, padding: spacing.md },
  bannerError: { borderColor: "#5A2530", backgroundColor: "#2A1218" },
  bannerNotice: { borderColor: "#1E4436", backgroundColor: "#0F241C" },
  bannerText: { fontSize: 13, lineHeight: 19 },
  empty: { paddingVertical: spacing.xl, alignItems: "center", gap: spacing.xs },
  emptyTitle: { ...type.body, fontWeight: "600", color: colors.text },
  emptyDetail: { fontSize: 13, color: colors.muted, textAlign: "center" },
  loading: { paddingVertical: spacing.xl, alignItems: "center", gap: spacing.sm },
  loadingText: { color: colors.muted, fontSize: 13 },
  divider: { height: 1, backgroundColor: colors.border },
});
