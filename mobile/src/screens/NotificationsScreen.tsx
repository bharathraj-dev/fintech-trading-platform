import { useCallback, useEffect, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { colors, spacing, type } from "../theme";
import type { NotificationItem } from "../types";
import { Banner, Empty, Loading, Screen, SectionTitle } from "../ui";

function when(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function NotificationsScreen({ onBack }: { onBack: () => void }) {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const feed = await api.notifications(50);
      setItems(feed.notifications);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load notifications");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Screen scroll={false}>
      <View style={styles.header}>
        <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={onBack} hitSlop={8}>
          <Text style={styles.back}>‹ Back</Text>
        </Pressable>
        <SectionTitle>Notifications</SectionTitle>
        <Text style={styles.subtitle}>Order, fill and risk events from your own account</Text>
      </View>

      <Banner text={error} />

      {loading ? (
        <Loading label="Loading notifications" />
      ) : (
        <FlatList
          style={styles.flat}
          data={items}
          keyExtractor={(item) => item.id}
          refreshing={refreshing}
          onRefresh={() => {
            setRefreshing(true);
            void load();
          }}
          renderItem={({ item }) => (
            <View style={styles.entry}>
              <View style={styles.entryMain}>
                <View style={styles.entryHead}>
                  <Text style={styles.entryTitle}>{item.title || item.event_type}</Text>
                  <Text style={styles.entryDate}>{when(item.created_at)}</Text>
                </View>
                {item.message ? <Text style={styles.entryBody}>{item.message}</Text> : null}
              </View>
            </View>
          )}
          ListEmptyComponent={<Empty title="Nothing yet" detail="Fills and risk events will appear here." />}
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
  flat: { flex: 1 },
  entry: { paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.border, gap: 4 },
  entryMain: { flex: 1, gap: 3 },
  entryHead: { flexDirection: "row", justifyContent: "space-between", gap: spacing.sm },
  entryTitle: { ...type.body, color: colors.text, flex: 1 },
  entryDate: { ...type.caption, color: colors.faint },
  entryBody: { ...type.caption, color: colors.muted },
  list: { paddingBottom: spacing.xl },
});