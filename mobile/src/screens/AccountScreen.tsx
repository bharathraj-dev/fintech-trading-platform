import { useCallback, useEffect, useState } from "react";
import { Modal, Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { getSession } from "../session";
import { colors, radius, spacing, type } from "../theme";
import type { KycStatus, UserProfile } from "../types";
import { Badge, Banner, Button, Card, Field, Row, Screen, SectionTitle } from "../ui";

export function AccountScreen({
  onSignOut,
  onOpenLegal,
  onOpenAssistant,
  onOpenLearn,
  onOpenHistory,
  onOpenFunding,
  onOpenNotifications,
}: {
  onSignOut: () => void;
  onOpenLegal: (path: "/privacy" | "/terms" | "/support") => void;
  onOpenAssistant: () => void;
  onOpenLearn: () => void;
  onOpenHistory: () => void;
  onOpenFunding: () => void;
  onOpenNotifications: () => void;
}) {
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [kyc, setKyc] = useState<KycStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const sessionUser = getSession()?.user;

  const load = useCallback(async () => {
    try {
      const [nextProfile, nextKyc] = await Promise.all([
        api.profile(),
        api.kycStatus().catch(() => null),
      ]);
      setProfile(nextProfile);
      setKyc(nextKyc);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load the account");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function confirmDelete() {
    setBusy(true);
    setDeleteError(null);
    try {
      await api.deleteAccount(password);
      setDeleteOpen(false);
      onSignOut();
    } catch (cause) {
      setDeleteError(cause instanceof Error ? cause.message : "Could not delete the account");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen>
      <SectionTitle>Account</SectionTitle>
      <Banner text={error} />

      <Card>
        <Row label="Username" value={profile?.username || sessionUser?.username || "—"} />
        <Row label="Email" value={profile?.email || sessionUser?.email || "—"} />
        <Row label="Display name" value={profile?.display_name || "Not set"} />
        <Row label="Role" value={profile?.role || sessionUser?.role || "trader"} />
        <View style={styles.rowInline}>
          <Text style={styles.rowLabel}>Email verified</Text>
          <Badge
            label={sessionUser?.email_verified_at ? "verified" : "unverified"}
            tone={sessionUser?.email_verified_at ? "up" : "warning"}
          />
        </View>
      </Card>

      <SectionTitle>Identity</SectionTitle>
      <Card>
        <View style={styles.rowInline}>
          <Text style={styles.rowLabel}>KYC status</Text>
          <Badge
            label={kyc?.kyc_status || profile?.kyc_status || "unverified"}
            tone={
              (kyc?.kyc_status || profile?.kyc_status) === "verified"
                ? "up"
                : (kyc?.kyc_status || profile?.kyc_status) === "rejected"
                  ? "down"
                  : "warning"
            }
          />
        </View>
        {kyc?.submission ? (
          <>
            <Row label="Submitted" value={kyc.submission.legal_name} />
            <Row label="Document" value={`${kyc.submission.document_type} ····${kyc.submission.document_last4}`} />
          </>
        ) : (
          <Text style={styles.note}>
            Identity verification is optional for simulated trading unless the operator turns the
            KYC gate on. Submit documents from the web console when it is required.
          </Text>
        )}
      </Card>

      <SectionTitle>Assistant</SectionTitle>
      <Card>
        <Text style={styles.note}>
          Ask what happened in your own account. Answers are built from your positions, orders and
          simulated balances.
        </Text>
        <Button label="Open assistant" variant="secondary" compact onPress={onOpenAssistant} />
      </Card>

      <SectionTitle>Learning & records</SectionTitle>
      <Card>
        <NavRow label="Learn" onPress={onOpenLearn} />
        <NavRow label="Price history" onPress={onOpenHistory} />
        <NavRow label="Funding" onPress={onOpenFunding} />
        <NavRow label="Notifications" onPress={onOpenNotifications} />
      </Card>

      <SectionTitle>Legal & support</SectionTitle>
      <Card>
        <NavRow label="Privacy policy" onPress={() => onOpenLegal("/privacy")} />
        <NavRow label="Terms of use" onPress={() => onOpenLegal("/terms")} />
        <NavRow label="Support" onPress={() => onOpenLegal("/support")} />
      </Card>

      <SectionTitle>Session</SectionTitle>
      <Card>
        <Button label="Sign out" variant="secondary" onPress={onSignOut} />
        <Button label="Delete account" variant="danger" onPress={() => setDeleteOpen(true)} />
        <Text style={styles.note}>
          Deleting closes the account, cancels resting orders and signs every device out. Simulated
          balances and ledger entries are retained because reversing settled double-entry rows would
          break the ledger's balance invariant.
        </Text>
      </Card>

      <Text style={styles.version}>Northstar 1.0.0 · paper trading only</Text>

      <Modal visible={deleteOpen} transparent animationType="fade" onRequestClose={() => setDeleteOpen(false)}>
        <View style={styles.modalBackdrop}>
          <View style={styles.modal}>
            <Text style={styles.modalTitle}>Delete account?</Text>
            <Text style={styles.modalBody}>
              This cannot be undone. Re-enter your password to confirm.
            </Text>
            <Field
              label="Password"
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              placeholder="••••••••"
            />
            <Banner text={deleteError} />
            <Button
              label="Permanently delete"
              variant="danger"
              loading={busy}
              disabled={!password}
              onPress={confirmDelete}
            />
            <Button
              label="Keep my account"
              variant="ghost"
              compact
              onPress={() => {
                setDeleteOpen(false);
                setPassword("");
                setDeleteError(null);
              }}
            />
          </View>
        </View>
      </Modal>
    </Screen>
  );
}

function NavRow({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [styles.navRow, pressed && { opacity: 0.6 }]}>
      <Text style={styles.navLabel}>{label}</Text>
      <Text style={styles.navChevron}>›</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  rowInline: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingVertical: 6 },
  rowLabel: { ...type.body, color: colors.muted },
  note: { fontSize: 12, lineHeight: 18, color: colors.faint },
  navRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: spacing.md,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  navLabel: { ...type.body, color: colors.text },
  navChevron: { color: colors.faint, fontSize: 20 },
  version: { textAlign: "center", color: colors.faint, fontSize: 11, marginTop: spacing.sm },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.75)",
    justifyContent: "center",
    padding: spacing.lg,
  },
  modal: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  modalTitle: { ...type.title, color: colors.text },
  modalBody: { color: colors.muted, fontSize: 13, lineHeight: 19 },
});
