import { StatusBar } from "expo-status-bar";
import * as SplashScreen from "expo-splash-screen";
import { useEffect, useState } from "react";
import { ActivityIndicator, BackHandler, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import { api } from "./src/api";
import { AccountScreen } from "./src/screens/AccountScreen";
import { AssistantScreen } from "./src/screens/AssistantScreen";
import { AuthScreen } from "./src/screens/AuthScreen";
import { DashboardScreen } from "./src/screens/DashboardScreen";
import { InstrumentScreen } from "./src/screens/InstrumentScreen";
import { LegalScreen } from "./src/screens/LegalScreen";
import { MarketsScreen } from "./src/screens/MarketsScreen";
import { OrdersScreen } from "./src/screens/OrdersScreen";
import { PortfolioScreen } from "./src/screens/PortfolioScreen";
import { hydrate, onSessionExpired, type Session } from "./src/session";
import { colors, spacing, type } from "./src/theme";
import type { Instrument, LegalPath } from "./src/types";

/// The native splash stays up until the stored session has been read, so a signed-in
/// trader never sees the sign-in form flash before their tabs.
void SplashScreen.preventAutoHideAsync();

type TabKey = "home" | "markets" | "orders" | "assistant" | "account";

const TABS: { key: TabKey; label: string; glyph: string }[] = [
  { key: "home", label: "Home", glyph: "◈" },
  { key: "markets", label: "Markets", glyph: "⇅" },
  { key: "orders", label: "Orders", glyph: "≡" },
  { key: "assistant", label: "Assistant", glyph: "✦" },
  { key: "account", label: "Account", glyph: "○" },
];

export default function App() {
  const [booting, setBooting] = useState(true);
  const [session, setSession] = useState<Session | null>(null);
  const [tab, setTab] = useState<TabKey>("home");
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [legal, setLegal] = useState<LegalPath | null>(null);
  const [portfolioOpen, setPortfolioOpen] = useState(false);
  const [ordersRefresh, setOrdersRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    async function boot() {
      try {
        const restored = await hydrate();
        if (!active) return;
        if (restored) {
          setSession(restored);
          // A token that expired while the app was closed is rotated by the client; the
          // probe here only refreshes the cached profile and warms the dashboard.
          void api.me().catch(() => undefined);
        }
      } finally {
        if (active) {
          setBooting(false);
          void SplashScreen.hideAsync();
        }
      }
    }
    void boot();

    onSessionExpired(() => {
      setSession(null);
      setInstrument(null);
      setLegal(null);
      setPortfolioOpen(false);
      setTab("home");
    });
    return () => {
      active = false;
      onSessionExpired(null);
    };
  }, []);

  useEffect(() => {
    const subscription = BackHandler.addEventListener("hardwareBackPress", () => {
      if (instrument) {
        setInstrument(null);
        return true;
      }
      if (legal) {
        setLegal(null);
        return true;
      }
      if (portfolioOpen) {
        setPortfolioOpen(false);
        return true;
      }
      if (tab !== "home") {
        setTab("home");
        return true;
      }
      return false;
    });
    return () => subscription.remove();
  }, [instrument, legal, portfolioOpen, tab]);

  async function signOut() {
    await api.logout();
    setSession(null);
    setInstrument(null);
    setLegal(null);
    setPortfolioOpen(false);
    setTab("home");
  }

  let content: React.ReactElement;
  if (!session) {
    content = (
      <AuthScreen
        onAuthenticated={(next) => {
          setSession(next);
          setTab("home");
        }}
      />
    );
  } else if (instrument) {
    content = (
      <InstrumentScreen
        instrument={instrument}
        onBack={() => setInstrument(null)}
        onOrderPlaced={() => setOrdersRefresh((value) => value + 1)}
      />
    );
  } else if (legal) {
    content = <LegalScreen path={legal} onBack={() => setLegal(null)} />;
  } else if (portfolioOpen) {
    content = <PortfolioScreen />;
  } else {
    content = (
      <View style={styles.shell}>
        <View style={styles.tabContent}>
          {tab === "home" ? (
            <DashboardScreen
              onGoToMarkets={() => setTab("markets")}
              onOpenPortfolio={() => setPortfolioOpen(true)}
              onSignOut={signOut}
            />
          ) : tab === "markets" ? (
            <MarketsScreen onOpenInstrument={setInstrument} />
          ) : tab === "orders" ? (
            <OrdersScreen refreshKey={ordersRefresh} />
          ) : tab === "assistant" ? (
            <AssistantScreen />
          ) : (
            <AccountScreen
              onSignOut={signOut}
              onOpenLegal={setLegal}
              onOpenAssistant={() => setTab("assistant")}
            />
          )}
        </View>
        <TabBar active={tab} onChange={setTab} />
      </View>
    );
  }

  return (
    <SafeAreaProvider>
      <StatusBar style="light" />
      <View style={styles.root}>
        {booting ? (
          <View style={styles.boot}>
            <Text style={styles.bootMark}>✦</Text>
            <ActivityIndicator color={colors.accent} />
          </View>
        ) : (
          content
        )}
      </View>
    </SafeAreaProvider>
  );
}

function TabBar({ active, onChange }: { active: TabKey; onChange: (key: TabKey) => void }) {
  return (
    <SafeAreaView edges={["bottom"]} style={styles.tabBarSafe}>
      <View style={styles.tabBar}>
        {TABS.map((item) => {
          const selected = item.key === active;
          return (
            <Pressable
              key={item.key}
              accessibilityRole="tab"
              accessibilityState={{ selected }}
              accessibilityLabel={item.label}
              onPress={() => onChange(item.key)}
              style={styles.tab}
            >
              <Text style={[styles.glyph, selected && styles.glyphActive]}>{item.glyph}</Text>
              <Text style={[styles.tabLabel, selected && styles.tabLabelActive]}>{item.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  boot: { flex: 1, alignItems: "center", justifyContent: "center", gap: spacing.md },
  bootMark: { fontSize: 42, color: colors.accent },
  shell: { flex: 1 },
  tabContent: { flex: 1 },
  tabBarSafe: { backgroundColor: colors.surface, borderTopWidth: 1, borderTopColor: colors.border },
  tabBar: { flexDirection: "row", paddingTop: spacing.sm, paddingBottom: spacing.xs },
  tab: { flex: 1, alignItems: "center", gap: 3, paddingVertical: 4 },
  glyph: { fontSize: 18, color: colors.faint },
  glyphActive: { color: colors.accent },
  tabLabel: { ...type.label, fontSize: 10, color: colors.faint, textTransform: "none" },
  tabLabelActive: { color: colors.accent },
});
