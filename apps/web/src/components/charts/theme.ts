/**
 * Shared visual constants for the Dawo chart library.
 * All analysis charts use these for consistent styling.
 */

export const CHART_COLORS = {
  accent: "#3388CC",
  accentLight: "rgba(51,136,204,0.25)",
  accentFaint: "rgba(51,136,204,0.08)",
  negative: "#ef4444",
  negativeFaint: "rgba(239,68,68,0.15)",
  positive: "#22c55e",
  positiveFaint: "rgba(34,197,94,0.12)",
  warning: "#f59e0b",
  warningFaint: "rgba(245,158,11,0.12)",
  info: "#3b82f6",
  infoFaint: "rgba(59,130,246,0.10)",
  muted: "#6b7280",
  mutedBar: "rgba(255,255,255,0.12)",
  grid: "rgba(255,255,255,0.06)",
  axis: "#9ca3af",
  bg: "#111214",
  cardBg: "rgba(255,255,255,0.03)",
  cardBorder: "rgba(255,255,255,0.08)",
};

export const SECTOR_COLORS: Record<string, string> = {
  Technology: "#3388CC",
  "Information Technology": "#3388CC",
  Healthcare: "#4ade80",
  "Health Care": "#4ade80",
  Financials: "#f59e0b",
  "Consumer Discretionary": "#f97316",
  "Communication Services": "#a78bfa",
  Industrials: "#6b7280",
  "Consumer Staples": "#22d3ee",
  Energy: "#ef4444",
  Utilities: "#84cc16",
  "Real Estate": "#e879f9",
  Materials: "#fb923c",
  Unknown: "#4b5563",
};

export const SEVERITY_COLORS = {
  critical: CHART_COLORS.negative,
  warning: CHART_COLORS.warning,
  info: CHART_COLORS.info,
  positive: CHART_COLORS.positive,
};

export const TOOLTIP_STYLE = {
  contentStyle: {
    background: CHART_COLORS.bg,
    border: `1px solid ${CHART_COLORS.cardBorder}`,
    borderRadius: 8,
    fontSize: 12,
    color: "#e5e7eb",
  },
  itemStyle: { color: "#e5e7eb" },
  labelStyle: { color: "#9ca3af", fontWeight: 600 },
};

export const AXIS_STYLE = {
  tick: { fontSize: 11, fill: CHART_COLORS.axis },
  axisLine: { stroke: CHART_COLORS.grid },
  tickLine: false as const,
};

export const CHART_HEIGHTS = {
  full: 220,
  medium: 180,
  compact: 140,
  mini: 80,
};

/** Default Recharts margin for consistent spacing */
export const CHART_MARGIN = { top: 8, right: 12, bottom: 4, left: 12 };

/* ── Light-mode overrides ── */

const CHART_COLORS_LIGHT = {
  ...CHART_COLORS,
  bg: "#f5f6f8",
  cardBg: "rgba(0,0,0,0.02)",
  cardBorder: "rgba(0,0,0,0.10)",
  grid: "rgba(0,0,0,0.08)",
  axis: "#6b7280",
  mutedBar: "rgba(0,0,0,0.08)",
  muted: "#5f6672",
};

const TOOLTIP_STYLE_LIGHT = {
  contentStyle: {
    background: "#ffffff",
    border: "1px solid rgba(0,0,0,0.10)",
    borderRadius: 8,
    fontSize: 12,
    color: "#1a1a2e",
  },
  itemStyle: { color: "#1a1a2e" },
  labelStyle: { color: "#5f6672", fontWeight: 600 },
};

const AXIS_STYLE_LIGHT = {
  tick: { fontSize: 11, fill: "#6b7280" },
  axisLine: { stroke: "rgba(0,0,0,0.08)" },
  tickLine: false as const,
};

function isLightMode(): boolean {
  return typeof window !== "undefined" && document.documentElement.dataset.theme === "light";
}

/** Returns theme-aware chart colors (call at render time, not module scope). */
export function getChartColors() {
  return isLightMode() ? CHART_COLORS_LIGHT : CHART_COLORS;
}

/** Returns theme-aware tooltip style. */
export function getTooltipStyle() {
  return isLightMode() ? TOOLTIP_STYLE_LIGHT : TOOLTIP_STYLE;
}

/** Returns theme-aware axis style. */
export function getAxisStyle() {
  return isLightMode() ? AXIS_STYLE_LIGHT : AXIS_STYLE;
}
