import { useCallback, useEffect, useRef, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { createMarketSocket, type MarketMessage, type SocketState } from "../socket";
import { colors, formatMoney, formatPercent, signedColor, spacing, type } from "../theme";
import type { Candle, Instrument } from "../types";
import { Banner, Button, CandleChart, Card, Field, Row, Screen, SectionTitle, SimulatedBadge } from "../ui";

const INTERVALS = ["1m", "5m", "1h", "1d"] as const;

export function InstrumentScreen({
  instrument,
  onBack,
  onOrderPlaced,
}: {
  instrument: Instrument;
  onBack: () => void;
  onOrderPlaced: () => void;
}) {
  const [interval, setInterval] = useState<(typeof INTERVALS)[number]>("1m");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [lastPrice, setLastPrice] = useState<string | undefined>(instrument.last_price);
  const [socketState, setSocketState] = useState<SocketState>("connecting");
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [orderType, setOrderType] = useState<"market" | "limit">("limit");
  const [quantity, setQuantity] = useState("");
  const [limitPrice, setLimitPrice] = useState(instrument.last_price ?? "");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    setCandles([]);
    api
      .candles(instrument.instrument_id, interval, 120)
      .then((rows) => active && setCandles(rows))
      .catch(() => active && setCandles([]));
    return () => {
      active = false;
    };
  }, [instrument.instrument_id, interval]);

  useEffect(() => {
    const dispose = createMarketSocket(
      (message: MarketMessage) => {
        if (message.instrument_id && message.instrument_id !== instrument.instrument_id) return;
        if (typeof message.last_price === "string") setLastPrice(message.last_price);
      },
      setSocketState,
      [instrument.instrument_id],
    );
    return dispose;
  }, [instrument.instrument_id]);

  const submit = useCallback(async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const order = await api.createOrder({
        instrument_id: instrument.instrument_id,
        side,
        type: orderType,
        quantity: quantity.trim(),
        ...(orderType === "limit" ? { limit_price: limitPrice.trim() } : {}),
      });
      setNotice(
        order.state === "rejected"
          ? "The book rejected this order; no fills were recorded."
          : `${side.toUpperCase()} ${order.quantity} ${instrument.symbol} accepted (${order.state.replace("_", " ")}).`,
      );
      setQuantity("");
      onOrderPlaced();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Order submission failed");
    } finally {
      if (mounted.current) setBusy(false);
    }
  }, [side, orderType, quantity, limitPrice, instrument, onOrderPlaced]);

  const change = Number(instrument.price_change_24h ?? 0);
  const canSubmit =
    Number(quantity) > 0 && (orderType === "market" || Number(limitPrice) > 0) && !busy;

  return (
    <Screen>
      <Pressable onPress={onBack} accessibilityRole="button" style={styles.back}>
        <Text style={styles.backText}>‹ Markets</Text>
      </Pressable>

      <View style={styles.headerRow}>
        <View>
          <Text style={styles.symbol}>{instrument.symbol}</Text>
          <Text style={styles.venue}>
            {instrument.base_asset} / {instrument.quote_asset} · {socketState}
          </Text>
        </View>
        <View style={styles.priceBlock}>
          <Text style={styles.price}>{formatMoney(lastPrice)}</Text>
          <Text style={[styles.change, { color: signedColor(change) }]}>
            {formatPercent(instrument.price_change_24h)}
          </Text>
        </View>
      </View>

      <SimulatedBadge />

      <Card>
        <View style={styles.intervalRow}>
          {INTERVALS.map((value) => (
            <Pressable
              key={value}
              onPress={() => setInterval(value)}
              style={[styles.interval, interval === value && styles.intervalActive]}
            >
              <Text style={[styles.intervalText, interval === value && styles.intervalTextActive]}>
                {value.toUpperCase()}
              </Text>
            </Pressable>
          ))}
        </View>
        <CandleChart data={candles} />
        <Row label="Best bid" value={formatMoney(instrument.bid_price)} />
        <Row label="Best ask" value={formatMoney(instrument.ask_price)} />
        <Row label="24h volume" value={formatMoney(instrument.volume_24h, 0)} />
      </Card>

      <SectionTitle>Order ticket</SectionTitle>
      <Card>
        <View style={styles.sideRow}>
          <Pressable
            onPress={() => setSide("buy")}
            style={[styles.side, side === "buy" && styles.sideBuy]}
          >
            <Text style={[styles.sideText, side === "buy" && styles.sideTextActive]}>BUY</Text>
          </Pressable>
          <Pressable
            onPress={() => setSide("sell")}
            style={[styles.side, side === "sell" && styles.sideSell]}
          >
            <Text style={[styles.sideText, side === "sell" && styles.sideTextActive]}>SELL</Text>
          </Pressable>
        </View>

        <View style={styles.sideRow}>
          <Pressable
            onPress={() => setOrderType("market")}
            style={[styles.typeChip, orderType === "market" && styles.typeChipActive]}
          >
            <Text style={styles.typeText}>Market</Text>
          </Pressable>
          <Pressable
            onPress={() => setOrderType("limit")}
            style={[styles.typeChip, orderType === "limit" && styles.typeChipActive]}
          >
            <Text style={styles.typeText}>Limit</Text>
          </Pressable>
        </View>

        <Field
          label={`Quantity (${instrument.base_asset})`}
          value={quantity}
          onChangeText={setQuantity}
          keyboardType="decimal-pad"
          placeholder="0.00"
        />
        {orderType === "limit" ? (
          <Field
            label={`Limit price (${instrument.quote_asset})`}
            value={limitPrice}
            onChangeText={setLimitPrice}
            keyboardType="decimal-pad"
            placeholder="0.00"
          />
        ) : null}

        <Banner text={error} />
        <Banner text={notice} tone="notice" />

        <Button
          label={`${side === "buy" ? "Buy" : "Sell"} ${instrument.symbol}`}
          onPress={submit}
          loading={busy}
          disabled={!canSubmit}
        />
        <Text style={styles.disclaimer}>
          Simulated order. Fills are recorded against the platform's own order book and cannot be
          withdrawn as currency.
        </Text>
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  back: { paddingVertical: spacing.xs, alignSelf: "flex-start" },
  backText: { color: colors.accent, ...type.body, fontWeight: "600" },
  headerRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-end" },
  symbol: { ...type.hero, color: colors.text },
  venue: { color: colors.faint, fontSize: 12, textTransform: "capitalize" },
  priceBlock: { alignItems: "flex-end" },
  price: { ...type.title, color: colors.text, fontVariant: ["tabular-nums"] },
  change: { fontSize: 13, fontWeight: "600" },
  intervalRow: { flexDirection: "row", gap: spacing.sm, marginBottom: spacing.sm },
  interval: { paddingHorizontal: spacing.md, paddingVertical: 6, borderRadius: 999, backgroundColor: colors.surfaceAlt },
  intervalActive: { backgroundColor: colors.accentSoft },
  intervalText: { fontSize: 11, fontWeight: "700", color: colors.muted },
  intervalTextActive: { color: colors.accent },
  sideRow: { flexDirection: "row", gap: spacing.sm },
  side: {
    flex: 1,
    minHeight: 44,
    borderRadius: 10,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
  },
  sideBuy: { backgroundColor: "#0F2A20", borderColor: colors.up },
  sideSell: { backgroundColor: "#2A1218", borderColor: colors.down },
  sideText: { fontWeight: "800", letterSpacing: 1, color: colors.muted },
  sideTextActive: { color: colors.text },
  typeChip: {
    flex: 1,
    minHeight: 36,
    borderRadius: 8,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surfaceAlt,
  },
  typeChipActive: { backgroundColor: colors.accentSoft },
  typeText: { fontSize: 13, fontWeight: "600", color: colors.text },
  disclaimer: { fontSize: 11, lineHeight: 16, color: colors.faint },
});
