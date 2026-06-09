/**
 * Shared visual constants for the Dawo chart library.
 * All analysis charts use these for consistent styling.
 */

const CHART_COLORS_DARK = {
  accent: "#1A8FD4",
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
  gridStrong: "rgba(255,255,255,0.12)",
  axis: "#9ca3af",
  bg: "#111214",
  cardBg: "rgba(255,255,255,0.03)",
  cardBorder: "rgba(255,255,255,0.08)",
  // SVG data-label halo: stroke == page bg so light text reads on any fill
  labelStroke: "#0a0b0d",
  labelFill: "#e8eaed",
  // Recharts overlay elements (SVG attrs can't resolve CSS var())
  cursor: "rgba(255,255,255,0.18)",
  referenceLine: "rgba(255,255,255,0.25)",
  volumeBar: "rgba(255,255,255,0.20)",
  eventDot: "rgba(255,255,255,0.55)",
  // Series tones (line/area strokes)
  seriesPrimary: "#1A8FD4",
  seriesPositive: "#22c55e",
  seriesNegative: "#ef4444",
  seriesWarning: "#f59e0b",
  seriesInfo: "#3b82f6",
  seriesMuted: "#9ca3af",
};

export const SECTOR_COLORS: Record<string, string> = {
  Technology: "#1A8FD4",
  "Information Technology": "#1A8FD4",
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
  critical: CHART_COLORS_DARK.negative,
  warning: CHART_COLORS_DARK.warning,
  info: CHART_COLORS_DARK.info,
  positive: CHART_COLORS_DARK.positive,
};

export const TOOLTIP_STYLE = {
  contentStyle: {
    background: CHART_COLORS_DARK.bg,
    border: `1px solid ${CHART_COLORS_DARK.cardBorder}`,
    borderRadius: 8,
    fontSize: 12,
    color: "#e5e7eb",
  },
  itemStyle: { color: "#e5e7eb" },
  labelStyle: { color: "#9ca3af", fontWeight: 600 },
};

export const AXIS_STYLE = {
  tick: { fontSize: 11, fill: CHART_COLORS_DARK.axis },
  axisLine: { stroke: CHART_COLORS_DARK.grid },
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
  ...CHART_COLORS_DARK,
  bg: "#ffffff",
  cardBg: "rgba(15,23,42,0.02)",
  cardBorder: "rgba(15,23,42,0.10)",
  grid: "rgba(15,23,42,0.08)",
  gridStrong: "rgba(15,23,42,0.16)",
  axis: "#64748b",
  mutedBar: "rgba(15,23,42,0.10)",
  muted: "#64748b",
  // SVG data-label halo: stroke == light page bg so dark label text reads
  labelStroke: "#e9edf3",
  labelFill: "#0f172a",
  cursor: "rgba(15,23,42,0.22)",
  referenceLine: "rgba(15,23,42,0.28)",
  volumeBar: "rgba(15,23,42,0.16)",
  eventDot: "rgba(15,23,42,0.45)",
  // Series tones tuned for white background (slightly deeper than dark mode)
  seriesPrimary: "#1183D1",  /* match the refreshed light UI accent (2026-06-09) */
  seriesPositive: "#16a34a",
  seriesNegative: "#dc2626",
  seriesWarning: "#d97706",
  seriesInfo: "#2563eb",
  seriesMuted: "#64748b",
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
  return isLightMode() ? CHART_COLORS_LIGHT : CHART_COLORS_DARK;
}

/**
 * Theme-aware alias of the chart palette. Reads `getChartColors()` on every
 * property access, so legacy `import { CHART_COLORS }` consumers that render
 * `CHART_COLORS.axis` etc. adapt to light/dark for free with no per-file
 * changes. `getChartColors()` returns the dark/light literals (never this
 * proxy), so there is no recursion.
 */
export const CHART_COLORS: typeof CHART_COLORS_DARK = new Proxy(CHART_COLORS_DARK, {
  get(target, key) {
    const live = getChartColors() as Record<string, string>;
    const k = key as string;
    return k in live ? live[k] : (target as Record<string, string>)[k];
  },
});

/** Returns theme-aware tooltip style. */
export function getTooltipStyle() {
  return isLightMode() ? TOOLTIP_STYLE_LIGHT : TOOLTIP_STYLE;
}

/** Returns theme-aware axis style. */
export function getAxisStyle() {
  return isLightMode() ? AXIS_STYLE_LIGHT : AXIS_STYLE;
}

/** Theme-aware grid/cursor/reference colors for Recharts overlays. */
export function getGridColors() {
  const c = getChartColors();
  return { grid: c.grid, gridStrong: c.gridStrong, referenceLine: c.referenceLine, cursor: c.cursor };
}

/** Theme-aware SVG data-label halo style. The stroke equals the page bg so a
 *  light-on-dark (or dark-on-light) text reads on any underlying fill.
 *  Spread onto an SVG <text> style. */
export function getLabelStyle() {
  const c = getChartColors();
  return {
    paintOrder: "stroke" as const,
    stroke: c.labelStroke,
    strokeWidth: 3,
    strokeLinejoin: "round" as const,
    fill: c.labelFill,
  };
}

/** Theme-aware series stroke/fill tones. */
export function getSeriesColors() {
  const c = getChartColors();
  return {
    primary: c.seriesPrimary,
    positive: c.seriesPositive,
    negative: c.seriesNegative,
    warning: c.seriesWarning,
    info: c.seriesInfo,
    muted: c.seriesMuted,
    volumeBar: c.volumeBar,
    eventDot: c.eventDot,
  };
}

/* ─── Mobile-aware sizing helpers (2026-05-18) ─────────────────────────
   Single source of truth for trajectory/donut chart heights, Recharts
   margins, and y-axis width on mobile vs desktop. Lets later tightening
   be a 3-line change. */

/** Chart canvas height by visual variant. */
export function getChartSize(
  variant: "trajectory" | "donut" | "compact",
  isMobile: boolean,
): { height: number } {
  if (variant === "trajectory") return { height: isMobile ? 180 : 260 };
  if (variant === "donut") return { height: isMobile ? 180 : 220 };
  return { height: isMobile ? 140 : 180 };
}

/** Default Recharts margin for trajectory charts. `extraTop` reserves
 *  extra headroom (useful when a chart has data labels above bars). */
export function getChartMargin(
  isMobile: boolean,
  extraTop = 0,
): { top: number; right: number; bottom: number; left: number } {
  return isMobile
    ? { top: 12 + extraTop, right: 8, bottom: 4, left: 0 }
    : { top: 16 + extraTop, right: 12, bottom: 4, left: 0 };
}

/** Y-axis label width by formatter variant. Mobile values are calibrated
 *  to fit `$NNN.NB` / `100%` cleanly without clipping. */
export function getYAxisWidth(
  variant: "money" | "percent" | "compact",
  isMobile: boolean,
): number {
  if (isMobile) {
    return variant === "money" ? 40 : variant === "percent" ? 32 : 28;
  }
  return variant === "money" ? 60 : variant === "percent" ? 48 : 36;
}
