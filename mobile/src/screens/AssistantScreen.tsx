import { useEffect, useRef, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type ScrollViewInstance,
} from "react-native";

import { api } from "../api";
import { colors, radius, spacing } from "../theme";
import { Banner, Screen, SectionTitle, SimulatedBadge } from "../ui";

type Message = { id: string; role: "user" | "assistant"; text: string };

export function AssistantScreen() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scroller = useRef<ScrollViewInstance>(null);

  useEffect(() => {
    api
      .suggestions()
      .then(setSuggestions)
      .catch(() => setSuggestions(["What is my balance?", "Show my recent orders"]));
  }, []);

  async function ask(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    setDraft("");
    setError(null);
    setMessages((current) => [...current, { id: `u-${Date.now()}`, role: "user", text }]);
    setBusy(true);
    try {
      const reply = await api.chat(text);
      setMessages((current) => [
        ...current,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          text: `${reply.answer}\n\nvia ${reply.provider} · intent ${reply.intent}`,
        },
      ]);
      if (reply.suggestions.length > 0) setSuggestions(reply.suggestions);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The assistant could not answer");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen scroll={false}>
      <KeyboardAvoidingView
        style={styles.grow}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={80}
      >
        <View style={styles.header}>
          <SectionTitle>Assistant</SectionTitle>
          <SimulatedBadge />
        </View>
        <ScrollView
          ref={scroller}
          style={styles.grow}
          contentContainerStyle={styles.thread}
          onContentSizeChange={() => scroller.current?.scrollToEnd({ animated: true })}
          keyboardShouldPersistTaps="handled"
        >
          {messages.length === 0 ? (
            <Text style={styles.intro}>
              Ask about your own simulated account — balances, orders, fills, positions or how the
              platform works. The assistant never writes and never sees another trader's rows.
            </Text>
          ) : (
            messages.map((message) => (
              <View
                key={message.id}
                style={[styles.bubble, message.role === "user" ? styles.bubbleUser : styles.bubbleAssistant]}
              >
                <Text style={message.role === "user" ? styles.userText : styles.assistantText}>
                  {message.text}
                </Text>
              </View>
            ))
          )}
          {busy ? <Text style={styles.thinking}>Thinking…</Text> : null}
          <Banner text={error} />
        </ScrollView>

        <View style={styles.suggestions}>
          {suggestions.slice(0, 3).map((suggestion) => (
            <Pressable key={suggestion} onPress={() => ask(suggestion)} style={styles.chip}>
              <Text style={styles.chipText}>{suggestion}</Text>
            </Pressable>
          ))}
        </View>

        <View style={styles.composer}>
          <TextInput
            value={draft}
            onChangeText={setDraft}
            placeholder="Ask about your account…"
            placeholderTextColor={colors.faint}
            style={styles.input}
            multiline
            maxLength={2000}
          />
          <Pressable
            onPress={() => ask(draft)}
            disabled={!draft.trim() || busy}
            style={({ pressed }) => [styles.send, (pressed || !draft.trim()) && { opacity: 0.5 }]}
          >
            <Text style={styles.sendText}>Send</Text>
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  grow: { flex: 1 },
  header: { paddingHorizontal: spacing.lg, paddingTop: spacing.md, gap: spacing.sm },
  thread: { padding: spacing.lg, gap: spacing.md },
  intro: { color: colors.muted, fontSize: 13, lineHeight: 20 },
  bubble: { borderRadius: radius.md, padding: spacing.md, maxWidth: "92%" },
  bubbleUser: { backgroundColor: colors.accentSoft, alignSelf: "flex-end" },
  bubbleAssistant: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border },
  userText: { color: colors.text, fontSize: 14, lineHeight: 20 },
  assistantText: { color: colors.text, fontSize: 14, lineHeight: 20 },
  thinking: { color: colors.faint, fontSize: 12 },
  suggestions: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm, paddingHorizontal: spacing.lg },
  chip: {
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    borderRadius: radius.pill,
    paddingHorizontal: spacing.md,
    paddingVertical: 6,
  },
  chipText: { color: colors.muted, fontSize: 12 },
  composer: {
    flexDirection: "row",
    alignItems: "flex-end",
    gap: spacing.sm,
    padding: spacing.lg,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  input: {
    flex: 1,
    minHeight: 44,
    maxHeight: 120,
    borderRadius: radius.md,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.border,
    color: colors.text,
    paddingHorizontal: spacing.md,
    paddingTop: 12,
    fontSize: 15,
  },
  send: {
    minHeight: 44,
    paddingHorizontal: spacing.lg,
    borderRadius: radius.md,
    backgroundColor: colors.accent,
    alignItems: "center",
    justifyContent: "center",
  },
  sendText: { color: colors.bg, fontWeight: "700" },
});
