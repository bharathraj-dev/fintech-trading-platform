import { useCallback, useEffect, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { colors, formatMoney, formatQuantity, radius, spacing, type } from "../theme";
import type { Balance, FundingTransaction } from "../types";
import { Badge, Banner, Button, Card, Empty, Field, Loading, Row, Screen, SectionTitle, SimulatedBadge } from "../ui";

const STATUS_TONE: Record<string, "up" | "down" | "warning" | "info" | "neutral"> = {
  completed: "up",
  pending: "warning",
  failed: "down",
  cancelled: "neutral",
};

export function FundingScreen({ onBack }: { onBack: () => void }) {
  const [balances, setBalances] = useState<Balance[]>([]);
  const [history, setHistory] = useState<FundingTransaction[]>([]);
  const [asset, setAsset] = useState("USD");
  const [amount, setAmount] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [nextBalances, nextHistory] = await Promise.all([api.balances(), api.fundingHistory()]);
      setBalances(nextBalances);
      setHistory(nextHistory);
      setAsset(nextBalances[0]?.asset ?? "USD");
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load funding");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function submit() {
    const parsed = Number(amount);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setError("Enter an amount greater than zero");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.deposit(asset, parsed.toFixed(2));
      setAmount("");
      setNotice("Deposit credited. This is simulated money.");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not complete the deposit");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen scroll={false}>
      <View style={styles.header}>
        <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={onBack} hitSlop={8}>
          <Text style={styles.back}>‹ Back</Text>
        </Pressable>
        <SectionTitle right={<SimulatedBadge />}>Funding</SectionTitle>
        <Text style={styles.subtitle}>Simulated credits only · no real payment details are accepted</Text>
      </View>

      <Banner text={error} />
      <Banner text={notice} tone="notice" />

      {loading ? (
        <Loading label="Loading balances" />
      ) : (
        <FlatList
          style={styles.flat}
          data={history}
          keyExtractor={(item) => item.id}
          ListHeaderComponent={
            <View style={{ gap: spacing.md }}>
              <Card>
                <Text style={styles.label}>Balances</Text>
                {balances.length === 0 ? (
                  <Text style={styles.subtitle}>No wallet yet.</Text>
                ) : (
                  balances.map((balance) => (
                    <View key={balance.asset} style={{ gap: 2 }}>
                      <Row label={`${balance.asset} available`} value={formatMoney(balance.available)} bold />
                      <Text style={styles.hint}>{formatQuantity(balance.locked)} locked against resting orders</Text>
                    </View>
                  ))
                )}
              </Card>

              <Card>
                <Text style={styles.label}>Add simulated credits</Text>
                <Field
                  label="Amount"
                  value={amount}
                  onChangeText={setAmount}
                  keyboardType="decimal-pad"
                  placeholder="10000.00"
                  autoComplete="off"
                />
                <Text style={styles.hint}>Credited to {asset}. Deposits settle immediately.</Text>
                <Button label="Deposit" onPress={() => void submit()} loading={busy} disabled={busy} />
              </Card>

              <Text style={styles.label}>History</Text>
            </View>
          }
          renderItem={({ item }) => (
            <View style={styles.entry}>
              <View style={styles.entryMain}>
                <Text style={styles.entryTitle}>
                  {item.direction} {formatQuantity(item.amount)} {item.asset}
                </Text>
                <Text style={styles.entryDate}>{item.created_at?.slice(0, 19).replace("T", " ") ?? "—"}</Text>
              </View>
              <Badge label={item.status} tone={STATUS_TONE[item.status] ?? "neutral"} />
            </View>
          )}
          ListEmptyComponent={<Empty title="No funding yet" detail="Deposits and withdrawals appear here." />}
          contentContainerStyle={styles.list}
        />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: { gap: spacing.xs, marginBottom: spacing.md },
  back: { ...type.label, color: colors.accent },
  subtitle: { ...type.body, color: colors.muted },
  label: { ...type.label, color: colors.faint, marginBottom: spacing.xs },
  hint: { ...type.caption, color: colors.faint, marginBottom: spacing.sm },
  entry: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    borderRadius: radius.sm,
  },
  entryMain: { flex: 1, gap: 2 },
  entryTitle: { ...type.body, color: colors.text },
  entryDate: { ...type.caption, color: colors.faint },
  list: { gap: spacing.sm, paddingBottom: spacing.xl },
  flat: { flex: 1 },
});