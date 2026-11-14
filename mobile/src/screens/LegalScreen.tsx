import { useEffect, useState } from "react";
import { ActivityIndicator, Linking, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { getBaseUrl } from "../session";
import { colors, spacing, type } from "../theme";
import type { LegalPath } from "../types";
import { Banner, Button, Screen, SectionTitle } from "../ui";

const TITLES: Record<LegalPath, string> = {
  "/privacy": "Privacy policy",
  "/terms": "Terms of use",
  "/support": "Support",
};

export function LegalScreen({ path, onBack }: { path: LegalPath; onBack: () => void }) {
  const [body, setBody] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setBody(null);
    setError(null);
    api
      .legalDocument(path)
      .then((text) => {
        if (active) setBody(text);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load the document");
      });
    return () => {
      active = false;
    };
  }, [path]);

  const url = `${getBaseUrl()}${path}`;

  return (
    <Screen scroll={false}>
      <View style={styles.header}>
        <Pressable onPress={onBack} accessibilityRole="button" style={styles.back}>
          <Text style={styles.backText}>‹ Back</Text>
        </Pressable>
        <SectionTitle>{TITLES[path]}</SectionTitle>
        <Text style={styles.url} numberOfLines={1}>
          {url}
        </Text>
      </View>
      {error ? (
        <View style={styles.body}>
          <Banner text={error} />
          <Button label="Open in browser" variant="secondary" onPress={() => Linking.openURL(url)} />
        </View>
      ) : body === null ? (
        <View style={styles.loading}>
          <ActivityIndicator color={colors.accent} />
          <Text style={styles.loadingText}>Loading the published document</Text>
        </View>
      ) : (
        <ScrollView contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
          <Text style={styles.document}>{body}</Text>
          <Text style={styles.note}>
            This is the same document the web platform serves, so the app never shows an outdated
            policy.
          </Text>
          <Button label="Open in browser" variant="secondary" onPress={() => Linking.openURL(url)} />
        </ScrollView>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: { paddingHorizontal: spacing.lg, paddingTop: spacing.md, gap: spacing.xs },
  back: { alignSelf: "flex-start", paddingVertical: spacing.xs },
  backText: { color: colors.accent, ...type.body, fontWeight: "600" },
  url: { color: colors.faint, fontSize: 11 },
  body: { padding: spacing.lg, gap: spacing.lg, paddingBottom: spacing.xxl },
  document: { color: colors.text, fontSize: 14, lineHeight: 22 },
  note: { color: colors.faint, fontSize: 11, lineHeight: 16 },
  loading: { padding: spacing.xxl, alignItems: "center", gap: spacing.sm },
  loadingText: { color: colors.muted, fontSize: 13 },
});
