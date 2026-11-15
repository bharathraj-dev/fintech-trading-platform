import { useState } from "react";
import { Linking, Pressable, StyleSheet, Text, View } from "react-native";

import { getBaseUrl } from "../session";
import { MOBILE_LESSONS } from "../learning";
import { colors, radius, spacing, type } from "../theme";
import { Card, Screen, SectionTitle, SimulatedBadge } from "../ui";

export function LearnScreen({ onBack }: { onBack: () => void }) {
  const [open, setOpen] = useState<string | null>(MOBILE_LESSONS[0]?.id ?? null);
  const totalMinutes = MOBILE_LESSONS.reduce((sum, lesson) => sum + lesson.minutes, 0);

  return (
    <Screen>
      <View style={styles.header}>
        <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={onBack} hitSlop={8}>
          <Text style={styles.back}>‹ Back</Text>
        </Pressable>
        <SectionTitle right={<SimulatedBadge />}>Learn</SectionTitle>
        <Text style={styles.subtitle}>
          {MOBILE_LESSONS.length} lessons · about {totalMinutes} minutes · written for someone who has never placed an order
        </Text>
      </View>

      {MOBILE_LESSONS.map((lesson, index) => {
        const expanded = open === lesson.id;
        return (
          <Card key={lesson.id}>
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ expanded }}
              onPress={() => setOpen(expanded ? null : lesson.id)}
              style={styles.toggle}
            >
              <View style={styles.toggleMain}>
                <Text style={styles.index}>{String(index + 1).padStart(2, "0")}</Text>
                <View style={styles.toggleText}>
                  <Text style={styles.title}>{lesson.title}</Text>
                  <Text style={styles.summary}>{lesson.summary}</Text>
                </View>
                <Text style={styles.minutes}>{lesson.minutes}m</Text>
              </View>
            </Pressable>

            {expanded ? (
              <View style={styles.body}>
                {lesson.body.map((paragraph) => (
                  <Text key={paragraph.slice(0, 32)} style={styles.paragraph}>
                    {paragraph}
                  </Text>
                ))}
                <Text style={styles.label}>Takeaways</Text>
                {lesson.takeaways.map((takeaway) => (
                  <View key={takeaway} style={styles.takeaway}>
                    <Text style={styles.bullet}>·</Text>
                    <Text style={styles.takeawayText}>{takeaway}</Text>
                  </View>
                ))}
              </View>
            ) : null}
          </Card>
        );
      })}

      <Card>
        <Text style={styles.label}>The full curriculum</Text>
        <Text style={styles.paragraph}>
          The web version carries the rest — spread and slippage arithmetic, why most people who trade lose, why cash
          gets locked, and how to keep a journal — alongside sixteen curated external resources.
        </Text>
        <Pressable
          accessibilityRole="link"
          onPress={() => void Linking.openURL(`${getBaseUrl()}/learn`)}
          style={styles.link}
        >
          <Text style={styles.linkLabel}>Open Learn in the browser →</Text>
        </Pressable>
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: { gap: spacing.xs, marginBottom: spacing.md },
  back: { ...type.label, color: colors.accent },
  subtitle: { ...type.body, color: colors.muted },
  toggle: { paddingVertical: spacing.xs },
  toggleMain: { flexDirection: "row", alignItems: "flex-start", gap: spacing.sm },
  toggleText: { flex: 1, gap: 3 },
  index: { ...type.label, color: colors.accent },
  title: { ...type.body, color: colors.text, fontWeight: "600" },
  summary: { ...type.caption, color: colors.muted },
  minutes: { ...type.caption, color: colors.faint },
  body: { marginTop: spacing.sm, gap: spacing.sm },
  paragraph: { ...type.caption, color: colors.muted, lineHeight: 19 },
  label: { ...type.label, color: colors.faint, marginTop: spacing.xs },
  takeaway: { flexDirection: "row", gap: spacing.xs },
  bullet: { ...type.caption, color: colors.accent },
  takeawayText: { ...type.caption, color: colors.muted, flex: 1 },
  link: {
    marginTop: spacing.sm,
    borderWidth: 1,
    borderColor: colors.accent,
    backgroundColor: colors.accentSoft,
    borderRadius: radius.sm,
    paddingVertical: spacing.sm,
    alignItems: "center",
  },
  linkLabel: { ...type.label, color: colors.accent, textTransform: "none" },
});