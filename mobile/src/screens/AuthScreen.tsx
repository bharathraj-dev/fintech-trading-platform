import { useState } from "react";
import { KeyboardAvoidingView, Platform, StyleSheet, Text, View } from "react-native";

import { api } from "../api";
import { getBaseUrl, setBaseUrl, type Session } from "../session";
import { colors, spacing, type } from "../theme";
import { Banner, Button, Field, Screen, SimulatedBadge } from "../ui";

export function AuthScreen({ onAuthenticated }: { onAuthenticated: (session: Session) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [server, setServer] = useState(getBaseUrl());
  const [showServer, setShowServer] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      if (server.trim()) setBaseUrl(server.trim());
      if (mode === "login") {
        await api.login(email.trim(), password);
      } else {
        await api.register(username.trim(), email.trim(), password);
      }
      const session = await refreshSessionFromDisk();
      if (session) onAuthenticated(session);
      else setError("Signed in, but the session could not be stored on this device.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen scroll>
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined} style={styles.grow}>
        <View style={styles.brand}>
          <Text style={styles.mark}>✦</Text>
          <Text style={styles.name}>NORTHSTAR</Text>
          <Text style={styles.tagline}>Practise trading with simulated money</Text>
          <SimulatedBadge />
        </View>

        <Text style={styles.heading}>{mode === "login" ? "Sign in" : "Create an account"}</Text>

        {mode === "register" ? (
          <Field
            label="Username"
            value={username}
            onChangeText={setUsername}
            placeholder="trader_pro"
            textContentType="username"
          />
        ) : null}
        <Field
          label="Email"
          value={email}
          onChangeText={setEmail}
          placeholder="you@example.com"
          keyboardType="email-address"
          textContentType="emailAddress"
        />
        <Field
          label="Password"
          value={password}
          onChangeText={setPassword}
          placeholder="••••••••"
          secureTextEntry
          textContentType={mode === "login" ? "password" : "newPassword"}
        />

        <Banner text={error} />

        <Button
          label={mode === "login" ? "Sign in" : "Create account"}
          onPress={submit}
          loading={busy}
          disabled={!email.trim() || !password || (mode === "register" && !username.trim())}
        />
        <Button
          label={mode === "login" ? "New here? Create an account" : "Already have an account? Sign in"}
          variant="ghost"
          compact
          onPress={() => {
            setError(null);
            setMode(mode === "login" ? "register" : "login");
          }}
        />

        <Button
          label={showServer ? "Hide server address" : "Server address"}
          variant="ghost"
          compact
          onPress={() => setShowServer((value) => !value)}
        />
        {showServer ? (
          <View style={styles.server}>
            <Field
              label="API base URL"
              value={server}
              onChangeText={setServer}
              placeholder="https://northstar.example"
              autoCapitalize="none"
              keyboardType="url"
              hint="Point this at the deployed edge. Production uses a public HTTPS hostname."
            />
          </View>
        ) : null}

        <Text style={styles.footer}>
          Nothing here is real money. You cannot deposit or withdraw currency, and prices come from
          the platform's own simulator.
        </Text>
      </KeyboardAvoidingView>
    </Screen>
  );
}

/// The session is written by the login/register call; read it back so one code path owns
/// the shape the app stores in memory.
async function refreshSessionFromDisk(): Promise<Session | null> {
  const { hydrate } = await import("../session");
  return hydrate();
}

const styles = StyleSheet.create({
  grow: { flex: 1, gap: spacing.md, justifyContent: "center" },
  brand: { alignItems: "flex-start", gap: spacing.sm, marginBottom: spacing.lg },
  mark: { fontSize: 40, color: colors.accent },
  name: { ...type.hero, color: colors.text, letterSpacing: 4 },
  tagline: { color: colors.muted, fontSize: 15 },
  heading: { ...type.title, color: colors.text, marginBottom: spacing.sm },
  server: { gap: spacing.sm },
  footer: { color: colors.faint, fontSize: 12, lineHeight: 18, marginTop: spacing.lg },
});
