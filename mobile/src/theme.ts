export const colors = {
  bg: "#070B14",
  surface: "#0E1524",
  surfaceAlt: "#141E31",
  border: "#1E2A42",
  text: "#EAF0FA",
  muted: "#8A9AB5",
  faint: "#5C6B85",
  accent: "#4DA3FF",
  accentPress: "#2F86E6",
  accentSoft: "#12294A",
  up: "#3DD68C",
  down: "#FF6B6B",
  warning: "#F5B544",
  black: "#000000",
  white: "#FFFFFF",
};

export const spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
};

export const radius = {
  sm: 8,
  md: 12,
  lg: 16,
  pill: 999,
};

export const type = {
  hero: { fontSize: 32, fontWeight: "700" as const, letterSpacing: -0.5 },
  title: { fontSize: 20, fontWeight: "700" as const },
  body: { fontSize: 15, fontWeight: "400" as const },
  label: { fontSize: 12, fontWeight: "600" as const, letterSpacing: 0.4 },
  caption: { fontSize: 12, fontWeight: "400" as const, lineHeight: 17 },
  mono: { fontSize: 13, fontVariant: ["tabular-nums"] as ("tabular-nums")[] },
};

/// Money is always a decimal string on the wire; the UI only ever formats it for
/// display and never turns it into a float for arithmetic.
export function formatMoney(value: string | number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(parsed)) return String(value);
  return parsed.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatQuantity(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(parsed)) return String(value);
  return parsed.toLocaleString("en-US", { maximumFractionDigits: 8 });
}

export function formatPercent(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return `${parsed >= 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

export function signedColor(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return colors.muted;
  const parsed = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(parsed) || parsed === 0) return colors.muted;
  return parsed > 0 ? colors.up : colors.down;
}
