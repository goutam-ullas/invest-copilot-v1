/**
 * Dawo design-system v2 tokens — platform-agnostic.
 *
 * Mirrors apps/web/src/app/globals.css (`:root` = dark, `[data-theme="light"]`
 * = light). Single source of truth so the RN app and the web app cannot drift.
 * Colors are plain strings (CSS-compatible AND RN-compatible). Elevation is
 * expressed as RN shadow objects (web can map these to box-shadow).
 */

export type Elevation = {
  shadowColor: string;
  shadowOpacity: number;
  shadowRadius: number;
  shadowOffset: { width: number; height: number };
  /** Android */
  elevation: number;
};

export type ThemeTokens = {
  name: "dark" | "light";
  // surfaces
  bg: string;
  card: string;
  card2: string;
  cardHover: string;
  surface: string;
  inputBg: string;
  bgInset: string;
  // lines
  border: string;
  borderSoft: string;
  borderStrong: string;
  // text
  text: string;
  text2: string;
  muted: string;
  // accent
  accent: string;
  accentText: string;
  accentBg: string;
  accentBorder: string;
  // semantic tone solids (text/dot)
  toneGood: string;
  toneWarn: string;
  toneBad: string;
  toneInfo: string;
  // semantic tone tints (fill + outline)
  toneGoodBg: string;
  toneGoodBorder: string;
  toneWarnBg: string;
  toneWarnBorder: string;
  toneBadBg: string;
  toneBadBorder: string;
  toneInfoBg: string;
  toneInfoBorder: string;
  // overlays
  scrim: string;
  tooltipBg: string;
  tooltipText: string;
  tooltipBorder: string;
  // elevation
  elev1: Elevation;
  elev2: Elevation;
  elev3: Elevation;
};

export const darkTheme: ThemeTokens = {
  name: "dark",
  bg: "#0a0b0d",
  card: "#16181c",
  card2: "#1a1c20",
  cardHover: "#1e2024",
  surface: "#1a1c20",
  inputBg: "#0d0e10",
  bgInset: "rgba(255,255,255,0.04)",
  border: "rgba(255,255,255,0.06)",
  borderSoft: "rgba(255,255,255,0.04)",
  borderStrong: "rgba(255,255,255,0.12)",
  text: "#e8eaed",
  text2: "#b4bac4",
  muted: "#9ca3af",
  accent: "#1578B5",
  accentText: "#1A8FD4",
  accentBg: "rgba(21,120,181,0.16)",
  accentBorder: "rgba(21,120,181,0.34)",
  toneGood: "#4ade80",
  toneWarn: "#fbbf24",
  toneBad: "#f87171",
  toneInfo: "#22d3ee",
  toneGoodBg: "rgba(74,222,128,0.14)",
  toneGoodBorder: "rgba(74,222,128,0.30)",
  toneWarnBg: "rgba(251,191,36,0.14)",
  toneWarnBorder: "rgba(251,191,36,0.30)",
  toneBadBg: "rgba(248,113,113,0.14)",
  toneBadBorder: "rgba(248,113,113,0.30)",
  toneInfoBg: "rgba(34,211,238,0.14)",
  toneInfoBorder: "rgba(34,211,238,0.30)",
  scrim: "rgba(0,0,0,0.62)",
  tooltipBg: "#1b1d22",
  tooltipText: "#e8eaed",
  tooltipBorder: "rgba(255,255,255,0.10)",
  elev1: { shadowColor: "#000", shadowOpacity: 0.40, shadowRadius: 2, shadowOffset: { width: 0, height: 1 }, elevation: 1 },
  elev2: { shadowColor: "#000", shadowOpacity: 0.45, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 6 },
  elev3: { shadowColor: "#000", shadowOpacity: 0.55, shadowRadius: 32, shadowOffset: { width: 0, height: 12 }, elevation: 12 },
};

export const lightTheme: ThemeTokens = {
  name: "light",
  bg: "#f1f3f6",
  card: "#ffffff",
  card2: "#f5f7fa",
  cardHover: "#eef1f5",
  surface: "#ffffff",
  inputBg: "#ffffff",
  bgInset: "rgba(15,23,42,0.04)",
  border: "rgba(15,23,42,0.12)",
  borderSoft: "rgba(15,23,42,0.07)",
  borderStrong: "rgba(15,23,42,0.18)",
  text: "#0f172a",
  text2: "#475569",
  muted: "#64748b",
  accent: "#1478B5",
  accentText: "#1478B5",
  accentBg: "#e3f0f8",
  accentBorder: "#b8dcf0",
  toneGood: "#15803d",
  toneWarn: "#b45309",
  toneBad: "#b91c1c",
  toneInfo: "#0e7490",
  toneGoodBg: "#e7f6ec",
  toneGoodBorder: "#b7e3c4",
  toneWarnBg: "#fdf0dc",
  toneWarnBorder: "#f3d9a8",
  toneBadBg: "#fde8e8",
  toneBadBorder: "#f4bcbc",
  toneInfoBg: "#e0f2f7",
  toneInfoBorder: "#b3dfeb",
  scrim: "rgba(15,23,42,0.45)",
  tooltipBg: "#0f172a",
  tooltipText: "#f8fafc",
  tooltipBorder: "rgba(15,23,42,0.18)",
  elev1: { shadowColor: "#0f172a", shadowOpacity: 0.06, shadowRadius: 2, shadowOffset: { width: 0, height: 1 }, elevation: 1 },
  elev2: { shadowColor: "#0f172a", shadowOpacity: 0.12, shadowRadius: 16, shadowOffset: { width: 0, height: 6 }, elevation: 4 },
  elev3: { shadowColor: "#0f172a", shadowOpacity: 0.18, shadowRadius: 40, shadowOffset: { width: 0, height: 18 }, elevation: 10 },
};

export const themes = { dark: darkTheme, light: lightTheme } as const;

/** Type scale (rem on web → numeric pt for RN). */
export const fontSize = {
  display: 34,
  title: 24,
  subtitle: 19,
  body: 15,
  label: 14,
  small: 13,
  caption: 11,
} as const;

export const radius = { sm: 6, md: 11, lg: 16, pill: 999 } as const;
export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32 } as const;
