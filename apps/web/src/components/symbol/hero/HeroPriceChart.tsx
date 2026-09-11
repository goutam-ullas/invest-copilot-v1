"use client";

/**
 * HeroPriceChart — left column of the Phase 7 hero.
 *
 * Price line overlaid with Morningstar-style horizontal target bands:
 *   - Red zone: below bear scenario
 *   - Amber zone: bear-to-base
 *   - Green zone: base-to-bull
 * Plus a reference line at base target (dashed, labeled).
 *
 * Gradually migrated from the legacy SymbolCard.tsx price-chart block.
 * Same Recharts components, same date-tick formatter, same visual tone —
 * but now with target bands so the user sees where the price is relative
 * to Dawo's thesis at a glance.
 */

import React, { useEffect, useMemo, useState } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PriceEvent } from "./priceEventClassifier";
import { useIsMobile } from "@/lib/useIsMobile";
import { legendLabelFor, weeksAgo } from "./priceEventClassifier";
import { getChartColors } from "@/components/charts/theme";

export type PriceRow = {
  date: string; // ISO "YYYY-MM-DD"
  close: number;
  /** Optional SPY total-return % since the price-history window start.
   *  When present, the chart can render an SPY benchmark overlay. */
  spyReturn?: number | null;
  /** Daily traded volume. When present, the chart can render a Vol
   *  toggle (bar series at the bottom of the plot area). */
  volume?: number | null;
};

export type ChartRange = "1w" | "1m" | "3m" | "6m" | "ytd" | "1y" | "5y";
// Backward-compat alias.
type Range = ChartRange;

export const CHART_RANGES: { key: ChartRange; label: string }[] = [
  { key: "1w", label: "1W" },
  { key: "1m", label: "1M" },
  { key: "3m", label: "3M" },
  { key: "6m", label: "6M" },
  { key: "ytd", label: "YTD" },
  { key: "1y", label: "1Y" },
  { key: "5y", label: "5Y" },
];
// Backward-compat alias.
const RANGES = CHART_RANGES;

export function cutoffForRange(r: ChartRange): string {
  const now = new Date();
  const d = new Date(now);
  switch (r) {
    case "1w":
      d.setDate(now.getDate() - 7);
      break;
    case "1m":
      d.setMonth(now.getMonth() - 1);
      break;
    case "3m":
      d.setMonth(now.getMonth() - 3);
      break;
    case "6m":
      d.setMonth(now.getMonth() - 6);
      break;
    case "ytd":
      return `${now.getFullYear()}-01-01`;
    case "1y":
      d.setFullYear(now.getFullYear() - 1);
      break;
    case "5y":
      d.setFullYear(now.getFullYear() - 5);
      break;
  }
  return d.toISOString().slice(0, 10);
}

/**
 * Compute the percent return over the given range using the price
 * series. Returns null when the series doesn't have enough history
 * inside the window (e.g. <2 data points after applying the cutoff).
 */
export function computeRangeReturn(
  priceSeries: PriceRow[] | null | undefined,
  range: ChartRange,
): number | null {
  if (!Array.isArray(priceSeries) || priceSeries.length < 2) return null;
  const cutoff = cutoffForRange(range);
  const inRange = priceSeries.filter((p) => p.date >= cutoff);
  if (inRange.length < 2) return null;
  const first = inRange[0].close;
  const last = inRange[inRange.length - 1].close;
  if (!Number.isFinite(first) || !Number.isFinite(last) || first <= 0) return null;
  return ((last - first) / first) * 100;
}

/**
 * Phase H1 — discrete labeled price markers (V3 redesign import).
 *
 * Each marker renders a horizontal reference line at `value` with a
 * right-side label. Used when the caller wants to show 5-8 reference
 * prices (52w low/high, bear/base/bull, consensus, street-hi, current)
 * as discrete labeled lines instead of the legacy 3-color band tint.
 *
 * Tones map to existing CSS variables; styles map to stroke-dasharray.
 * `thick: true` bumps stroke-width for headline markers (current price,
 * Dawo base target).
 */
export type PriceMarker = {
  id: string;
  value: number;
  label: string;
  tone: "good" | "warn" | "bad" | "muted" | "neutral";
  style?: "solid" | "dash" | "dot";
  thick?: boolean;
};

/**
 * Phase J5 — broad timeline events overlaid as a marker lane near the
 * x-axis (distinct from the on-line earnings/guidance dots above). Sourced
 * from /engines/stock/events: rating changes, SEC filings, material news,
 * regulatory dates. Colored by `impact`; hover shows a factual popover.
 * Plotted by date only (not snapped to the price line) so a dense cluster
 * of corporate events doesn't clutter the price trace itself.
 */
export type AxisEvent = {
  /** ISO "YYYY-MM-DD" — plotted at the closest priceSeries point. */
  date: string;
  /** Event family — drives the type glyph in the popover. */
  type: "earnings" | "rating" | "filing" | "news" | "regulatory" | string;
  /** Short factual title (e.g. "8-K filed", "Price target raised to $220"). */
  title: string;
  /** Concise factual detail; no inferred causation. */
  description?: string | null;
  /** Tone for the marker fill. */
  impact: "up" | "down" | "neutral" | "unknown";
  /** Market-adjusted price reaction to this event (chart_narrative). */
  reactionPct?: number | null;
  reactionClass?: "drove" | "muted" | "modest" | null;
  /** Source article URL (news events) — popover title links out when present. */
  url?: string | null;
};

// Impact → marker fill. Mid-tone hues chosen to read on BOTH the dark
// chart bg and light mode (the page supports a light theme); a dual ring
// (dark inner border + light outer halo) keeps the dot defined on either.
const AXIS_EVENT_COLOR: Record<string, string> = {
  up: "#16a34a",
  down: "#dc2626",
  neutral: "#6b7280",
  unknown: "#1A8FD4",
  mixed: "#9ca3af",
};

const AXIS_EVENT_TYPE_LABEL: Record<string, string> = {
  earnings: "Earnings",
  rating: "Rating / estimate",
  filing: "SEC filing",
  news: "News",
  regulatory: "Regulatory",
  move: "Price move",
};

// Phase J8 — coarse filter categories so a dense chart can be focused. Maps the
// fine event types onto the toggle-pill chips (earnings/guidance dots → Earnings;
// news+regulatory → News; rating → Ratings; filing → Filings; move → Moves).
const AXIS_EVENT_CAT: Record<string, string> = {
  news: "News",
  regulatory: "News",
  rating: "Ratings",
  filing: "Filings",
  move: "Moves",
};
const axisEventCat = (t: string): string => AXIS_EVENT_CAT[t] || "News";
const EVENT_CAT_ORDER = ["Earnings", "News", "Ratings", "Filings", "Moves"];

export type HeroPriceChartProps = {
  priceSeries: PriceRow[];
  targetLow?: number | null;
  targetBase?: number | null;
  targetHigh?: number | null;
  /** View drives accent color for target band tinting. */
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  /**
   * Phase 7.38 — chart becomes the dominant visual in the range-first
   * hero. Tall variant adds vertical breathing room (260px) and
   * slightly more prominent scenario-band tints so the bear/base/bull
   * zones read as a primary affordance, not a faint wash.
   */
  variant?: "default" | "primary";
  /**
   * Phase H1 — when provided, the chart renders these as discrete
   * labeled reference lines and skips the legacy 3-color band
   * rendering. Caller is responsible for filtering nulls (e.g. via
   * `.filter(m => typeof m.value === "number")`) — this is what
   * handles _stale_verdict scrubbing for free.
   */
  markers?: PriceMarker[];
  /**
   * Phase J2 — past catalyst events plotted as dots ON the price line
   * with a numbered legend below. Earnings beat/miss/in-line + guidance
   * raise/cut. Only events whose date falls inside the active range
   * are rendered. Caller filters when feasible; the chart filters again
   * defensively. Empty/undefined → no dots, no legend (graceful).
   */
  events?: PriceEvent[];
  /**
   * Phase J5 — broad timeline events (rating/filing/news/regulatory)
   * rendered as a marker lane near the x-axis. Empty/undefined → no lane
   * (graceful, chart unchanged). Earnings are intentionally excluded by
   * the caller since they already render as on-line dots via `events`.
   */
  axisEvents?: AxisEvent[];
  /**
   * When the price-history fetch failed for a recoverable reason (e.g.
   * an expired Supabase session), the chart falls back to a re-auth
   * prompt instead of the generic "Insufficient price history" message.
   * Distinguishes a session-expiry UX bug from a real data gap.
   */
  error?: "auth" | null;
  /**
   * 2026-05-15 — controlled range API. When provided, the chart range
   * is owned by the parent (so siblings like MarketStateRow can react
   * to range changes and show window-matched returns). When omitted,
   * the chart falls back to its own internal range state for backward
   * compatibility with any caller that doesn't lift the state up.
   */
  range?: ChartRange;
  onRangeChange?: (r: ChartRange) => void;
};

// Phase J2 follow-up — Recharts' ReferenceLine sets `stroke` as an SVG
// attribute, not as a style value. CSS `var(...)` only resolves in style
// context, so vars in these palettes were silently producing invisible
// lines + text. Switch to literal hex values; we lose the (theoretical)
// theme override but gain actually-rendering markers.
const TONE_COLORS: Record<PriceMarker["tone"], string> = {
  good: "#4ade80",
  warn: "#fbbf24",
  bad: "#f87171",
  muted: "rgba(148,163,184,0.55)",
  neutral: "#1A8FD4",
};

const STYLE_DASH: Record<NonNullable<PriceMarker["style"]>, string> = {
  solid: "",
  dash: "5 4",
  dot: "2 3",
};

// Phase J2 — dot color per event classification (literal hex; same
// SVG-attribute reason as above).
const EVENT_COLOR: Record<string, string> = {
  beat: "#4ade80",
  raised: "#4ade80",
  in_line: "#fbbf24",
  reported: "rgba(148,163,184,0.85)",
  miss: "#f87171",
  lowered: "#f87171",
};

function daysBetween(aIso: string, bIso: string): number {
  const a = new Date(aIso.slice(0, 10));
  const b = new Date(bIso.slice(0, 10));
  if (Number.isNaN(a.getTime()) || Number.isNaN(b.getTime())) return 0;
  return Math.round((a.getTime() - b.getTime()) / (1000 * 60 * 60 * 24));
}

export function HeroPriceChart(props: HeroPriceChartProps) {
  const {
    priceSeries, targetLow, targetBase, targetHigh, view, variant = "default",
    markers, events, axisEvents, error,
    range: controlledRange, onRangeChange,
  } = props;
  // Controlled vs uncontrolled: when the parent passes range + onRangeChange,
  // we defer to them; otherwise fall back to internal state for backward
  // compatibility with callers that don't need to react to range changes.
  const [internalRange, setInternalRange] = useState<Range>("1y");
  const range: Range = controlledRange ?? internalRange;
  const setRange = (r: Range) => {
    if (onRangeChange) onRangeChange(r);
    if (controlledRange === undefined) setInternalRange(r);
  };
  const isPrimary = variant === "primary";
  const isMobile = useIsMobile();
  const cc = getChartColors(); // theme-aware chart palette (SVG attrs can't use var())
  const chartHeight = isPrimary ? (isMobile ? 200 : 260) : (isMobile ? 160 : 200);

  // 2026-05-17 — declutter pass. The chart used to render every supplied
  // marker (up to 8: 52w hi/lo, bear/bull, consensus, street hi/lo, base)
  // alongside event dots + event-chip legend + range selector. Users
  // reported it felt cluttered. Default to ONE marker (Dawo target)
  // + price line + event dots; everything else lives behind a `+ markers`
  // toggle, persisted in localStorage so power users keep their
  // preferences across sessions.
  const [showExtraMarkers, setShowExtraMarkers] = useState<boolean>(false);
  const [showSpy, setShowSpy] = useState<boolean>(false);
  const [showSma, setShowSma] = useState<boolean>(false);
  const [showVolume, setShowVolume] = useState<boolean>(false);
  // Phase J8 — hidden event-filter categories (empty = all shown).
  const [hiddenCats, setHiddenCats] = useState<Set<string>>(() => new Set());
  const toggleCat = (cat: string) =>
    setHiddenCats((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat);
      else next.add(cat);
      return next;
    });
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      setShowExtraMarkers(localStorage.getItem("dawo_chart_extra_markers") === "1");
      setShowSpy(localStorage.getItem("dawo_chart_spy") === "1");
      setShowSma(localStorage.getItem("dawo_chart_sma") === "1");
      setShowVolume(localStorage.getItem("dawo_chart_volume") === "1");
    } catch {}
  }, []);
  function makeToggle(key: string, setter: (v: (prev: boolean) => boolean) => void) {
    return () => setter((prev) => {
      const next = !prev;
      try {
        if (next) localStorage.setItem(key, "1");
        else localStorage.removeItem(key);
      } catch {}
      return next;
    });
  }
  const toggleExtraMarkers = makeToggle("dawo_chart_extra_markers", setShowExtraMarkers);
  const toggleSpy = makeToggle("dawo_chart_spy", setShowSpy);
  const toggleSma = makeToggle("dawo_chart_sma", setShowSma);
  const toggleVolume = makeToggle("dawo_chart_volume", setShowVolume);

  // Filter markers to the essential set (Dawo target / base only) when the
  // toggle is off. Caller can supply any subset of marker ids; we match
  // both `base` and `dawo_base` for safety.
  const ESSENTIAL_MARKER_IDS = new Set(["base", "dawo_base"]);
  const visibleMarkers = useMemo(() => {
    if (!Array.isArray(markers) || markers.length === 0) return undefined;
    if (showExtraMarkers) return markers;
    return markers.filter((m) => ESSENTIAL_MARKER_IDS.has(m.id));
  }, [markers, showExtraMarkers]);
  const useMarkers = Array.isArray(visibleMarkers) && visibleMarkers.length > 0;
  const hasExtraMarkersAvailable =
    Array.isArray(markers) && markers.some((m) => !ESSENTIAL_MARKER_IDS.has(m.id));

  // 2026-05-17 — right-margin gutter sizing:
  //   - Default (line-only mode): 10px — no chip column needed since
  //     marker chips are hidden; the dashed line stretches to the edge.
  //   - Expanded (toggle on): 90/130px to host the label column.
  //     Wider gutter (was 60/80) lets the borderless labels read cleanly
  //     without overlapping the price line itself.
  // Single value per state keeps the x-axis from re-flowing on toggle.
  const RIGHT_MARGIN =
    useMarkers && showExtraMarkers ? (isMobile ? 90 : 130) : 10;

  // 2026-05-17 — enrich rows with SMA50/SMA200 + a rebased SPY series so
  // the chart can overlay them without recomputing on every render. SMA
  // is computed over the FULL priceSeries (not the visible window) so
  // values near the start of the window are still accurate. SPY is
  // renormalized to the first visible close so it sits on the same Y
  // axis as price.
  const enriched = useMemo(() => {
    const src = priceSeries || [];
    if (src.length === 0) return [] as Array<PriceRow & {
      sma50?: number | null;
      sma200?: number | null;
      spyRebased?: number | null;
    }>;
    // Rolling SMA — naive O(N·W), fine for ≤5y daily data (~1300 rows).
    const computeSma = (w: number) => {
      const out: (number | null)[] = new Array(src.length).fill(null);
      let sum = 0;
      for (let i = 0; i < src.length; i++) {
        sum += src[i].close;
        if (i >= w) sum -= src[i - w].close;
        if (i >= w - 1) out[i] = sum / w;
      }
      return out;
    };
    const sma50 = computeSma(50);
    const sma200 = computeSma(200);
    return src.map((row, i) => ({
      ...row,
      sma50: sma50[i],
      sma200: sma200[i],
    }));
  }, [priceSeries]);

  const filtered = useMemo(() => {
    const cutoff = cutoffForRange(range);
    const f = enriched.filter((p) => p.date >= cutoff);
    const base = f.length >= 2 ? f : enriched;
    if (base.length === 0) return base;
    // Rebase SPY to match the price scale at the start of the window.
    const firstClose = base[0].close;
    const firstSpy = base.find((p) => typeof p.spyReturn === "number")?.spyReturn;
    // Max volume in window — used to scale volume bars into the bottom
    // slice of the price y-domain so they share the main axis (the
    // secondary-axis approach broke in production because Recharts
    // collapses a width:0 YAxis).
    let maxVol = 0;
    for (const p of base) {
      if (typeof p.volume === "number" && p.volume > maxVol) maxVol = p.volume;
    }
    return base.map((p) => {
      const out: typeof p & { spyRebased?: number | null; volumeScaled?: number | null } = { ...p };
      if (typeof p.spyReturn === "number" && typeof firstSpy === "number" && typeof firstClose === "number") {
        const deltaPct = p.spyReturn - firstSpy;
        out.spyRebased = firstClose * (1 + deltaPct / 100);
      } else {
        out.spyRebased = null;
      }
      out.volumeScaled = typeof p.volume === "number" && maxVol > 0 ? p.volume / maxVol : null;
      return out;
    });
  }, [enriched, range]);

  // Compute the Y domain. Expand to include the target band / markers + some
  // headroom so reference lines aren't clipped on extreme scenarios.
  const yDomain = useMemo(() => {
    if (filtered.length === 0) return ["auto", "auto"] as [any, any];
    const closes = filtered.map((r) => r.close);
    const lo = Math.min(...closes);
    const hi = Math.max(...closes);
    let yMin = lo;
    let yMax = hi;
    for (const t of [targetLow, targetBase, targetHigh]) {
      if (typeof t === "number" && Number.isFinite(t)) {
        yMin = Math.min(yMin, t);
        yMax = Math.max(yMax, t);
      }
    }
    // Phase H1: also include marker values so labeled lines stay on-canvas.
    if (useMarkers && visibleMarkers) {
      for (const m of visibleMarkers) {
        if (typeof m.value === "number" && Number.isFinite(m.value)) {
          yMin = Math.min(yMin, m.value);
          yMax = Math.max(yMax, m.value);
        }
      }
    }
    // Pad 4%
    const pad = Math.max(0.01, (yMax - yMin) * 0.04);
    return [yMin - pad, yMax + pad];
  }, [filtered, targetLow, targetBase, targetHigh, useMarkers, visibleMarkers]);

  // Second pass: map normalized 0..1 volumeScaled into the price y-domain
  // bottom slice (~20% of visible height) so the volume bars share the
  // main y-axis. Avoids the Recharts secondary-y-axis-hidden trick which
  // we found unreliable when the axis has width 0.
  // X-axis ticks — pick at calendar boundaries so labels are always
  // recognizable (no skipped months / days). Previously tried
  // evenly-spaced timestamps which produced pixel-uniform gaps but
  // skipped Feb on 6M, Aug/Sep/Nov/Jan on 1Y, etc. With a
  // time-numerical x-axis, calendar-aligned ticks have only ~10%
  // visual variance (28-day Feb vs 31-day Mar) — far less noticeable
  // than missing months.
  const xTicks = useMemo<number[] | undefined>(() => {
    if (filtered.length === 0) return undefined;
    const firstTs = new Date(filtered[0].date).getTime();
    const lastTs = new Date(filtered[filtered.length - 1].date).getTime();
    if (!Number.isFinite(firstTs) || !Number.isFinite(lastTs) || lastTs <= firstTs) {
      return [firstTs];
    }

    const candidates: number[] = [];
    if (range === "1w") {
      // Every calendar day
      for (let t = firstTs; t <= lastTs; t += 86400000) candidates.push(t);
    } else if (range === "1m") {
      // Every 7 days from the start
      for (let t = firstTs; t <= lastTs; t += 7 * 86400000) candidates.push(t);
      if (candidates[candidates.length - 1] !== lastTs) candidates.push(lastTs);
    } else if (range === "5y") {
      // Quarter-starts (Jan, Apr, Jul, Oct) — 20 ticks over 5y; thinned below.
      const start = new Date(firstTs);
      let m = start.getUTCMonth();
      const startQ = Math.ceil(m / 3) * 3;
      let cursor = new Date(Date.UTC(start.getUTCFullYear(), startQ, 1));
      while (cursor.getTime() <= lastTs) {
        candidates.push(cursor.getTime());
        cursor = new Date(Date.UTC(cursor.getUTCFullYear(), cursor.getUTCMonth() + 3, 1));
      }
    } else {
      // 3m / 6m / ytd / 1y → first day of each month
      const start = new Date(firstTs);
      let cursor = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 1));
      while (cursor.getTime() <= lastTs) {
        candidates.push(cursor.getTime());
        cursor = new Date(Date.UTC(cursor.getUTCFullYear(), cursor.getUTCMonth() + 1, 1));
      }
    }

    // Cap tick count so mobile + desktop layouts don't crowd labels.
    const MAX: Record<ChartRange, number> = isMobile
      ? { "1w": 5, "1m": 5, "3m": 4, "6m": 6, "ytd": 6, "1y": 6, "5y": 6 }
      : { "1w": 7, "1m": 5, "3m": 4, "6m": 6, "ytd": 7, "1y": 7, "5y": 8 };
    const max = MAX[range] ?? 6;
    if (candidates.length <= max) return candidates;
    const step = Math.ceil(candidates.length / max);
    return candidates.filter((_, i) => i % step === 0);
  }, [filtered, range, isMobile]);

  const chartData = useMemo(() => {
    const [yMin, yMax] = yDomain as [number, number];
    if (!Number.isFinite(yMin) || !Number.isFinite(yMax)) return filtered;
    const span = yMax - yMin;
    if (span <= 0) return filtered;
    return filtered.map((p: any) => ({
      ...p,
      // Numeric timestamp so the chart can render on a time-numerical
      // x-axis (the only way to get pixel-proportional time spacing).
      ts: new Date(p.date).getTime(),
      volumePriceY:
        typeof p.volumeScaled === "number"
          ? yMin + p.volumeScaled * 0.22 * span
          : null,
    }));
  }, [filtered, yDomain]);

  const hasAnyTarget =
    typeof targetLow === "number" ||
    typeof targetBase === "number" ||
    typeof targetHigh === "number";

  // Tints for the 3 target zones. Subtle so the price line stays the focus.
  // Primary variant bumps opacity ~2x so the scenario envelope reads as
  // a meaningful affordance rather than a faint wash (Phase 7.38).
  const redTint = isPrimary ? "rgba(248, 113, 113, 0.14)" : "rgba(248, 113, 113, 0.07)";
  const amberTint = isPrimary ? "rgba(251, 191, 36, 0.14)" : "rgba(251, 191, 36, 0.07)";
  const greenTint = isPrimary ? "rgba(74, 222, 128, 0.16)" : "rgba(74, 222, 128, 0.08)";

  const xMin = filtered[0]?.date;
  const xMax = filtered[filtered.length - 1]?.date;

  // Phase J2 — snap each event to the closest date in `filtered` and
  // attach the close price for dot Y. Drops events outside the visible
  // range; defensive against unsorted input.
  const eventsInRange = useMemo(() => {
    if (hiddenCats.has("Earnings")) return [];
    if (!Array.isArray(events) || events.length === 0 || filtered.length === 0) return [];
    const dateToClose = new Map<string, number>();
    const dates: string[] = [];
    for (const row of filtered) {
      dateToClose.set(row.date, row.close);
      dates.push(row.date);
    }
    // Sorted asc by build (priceSeries comes asc); ensure for binary search.
    const out: Array<PriceEvent & { snappedDate: string; snappedClose: number }> = [];
    for (const e of events) {
      if (!e?.date) continue;
      // Binary search for closest date string (ISO sorts lexicographically).
      let lo = 0, hi = dates.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (dates[mid] < e.date) lo = mid + 1; else hi = mid;
      }
      const candidate = dates[lo];
      // If the event date is before the chart range, skip.
      if (!candidate) continue;
      // Pick the closer of `candidate` vs `dates[lo-1]` (string distance ≈ day distance).
      let snapped = candidate;
      if (lo > 0) {
        const prev = dates[lo - 1];
        const dPrev = Math.abs(daysBetween(prev, e.date));
        const dCand = Math.abs(daysBetween(candidate, e.date));
        if (dPrev < dCand) snapped = prev;
      }
      // Only include if event date is within the visible window
      // (allow up to 7 days off either edge for robustness).
      const distFromRange = Math.abs(daysBetween(snapped, e.date));
      if (distFromRange > 14) continue;
      const close = dateToClose.get(snapped);
      if (typeof close !== "number") continue;
      out.push({ ...e, snappedDate: snapped, snappedClose: close });
    }
    return out;
  }, [events, filtered, hiddenCats]);

  // Phase J5 — snap axis events to the nearest visible date, then collapse
  // events that land within MIN_GAP_PCT of each other into a single cluster
  // marker (so a busy week of filings + news + revisions reads as one
  // hoverable pin instead of a smear of overlapping dots).
  const axisEventClusters = useMemo(() => {
    if (!Array.isArray(axisEvents) || axisEvents.length === 0 || filtered.length === 0) {
      return [] as Array<{ xPct: number; events: AxisEvent[]; impact: string }>;
    }
    const dates = filtered.map((r) => r.date);
    const lastIdx = filtered.length - 1;
    if (lastIdx <= 0) return [];

    const snapped: Array<AxisEvent & { xPct: number }> = [];
    for (const e of axisEvents) {
      if (!e?.date) continue;
      if (hiddenCats.has(axisEventCat(e.type))) continue;
      let lo = 0, hi = dates.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (dates[mid] < e.date) lo = mid + 1; else hi = mid;
      }
      let idx = lo;
      const cand = dates[lo];
      if (!cand) continue;
      if (lo > 0) {
        const prev = dates[lo - 1];
        if (Math.abs(daysBetween(prev, e.date)) < Math.abs(daysBetween(cand, e.date))) idx = lo - 1;
      }
      // Drop events that fall outside the visible window (with a small slack).
      if (Math.abs(daysBetween(dates[idx], e.date)) > 14) continue;
      snapped.push({ ...e, xPct: (idx / lastIdx) * 100 });
    }
    if (snapped.length === 0) return [];

    snapped.sort((a, b) => a.xPct - b.xPct);
    // Tier 4 — merge more aggressively on narrow screens so pins don't cram.
    const MIN_GAP_PCT = isMobile ? 4.0 : 2.4;
    const clusters: Array<{ xPct: number; events: AxisEvent[]; impact: string }> = [];
    for (const e of snapped) {
      const last = clusters[clusters.length - 1];
      if (last && Math.abs(e.xPct - last.xPct) <= MIN_GAP_PCT) {
        last.events.push(e);
        // Recenter on the cluster's mean x.
        last.xPct = last.events.reduce((s, ev: any) => s + ev.xPct, 0) / last.events.length;
      } else {
        clusters.push({ xPct: e.xPct, events: [e], impact: "neutral" });
      }
    }
    // Resolve a dominant impact tone per cluster: a clean directional cluster
    // keeps its color; up+down in the same cluster reads as "mixed".
    for (const c of clusters) {
      let up = 0, down = 0, other = 0;
      for (const ev of c.events) {
        if (ev.impact === "up") up++;
        else if (ev.impact === "down") down++;
        else other++;
      }
      c.impact = up > 0 && down > 0 ? "mixed" : up > 0 ? "up" : down > 0 ? "down" : (c.events[0]?.impact || "neutral");
    }
    return clusters;
  }, [axisEvents, filtered, hiddenCats, isMobile]);

  // Which filter categories actually have events in the data (so we only show
  // chips that do something). Computed from the unfiltered inputs.
  const availableCats = useMemo(() => {
    const present = new Set<string>();
    if (Array.isArray(events) && events.length > 0) present.add("Earnings");
    for (const e of axisEvents || []) present.add(axisEventCat(e.type));
    return EVENT_CAT_ORDER.filter((c) => present.has(c));
  }, [events, axisEvents]);

  // Click-to-open/pin state for the event-marker popovers (x-axis clusters +
  // on-line dots). Replaces the old fragile hover: the popover overflowed its
  // tiny pin wrapper, so moving the mouse toward it fired the wrapper's
  // mouseleave and closed it; hover also never fired on touch. One popover is
  // open at a time; dismiss via the pin again, an outside click, or Esc.
  const [openPopover, setOpenPopover] = useState<string | null>(null);
  const togglePopover = (key: string) =>
    setOpenPopover((prev) => (prev === key ? null : key));
  useEffect(() => {
    if (!openPopover) return;
    const onDown = (e: Event) => {
      const t = e.target as HTMLElement | null;
      if (t && t.closest("[data-chart-popover]")) return; // click on a pin or inside a popover
      setOpenPopover(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenPopover(null);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("touchstart", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("touchstart", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [openPopover]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div
        style={{
          display: "flex",
          justifyContent: isMobile ? "flex-start" : "flex-end",
          alignItems: "center",
          // On a phone the range row and the toggles wrap onto two lines
          // rather than running 480px wide through a 343px column.
          flexWrap: "wrap",
          rowGap: 6,
          minWidth: 0,
        }}
      >
        <div style={{ display: "flex", columnGap: isMobile ? 1 : 2, rowGap: 4, alignItems: "center", flexWrap: "wrap", minWidth: 0 }}>
          {RANGES.map((r) => (
            <button
              key={r.key}
              type="button"
              onClick={() => setRange(r.key)}
              style={{
                fontSize: isMobile ? "0.58rem" : "0.62rem",
                fontWeight: range === r.key ? 700 : 500,
                color: range === r.key ? "var(--accent, #1A8FD4)" : "var(--muted)",
                background:
                  range === r.key ? "rgba(26,143,212,0.12)" : "transparent",
                border: "none",
                borderRadius: 6,
                padding: isMobile ? "3px 5px" : "3px 8px",
                cursor: "pointer",
                fontFamily: "inherit",
                // Mobile review (D2): grow the hit area to ≥40px without bloating
                // the visual pill — center the small text in a taller flex box.
                ...(isMobile ? { minHeight: 40, display: "inline-flex", alignItems: "center", justifyContent: "center" } : null),
              }}
            >
              {r.label}
            </button>
          ))}
          {/* Toggle pills — declutter pass keeps SPY / MA / Markers behind
              opt-in toggles persisted in localStorage. */}
          <ChartTogglePill
            on={showSpy}
            onClick={toggleSpy}
            title={showSpy ? "Hide SPY benchmark line" : "Show SPY benchmark line"}
            isMobile={isMobile}
          >SPY</ChartTogglePill>
          <ChartTogglePill
            on={showSma}
            onClick={toggleSma}
            title={showSma ? "Hide 50d / 200d moving averages" : "Show 50d / 200d moving averages"}
            isMobile={isMobile}
          >MA</ChartTogglePill>
          <ChartTogglePill
            on={showVolume}
            onClick={toggleVolume}
            title={showVolume ? "Hide volume bars" : "Show volume bars"}
            isMobile={isMobile}
          >Vol</ChartTogglePill>
          {hasExtraMarkersAvailable && (
            <ChartTogglePill
              on={showExtraMarkers}
              onClick={toggleExtraMarkers}
              title={showExtraMarkers ? "Hide 52w / consensus / bear-bull markers" : "Show 52w / consensus / bear-bull markers"}
              isMobile={isMobile}
            >Markers</ChartTogglePill>
          )}
          {/* Phase J8 — per-category event filters (only when there's >1 type to filter). */}
          {availableCats.length >= 2 &&
            availableCats.map((cat) => (
              <ChartTogglePill
                key={`evfilter-${cat}`}
                on={!hiddenCats.has(cat)}
                onClick={() => toggleCat(cat)}
                title={hiddenCats.has(cat) ? `Show ${cat} markers` : `Hide ${cat} markers`}
                isMobile={isMobile}
              >{cat}</ChartTogglePill>
            ))}
        </div>
      </div>

      <div style={{ width: "100%", height: chartHeight, position: "relative" }}>
        {filtered.length > 1 ? (
          <ResponsiveContainer>
            <ComposedChart
              data={chartData}
              // 2026-05-17 — fixed right margin so the x-axis doesn't
              // shift when the user toggles +/− Markers. Width chosen to
              // fit the default 1-marker case cleanly; 8-marker mode
              // crowds slightly which is fine for opt-in display.
              margin={{ top: 6, right: RIGHT_MARGIN, bottom: 2, left: 0 }}
            >
              <CartesianGrid
                strokeDasharray="3 3"
                stroke={cc.grid}
                horizontal={true}
                vertical={false}
              />
              <XAxis
                // 2026-05-17 — time-numerical axis. The earlier categorical
                // axis placed each trading day in a fixed-width band, so
                // gaps between month-labels reflected trading-day counts
                // (Jan has 21, Feb 19, etc.) rather than elapsed time.
                // Users perceived this as uneven spacing. Numerical
                // timestamps give pixel-proportional time spacing.
                type="number"
                dataKey="ts"
                domain={["dataMin", "dataMax"]}
                scale="time"
                tick={{ fontSize: 10, fill: cc.axis }}
                tickLine={false}
                axisLine={{ stroke: cc.gridStrong }}
                ticks={xTicks}
                tickFormatter={(t: any) => formatTickFromTs(Number(t), range)}
              />
              <YAxis
                domain={yDomain}
                tick={{ fontSize: 10, fill: cc.axis }}
                tickLine={false}
                axisLine={false}
                width={44}
                tickFormatter={(v: number) => `$${Math.round(v)}`}
              />
              <Tooltip
                cursor={{ stroke: cc.cursor, strokeWidth: 1 }}
                // 2026-05-17 — z-index 1000 lifts the Recharts tooltip
                // wrapper above our HTML marker overlay (which is a
                // later DOM sibling in the chart container and was
                // otherwise rendering the dashed target reference line
                // on top of the tooltip card).
                wrapperStyle={{ zIndex: 1000, outline: "none" }}
                content={(tProps: any) => (
                  <PriceChartTooltip
                    {...tProps}
                    filtered={filtered}
                    showSpy={showSpy}
                    showSma={showSma}
                  />
                )}
              />

              {/* Phase J4 — markers no longer render via Recharts. Both
                  J1 (Customized SVG overlay) and J3 (built-in label on
                  ReferenceLine) failed to draw in production for reasons
                  we couldn't diagnose remotely. Markers + event dots are
                  now drawn as HTML overlays AFTER the chart (see below) —
                  pure CSS positioning, immune to whatever Recharts /
                  bundler interaction was breaking the SVG render path.
                  This branch keeps only the legacy fallback for callers
                  that pass `targetLow/Base/High` without a markers array. */}
              {!useMarkers && hasAnyTarget && xMin && xMax ? (
                <>
                  {/* Legacy bear/base/bull band tinting (pre-H1 callers) */}
                  {typeof targetLow === "number" && (
                    <ReferenceArea
                      y1={yDomain[0] as number}
                      y2={targetLow}
                      fill={redTint}
                      ifOverflow="visible"
                    />
                  )}
                  {typeof targetLow === "number" &&
                    typeof targetBase === "number" && (
                      <ReferenceArea
                        y1={targetLow}
                        y2={targetBase}
                        fill={amberTint}
                        ifOverflow="visible"
                      />
                    )}
                  {typeof targetBase === "number" &&
                    typeof targetHigh === "number" && (
                      <ReferenceArea
                        y1={targetBase}
                        y2={targetHigh}
                        fill={greenTint}
                        ifOverflow="visible"
                      />
                    )}

                  {/* Dashed line at base target */}
                  {typeof targetBase === "number" && (
                    <ReferenceLine
                      y={targetBase}
                      stroke="var(--tone-warn, #fbbf24)"
                      strokeDasharray="4 4"
                      strokeWidth={1.5}
                      label={{
                        value: `Base $${targetBase.toFixed(0)}`,
                        position: "insideTopRight",
                        fill: "var(--tone-warn)",
                        fontSize: 10,
                      }}
                    />
                  )}
                </>
              ) : null}

              <Line
                type="monotone"
                dataKey="close"
                stroke={cc.seriesPrimary}
                strokeWidth={1.6}
                dot={false}
                isAnimationActive={false}
              />

              {showSpy && (
                <Line
                  type="monotone"
                  dataKey="spyRebased"
                  stroke={cc.seriesMuted}
                  strokeWidth={1.1}
                  strokeDasharray="4 3"
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                  name="SPY"
                />
              )}
              {showSma && (
                <Line
                  type="monotone"
                  dataKey="sma50"
                  stroke="#fbbf24"
                  strokeWidth={1}
                  strokeOpacity={0.65}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                  name="SMA50"
                />
              )}
              {showSma && (
                <Line
                  type="monotone"
                  dataKey="sma200"
                  stroke="#a78bfa"
                  strokeWidth={1}
                  strokeOpacity={0.65}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                  name="SMA200"
                />
              )}

              {showVolume && (
                <Bar
                  dataKey="volumePriceY"
                  fill={cc.volumeBar}
                  isAnimationActive={false}
                  barSize={Math.max(1, Math.floor(180 / Math.max(1, chartData.length)))}
                  name="Volume"
                />
              )}

              {/* Phase J4 — event dots no longer rendered via Recharts.
                  See the HTML overlay below the chart wrapper. */}
            </ComposedChart>
          </ResponsiveContainer>
        ) : error === "auth" ? (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 8,
              height: "100%",
              color: "var(--muted)",
              fontSize: "0.8rem",
              textAlign: "center",
              padding: "0 16px",
            }}
          >
            <span>Session expired. Refresh to continue.</span>
            <button
              type="button"
              onClick={() => {
                if (typeof window !== "undefined") window.location.reload();
              }}
              style={{
                fontSize: "0.72rem",
                fontWeight: 600,
                color: "var(--accent, #1A8FD4)",
                background: "rgba(26,143,212,0.12)",
                border: "1px solid rgba(26,143,212,0.30)",
                borderRadius: 6,
                padding: "4px 10px",
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              Refresh page
            </button>
          </div>
        ) : (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              height: "100%",
              color: "var(--muted)",
              fontSize: "0.8rem",
            }}
          >
            Insufficient price history
          </div>
        )}

        {/* Phase J4 — HTML marker overlay. Pure CSS positioning, sits on
            top of the Recharts SVG. Two-layer:
              1. Reference lines + right-column labels (one per marker).
              2. Event dots ON the price line.
            All positions derived from `yDomain` (already includes markers)
            and known chart geometry constants below. Bypasses every
            Recharts-internal rendering surface that the J1/J3 attempts
            were depending on. */}
        {filtered.length > 1 && useMarkers && visibleMarkers && visibleMarkers.length > 0 && (
          <ChartMarkerOverlay
            markers={visibleMarkers}
            yDomain={yDomain as [number, number]}
            chartHeight={chartHeight}
            rightMargin={RIGHT_MARGIN}
            // 2026-05-17 — default mode (showExtraMarkers=false) renders
            // ONLY the dashed reference line for Dawo target, no chip/
            // label. The TargetStrip below the chart carries the
            // numeric breakdown so the on-chart chip was redundant.
            // Toggle `+ Markers` brings the full 8-chip view back.
            lineOnly={!showExtraMarkers}
          />
        )}
        {filtered.length > 1 && eventsInRange.length > 0 && (
          <ChartEventDotsOverlay
            events={eventsInRange}
            filtered={filtered}
            yDomain={yDomain as [number, number]}
            chartHeight={chartHeight}
            rightMargin={RIGHT_MARGIN}
            openKey={openPopover}
            onToggle={togglePopover}
          />
        )}
        {filtered.length > 1 && axisEventClusters.length > 0 && (
          <ChartAxisEventsOverlay
            clusters={axisEventClusters}
            chartHeight={chartHeight}
            rightMargin={RIGHT_MARGIN}
            openKey={openPopover}
            onToggle={togglePopover}
          />
        )}
      </div>

      {/* 2026-05-17 — event-chip legend dropped. The in-line event dots
          already convey position + (on hover) the same info the chips
          carried, and the chips ate 50-80px of vertical real estate that
          mattered most on mobile. */}
    </div>
  );
}

// Phase J4 — chart geometry constants. The Recharts ComposedChart in this
// component uses these exact values; the HTML overlay below mirrors them
// to position lines + labels + dots over the same plot area.
const CHART_PLOT_TOP = 6;            // ComposedChart margin.top
const CHART_X_AXIS_HEIGHT = 30;      // recharts default XAxis height
const CHART_BOTTOM_MARGIN = 2;       // ComposedChart margin.bottom
const CHART_Y_AXIS_WIDTH = 44;       // YAxis width prop
// Phase N1g — single-lane layout with leader-line collision avoidance.
// When two labels would collide vertically, the lower one is pushed
// down (preserving order) and a thin diagonal leader line connects
// each displaced label back to its actual price line. The N1f two-lane
// layout was visually noisy; this is the standard treatment used by
// professional charts (Bloomberg, FactSet) for stacked annotations.
const USE_MARKERS_RIGHT_MARGIN = 110;
// 2026-05-17 — 2-line chip (value on top, label below). Both visible, no
// truncation. Chip carries a tone-colored border + solid bg so the
// label reads even when the price line passes through.
const MARKER_LABEL_WIDTH = 110;
const MARKER_LABEL_HEIGHT = 14;
const MARKER_LABEL_RIGHT_INSET = 2;
const MARKER_MIN_LABEL_GAP_PX = 16;

function plotBottomPx(chartHeight: number): number {
  return chartHeight - CHART_X_AXIS_HEIGHT - CHART_BOTTOM_MARGIN;
}

function valueToYPx(value: number, yDomain: [number, number], chartHeight: number): number {
  const [yMin, yMax] = yDomain;
  const span = yMax - yMin;
  const plotTop = CHART_PLOT_TOP;
  const plotBottom = plotBottomPx(chartHeight);
  const plotHeight = plotBottom - plotTop;
  if (!Number.isFinite(span) || span <= 0) return plotTop + plotHeight / 2;
  const clampedValue = Math.max(yMin, Math.min(yMax, value));
  return plotTop + ((yMax - clampedValue) / span) * plotHeight;
}

function ChartMarkerOverlay({
  markers,
  yDomain,
  chartHeight,
  rightMargin,
  lineOnly = false,
}: {
  markers: PriceMarker[];
  yDomain: [number, number];
  chartHeight: number;
  rightMargin: number;
  /** When true, render only the horizontal reference lines — skip the
   *  $value/label chips + leader-line layer. Used in the default
   *  declutter pass where the TargetStrip below the chart carries the
   *  numeric breakdown. */
  lineOnly?: boolean;
}) {
  // Phase N1g — single-lane labels with vertical push + leader lines.
  //
  // Algorithm:
  //   1. Compute every marker's Y in pixels (anchorY) and the desired
  //      label-top position (anchorY - LABEL_HEIGHT/2).
  //   2. Sort top-to-bottom and walk forward, pushing each label DOWN
  //      whenever the previous one is too close (`< MIN_GAP`).
  //   3. After the forward pass, walk BACKWARD from the bottom: if any
  //      label has been pushed past the plot bottom, push earlier labels
  //      UP to reclaim space. This is a standard pie-chart leader-line
  //      smoothing pass.
  //   4. For any label whose final position differs from its true anchor
  //      by more than 1px, render a thin leader line from the right edge
  //      of the plot at anchorY, bending diagonally to the label's
  //      vertical center.
  const plotTop = CHART_PLOT_TOP;
  const plotBottom = plotBottomPx(chartHeight);

  const sorted = [...markers]
    .map((m) => {
      const anchorY = valueToYPx(m.value, yDomain, chartHeight);
      return { m, anchorY };
    })
    .sort((a, b) => a.anchorY - b.anchorY);

  // Forward pass — push down on collision.
  const placed = sorted.map((s) => ({
    ...s,
    labelTop: s.anchorY - MARKER_LABEL_HEIGHT / 2,
  }));
  for (let i = 1; i < placed.length; i++) {
    const minTop = placed[i - 1].labelTop + MARKER_MIN_LABEL_GAP_PX;
    if (placed[i].labelTop < minTop) {
      placed[i].labelTop = minTop;
    }
  }
  // Backward pass — if the last label pushed past plot bottom, walk
  // back pushing earlier labels up so the whole stack fits.
  const maxTop = plotBottom - MARKER_LABEL_HEIGHT;
  for (let i = placed.length - 1; i >= 0; i--) {
    if (placed[i].labelTop > maxTop) {
      placed[i].labelTop = maxTop;
    }
    if (i > 0) {
      const cap = placed[i].labelTop - MARKER_MIN_LABEL_GAP_PX;
      if (placed[i - 1].labelTop > cap) {
        placed[i - 1].labelTop = cap;
      }
    }
  }
  // Top boundary clamp — if first label was pushed above plot top.
  if (placed.length > 0 && placed[0].labelTop < plotTop) {
    placed[0].labelTop = plotTop;
    for (let i = 1; i < placed.length; i++) {
      const minTop = placed[i - 1].labelTop + MARKER_MIN_LABEL_GAP_PX;
      if (placed[i].labelTop < minTop) {
        placed[i].labelTop = minTop;
      }
    }
  }

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        pointerEvents: "none",
        // Sit BELOW the Recharts tooltip wrapper (zIndex 1000) so the
        // hover card always reads over the marker reference lines.
        zIndex: 1,
      }}
    >
      {/* Leader-line layer — only rendered when chips are visible. In
          line-only mode the reference line itself is the only visual. */}
      {!lineOnly && (
        <svg
          style={{
            position: "absolute",
            top: 0,
            right: 0,
            width: rightMargin,
            height: "100%",
            pointerEvents: "none",
          }}
          aria-hidden
        >
          {placed.map(({ m, anchorY, labelTop }) => {
            const labelMidY = labelTop + MARKER_LABEL_HEIGHT / 2;
            if (Math.abs(labelMidY - anchorY) < 1.5) return null;
            const color = TONE_COLORS[m.tone];
            const opacity = m.thick ? 0.55 : m.tone === "muted" ? 0.35 : 0.4;
            const labelLeftX =
              rightMargin - MARKER_LABEL_RIGHT_INSET - MARKER_LABEL_WIDTH;
            const stubX = 6;
            return (
              <polyline
                key={`leader-${m.id}`}
                points={`0,${anchorY} ${stubX},${anchorY} ${labelLeftX - 4},${labelMidY}`}
                fill="none"
                stroke={color}
                strokeWidth={0.8}
                strokeOpacity={opacity}
              />
            );
          })}
        </svg>
      )}

      {placed.map(({ m, anchorY, labelTop }) => {
        const color = TONE_COLORS[m.tone];
        const dashStyle = m.style === "dash" ? "dashed" : m.style === "dot" ? "dotted" : "solid";
        // In line-only mode the lone reference line is the entire
        // marker visual, so render it slightly fainter so it doesn't
        // compete with the price line.
        const lineThickness = lineOnly ? 1 : m.thick ? 1.5 : 1;
        const lineOpacity = lineOnly
          ? 0.32
          : m.thick ? 0.55 : m.tone === "muted" ? 0.38 : 0.4;
        const labelOpacity = m.thick ? 0.9 : m.tone === "muted" ? 0.7 : 0.75;
        return (
          <React.Fragment key={m.id}>
            {/* Reference line at the marker's true Y. Anchors the leader
                visually — same color across line + leader + label. */}
            <div
              style={{
                position: "absolute",
                top: anchorY,
                left: CHART_Y_AXIS_WIDTH,
                // In line-only mode there's no chip in the right gutter,
                // so let the line extend to the chart edge instead of
                // stopping at the gutter inset.
                right: lineOnly ? 4 : rightMargin,
                height: 0,
                borderTop: `${lineThickness}px ${lineOnly ? "dashed" : dashStyle} ${color}`,
                opacity: lineOpacity,
              }}
            />
            {lineOnly && (
              // Quiet inline label: just "$258 Target" floating above the
              // right end of the dashed line, no chip / border / bg. Tone
              // color tints the value; the trailing word reads in muted
              // white so the eye lands on the price first.
              <div
                style={{
                  position: "absolute",
                  top: Math.max(2, anchorY - 14),
                  right: 6,
                  fontSize: 9.5,
                  fontFamily: "var(--mono, ui-monospace, monospace)",
                  letterSpacing: "0.02em",
                  lineHeight: 1,
                  whiteSpace: "nowrap",
                  pointerEvents: "none",
                }}
              >
                <span style={{ color, fontWeight: m.thick ? 700 : 600, opacity: 0.85 }}>
                  ${m.value.toFixed(m.value < 100 ? 2 : 0)}
                </span>
                <span style={{ color: "var(--muted)", fontWeight: 400, marginLeft: 4 }}>
                  {m.label}
                </span>
              </div>
            )}
            {!lineOnly && (
              // Quiet right-margin label, borderless. Uses the
              // collision-resolved labelTop (not the raw anchorY) so
              // the forward/backward stacking pass spreads adjacent
              // markers vertically. Subtle text shadow keeps the
              // label readable when the chart line passes underneath
              // (no opaque chip bg required).
              <div
                title={`${m.label} · $${m.value.toFixed(m.value < 100 ? 2 : 0)}`}
                style={{
                  position: "absolute",
                  top: labelTop + MARKER_LABEL_HEIGHT / 2 - 7,
                  right: 6,
                  fontSize: 10,
                  fontFamily: "var(--mono, ui-monospace, monospace)",
                  letterSpacing: "0.02em",
                  lineHeight: 1,
                  whiteSpace: "nowrap",
                  pointerEvents: "auto",
                  textShadow:
                    "0 0 4px rgba(10,11,13,0.95), 0 0 4px rgba(10,11,13,0.95), 0 0 6px rgba(10,11,13,0.85)",
                }}
              >
                <span style={{ color, fontWeight: m.thick ? 700 : 600, opacity: 0.95 }}>
                  ${m.value.toFixed(m.value < 100 ? 2 : 0)}
                </span>
                <span style={{ color: "var(--muted)", fontWeight: 500, marginLeft: 4 }}>
                  {m.label}
                </span>
              </div>
            )}
          </React.Fragment>
        );
      })}
    </div>
  );
}

// Phase J7 — surface the market-adjusted reaction the attribution engine
// computes. A `drove` event gets a bold ± chip ("moved the price"); a `muted`
// event reads "priced in" (the key insight — a beat the market shrugged off
// looks identical to one that ran, without this). Returns null when there's no
// reaction data so older rows render unchanged.
function reactionChip(
  pct?: number | null,
  cls?: "drove" | "muted" | "modest" | null,
): React.ReactNode {
  if (cls == null || pct == null || !Number.isFinite(pct)) return null;
  const p = `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
  let bg: string, fg: string, text: string;
  if (cls === "drove") {
    const up = pct >= 0;
    bg = up ? "rgba(22,163,74,0.18)" : "rgba(220,38,38,0.18)";
    fg = up ? "#4ade80" : "#f87171";
    text = `${up ? "▲" : "▼"} ${p} · moved the price`;
  } else if (cls === "muted") {
    bg = "rgba(148,163,184,0.14)";
    fg = "var(--muted)";
    text = `≈ flat (${p}) · priced in`;
  } else {
    bg = "rgba(148,163,184,0.14)";
    fg = "rgba(232,234,237,0.82)";
    text = `${p} · modest reaction`;
  }
  return (
    <span
      style={{
        display: "inline-block",
        marginTop: 4,
        padding: "1px 6px",
        borderRadius: 5,
        fontSize: "0.62rem",
        fontWeight: 700,
        background: bg,
        color: fg,
        whiteSpace: "nowrap",
      }}
    >
      {text}
    </span>
  );
}

// A muted reaction → hollow marker (de-emphasized: "priced in"); a drove
// reaction → solid + halo ring. Returns the partial style overrides applied to
// the marker fill so both the on-line dots and the axis pins speak the same
// visual language.
function reactionFill(cls: "drove" | "muted" | "modest" | null | undefined, color: string): {
  background: string;
  border: string;
  ring: string | null;
} {
  if (cls === "muted") {
    return { background: "transparent", border: `1.5px solid ${color}`, ring: null };
  }
  if (cls === "drove") {
    return { background: color, border: "1.5px solid rgba(0,0,0,0.55)", ring: color };
  }
  return { background: color, border: "1.5px solid rgba(0,0,0,0.5)", ring: null };
}

// Shared themed popover shell for the event markers (x-axis clusters +
// on-line dots). Surface tokens (light in light mode, matching the app's
// other blurbs like Jargon) instead of the old hardcoded near-black; scrolls
// when the content overflows; pointer-events:auto so it can be read /
// scrolled / clicked without closing. `data-chart-popover` lets the parent's
// outside-click handler ignore clicks landing inside it. (2026-06-17)
function ChartEventPopover({
  anchor,
  children,
}: {
  anchor: React.CSSProperties;
  children: React.ReactNode;
}) {
  return (
    <div
      data-chart-popover
      role="dialog"
      style={{
        position: "absolute",
        ...anchor,
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: "8px 10px",
        width: 240,
        maxWidth: 240,
        maxHeight: 260,
        overflowY: "auto",
        boxShadow: "var(--elev-3, 0 12px 32px rgba(0,0,0,0.45))",
        zIndex: 1001,
        color: "var(--text)",
        textAlign: "left",
        whiteSpace: "normal",
        pointerEvents: "auto",
      }}
    >
      {children}
    </div>
  );
}

function ChartEventDotsOverlay({
  events,
  filtered,
  yDomain,
  chartHeight,
  rightMargin,
  openKey,
  onToggle,
}: {
  events: Array<PriceEvent & { snappedDate: string; snappedClose: number }>;
  filtered: PriceRow[];
  yDomain: [number, number];
  chartHeight: number;
  rightMargin: number;
  openKey: string | null;
  onToggle: (key: string) => void;
}) {
  // Build a date → index map once for O(1) lookup.
  const dateIndex = new Map<string, number>();
  filtered.forEach((row, i) => dateIndex.set(row.date, i));
  const lastIdx = filtered.length - 1;

  const fmtDate = (iso: string): string => {
    if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return iso || "";
    const [y, m, d] = iso.slice(0, 10).split("-");
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return `${months[Number(m) - 1] || m} ${Number(d)}, ${y}`;
  };

  return (
    <div
      style={{
        position: "absolute",
        top: CHART_PLOT_TOP,
        left: CHART_Y_AXIS_WIDTH,
        right: rightMargin,
        height: plotBottomPx(chartHeight) - CHART_PLOT_TOP,
        pointerEvents: "none",
        zIndex: 4,
      }}
    >
      {(() => {
        // Tier 4 — group dots by snapped date so a same-date earnings + guidance
        // pair reads as ONE marker with a count badge, not overlapping dots.
        const groups = new Map<string, Array<PriceEvent & { snappedDate: string; snappedClose: number }>>();
        for (const e of events) {
          const arr = groups.get(e.snappedDate);
          if (arr) arr.push(e);
          else groups.set(e.snappedDate, [e]);
        }
        return Array.from(groups.values()).map((grp) => {
          const head = grp[0];
          const idx = dateIndex.get(head.snappedDate);
          if (idx == null || lastIdx <= 0) return null;
          const xPct = (idx / lastIdx) * 100;
          const yPx = valueToYPx(head.snappedClose, yDomain, chartHeight) - CHART_PLOT_TOP;
          const count = grp.length;
          const color = EVENT_COLOR[head.classification] || EVENT_COLOR.reported;
          // Group reaction emphasis: any drove → halo; all muted → hollow. A
          // multi-count marker stays solid so its count badge reads cleanly.
          const hasDrove = grp.some((e) => e.reactionClass === "drove");
          const allMuted = grp.every((e) => e.reactionClass === "muted");
          const groupClass = hasDrove ? "drove" : allMuted ? "muted" : null;
          const fill = reactionFill(count > 1 ? (hasDrove ? "drove" : null) : groupClass, color);
          const key = `dot:${head.snappedDate}`;
          const isActive = openKey === key;
          const below = yPx < 96;
          const anchorRight = xPct > 68;
          const anchorLeft = xPct < 32;
          const size = count > 1 ? 15 : 12;
          return (
            <div
              key={head.snappedDate}
              data-chart-popover
              style={{
                position: "absolute",
                top: yPx,
                left: `${xPct}%`,
                transform: "translate(-50%, -50%)",
                pointerEvents: "auto",
              }}
            >
              <div
                role="button"
                tabIndex={0}
                aria-haspopup="dialog"
                aria-expanded={isActive}
                aria-label={`${head.date}${count > 1 ? ` (${count} events)` : ` ${legendLabelFor(head)}`}`}
                onClick={() => onToggle(key)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onToggle(key); }
                }}
                style={{
                  width: size,
                  height: size,
                  borderRadius: count > 1 ? 5 : "50%",
                  background: fill.background,
                  border: fill.border,
                  boxShadow: isActive
                    ? `0 0 0 2px rgba(148,163,184,0.9), 0 0 6px ${color}`
                    : fill.ring
                    ? `0 0 0 2px ${fill.ring}66, 0 0 0 3px rgba(0,0,0,0.45)`
                    : "0 0 0 2px rgba(0,0,0,0.45)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: "pointer",
                  transition: "box-shadow 0.12s ease",
                }}
              >
                {count > 1 && (
                  <span style={{ fontSize: 8.5, fontWeight: 800, color: "#fff", lineHeight: 1 }}>
                    {count}
                  </span>
                )}
              </div>
              {isActive && (
                <ChartEventPopover
                  anchor={{
                    [below ? "top" : "bottom"]: 16,
                    left: anchorLeft ? 0 : anchorRight ? "auto" : "50%",
                    right: anchorRight ? 0 : "auto",
                    transform: anchorLeft || anchorRight ? "none" : "translateX(-50%)",
                  }}
                >
                  <div style={{ color: "var(--muted)", fontSize: "0.66rem", marginBottom: 4 }}>
                    {fmtDate(head.date)}
                  </div>
                  {grp.map((e, j) => (
                    <div key={e.id} style={{ marginBottom: j < count - 1 ? 7 : 0 }}>
                      <div style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.03em", fontWeight: 600 }}>
                        {e.kind === "guidance" ? "Guidance" : "Earnings"}
                      </div>
                      <div style={{ fontSize: "0.74rem", fontWeight: 600, marginTop: 1, lineHeight: 1.3 }}>
                        {legendLabelFor(e)}
                      </div>
                      {e.detail && (
                        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 1, lineHeight: 1.35 }}>
                          {e.detail}
                        </div>
                      )}
                      {reactionChip(e.reactionPct, e.reactionClass)}
                    </div>
                  ))}
                </ChartEventPopover>
              )}
            </div>
          );
        });
      })()}
    </div>
  );
}

// Phase J5 — annotation lane near the x-axis. Each cluster is one hoverable
// pin; hovering opens a factual popover listing the event(s) at that date.
// pointerEvents are scoped to the pins so the chart tooltip still works
// everywhere else.
function ChartAxisEventsOverlay({
  clusters,
  chartHeight,
  rightMargin,
  openKey,
  onToggle,
}: {
  clusters: Array<{ xPct: number; events: AxisEvent[]; impact: string }>;
  chartHeight: number;
  rightMargin: number;
  openKey: string | null;
  onToggle: (key: string) => void;
}) {
  // Lane sits just above the x-axis baseline.
  const laneBottom = CHART_X_AXIS_HEIGHT - 6;

  const fmtDate = (iso: string): string => {
    if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return iso || "";
    const [y, m, d] = iso.slice(0, 10).split("-");
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return `${months[Number(m) - 1] || m} ${Number(d)}, ${y}`;
  };

  return (
    <div
      style={{
        position: "absolute",
        top: 0,
        left: CHART_Y_AXIS_WIDTH,
        right: rightMargin,
        height: chartHeight,
        pointerEvents: "none",
        // Above the price line + marker overlays, below the Recharts tooltip.
        zIndex: 3,
      }}
    >
      {clusters.map((c, i) => {
        const color = AXIS_EVENT_COLOR[c.impact] || AXIS_EVENT_COLOR.neutral;
        const key = `axis:${i}`;
        const isActive = openKey === key;
        const count = c.events.length;
        // drove/muted visual language (shared with the on-line dots): a cluster
        // with any market-moving event gets a halo; an all-muted cluster reads
        // hollow ("priced in").
        const hasDrove = c.events.some((e) => e.reactionClass === "drove");
        const allMuted = count > 0 && c.events.every((e) => e.reactionClass === "muted");
        // Edge-aware popover anchoring so it never clips off the plot.
        const anchorRight = c.xPct > 68;
        const anchorLeft = c.xPct < 32;
        return (
          <div
            key={`axisev-${i}-${c.events[0]?.date}`}
            data-chart-popover
            style={{
              position: "absolute",
              bottom: laneBottom,
              left: `${c.xPct}%`,
              transform: "translateX(-50%)",
              pointerEvents: "auto",
            }}
          >
            {/* The pin */}
            <div
              role="button"
              tabIndex={0}
              aria-haspopup="dialog"
              aria-expanded={isActive}
              aria-label={`${count} event${count > 1 ? "s" : ""} on ${c.events[0]?.date}`}
              onClick={() => onToggle(key)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onToggle(key); }
              }}
              style={{
                width: count > 1 ? 15 : 11,
                height: count > 1 ? 15 : 11,
                borderRadius: count > 1 ? 5 : "50%",
                background: allMuted ? "transparent" : color,
                border: allMuted ? `1.5px solid ${color}` : "1.5px solid rgba(0,0,0,0.55)",
                boxShadow: isActive
                  ? `0 0 0 2px rgba(148,163,184,0.9), 0 0 6px ${color}`
                  : hasDrove
                  ? `0 0 0 2px ${color}66, 0 0 0 3px rgba(148,163,184,0.6)`
                  : "0 0 0 1.5px rgba(148,163,184,0.6)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                cursor: "pointer",
                transition: "box-shadow 0.12s ease",
              }}
            >
              {count > 1 && (
                <span style={{ fontSize: 8.5, fontWeight: 800, color: "#fff", lineHeight: 1 }}>
                  {count}
                </span>
              )}
            </div>

            {/* Popover — opens upward from the lane. All events render; the
                shell scrolls when the cluster is long (no more silent cap). */}
            {isActive && (
              <ChartEventPopover
                anchor={{
                  bottom: 22,
                  left: anchorLeft ? 0 : anchorRight ? "auto" : "50%",
                  right: anchorRight ? 0 : "auto",
                  transform: anchorLeft || anchorRight ? "none" : "translateX(-50%)",
                }}
              >
                <div style={{ color: "var(--muted)", fontSize: "0.66rem", marginBottom: 5 }}>
                  {fmtDate(c.events[0]?.date)}
                </div>
                {c.events.map((ev, j) => {
                  const evColor = AXIS_EVENT_COLOR[ev.impact] || AXIS_EVENT_COLOR.neutral;
                  return (
                    <div key={j} style={{ marginBottom: j < c.events.length - 1 ? 7 : 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span
                          aria-hidden
                          style={{
                            width: 7, height: 7, borderRadius: "50%", background: evColor,
                            flexShrink: 0, boxShadow: "0 0 0 1px rgba(0,0,0,0.4)",
                          }}
                        />
                        <span style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.03em", fontWeight: 600 }}>
                          {AXIS_EVENT_TYPE_LABEL[ev.type] || ev.type}
                        </span>
                      </div>
                      {ev.url ? (
                        <a
                          href={ev.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{
                            display: "block",
                            fontSize: "0.74rem",
                            fontWeight: 600,
                            color: "var(--accent, #1A8FD4)",
                            marginTop: 1,
                            lineHeight: 1.3,
                            textDecoration: "none",
                          }}
                        >
                          {ev.title} <span aria-hidden style={{ opacity: 0.7 }}>↗</span>
                        </a>
                      ) : (
                        <div style={{ fontSize: "0.74rem", fontWeight: 600, color: "var(--text)", marginTop: 1, lineHeight: 1.3 }}>
                          {ev.title}
                        </div>
                      )}
                      {ev.description && (
                        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 1, lineHeight: 1.35 }}>
                          {ev.description}
                        </div>
                      )}
                      {reactionChip(ev.reactionPct, ev.reactionClass)}
                    </div>
                  );
                })}
              </ChartEventPopover>
            )}
          </div>
        );
      })}
    </div>
  );
}

function EventLegend({ events }: { events: PriceEvent[] }) {
  const now = new Date();
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
        gap: 6,
        marginTop: 4,
      }}
    >
      {events.map((e) => {
        const w = weeksAgo(e.date, now);
        const color = EVENT_COLOR[e.classification] || EVENT_COLOR.reported;
        const label = legendLabelFor(e);
        return (
          <div
            key={e.id}
            title={e.detail || `${e.date} · ${label}`}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              fontSize: "0.7rem",
              color: "var(--muted)",
              lineHeight: 1.3,
            }}
          >
            <span
              aria-hidden
              style={{
                width: 8,
                height: 8,
                borderRadius: 999,
                background: color,
                flexShrink: 0,
                boxShadow: "0 0 0 1.5px rgba(0,0,0,0.4)",
              }}
            />
            {w !== null && (
              <span
                style={{
                  fontFamily: "var(--mono, ui-monospace, monospace)",
                  color: "var(--muted)",
                  fontWeight: 600,
                  fontSize: "0.66rem",
                  minWidth: 24,
                }}
              >
                w{w}
              </span>
            )}
            <span style={{ color: "var(--text)", fontSize: "0.72rem" }}>
              {label}
            </span>
          </div>
        );
      })}
    </div>
  );
}

// Phase J3 — MarkerLabelColumn + EventDotLayer (the Customized-based
// helpers from J1+J2) deleted. Markers now use Recharts' built-in
// `<ReferenceLine label>` (known-good rendering path); event dots use
// the native `<Scatter>` component which integrates with the chart's
// existing axis scales. The earlier Customized layers never drew on
// production for reasons we couldn't fully diagnose remotely.

// Range-aware tick formatter for the time-numerical x-axis.
// Used by both the chart axis and (potentially) the cursor label.
function formatTickFromTs(ts: number, range: ChartRange): string {
  if (!Number.isFinite(ts)) return "";
  const dt = new Date(ts);
  const months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  const mShort = months[dt.getUTCMonth()] || "";
  const day = dt.getUTCDate();
  const yShort = String(dt.getUTCFullYear()).slice(2);
  if (range === "1w" || range === "1m" || range === "3m") return `${mShort} ${day}`;
  if (range === "5y") return `${mShort} '${yShort}`;
  return mShort; // 6m / ytd / 1y → month-only
}

// 2026-05-17 — small toggle pill used for SPY / MA / Markers controls.
function ChartTogglePill({
  on,
  onClick,
  title,
  isMobile,
  children,
}: {
  on: boolean;
  onClick: () => void;
  title: string;
  isMobile?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      style={{
        fontSize: isMobile ? "0.58rem" : "0.62rem",
        fontWeight: on ? 700 : 500,
        color: on ? "var(--accent, #1A8FD4)" : "var(--muted)",
        background: on ? "rgba(26,143,212,0.12)" : "transparent",
        border: "1px dashed var(--border)",
        borderRadius: 6,
        padding: isMobile ? "2px 6px" : "2px 8px",
        marginLeft: 4,
        cursor: "pointer",
        fontFamily: "inherit",
        whiteSpace: "nowrap",
        // Mobile review (D2): ≥40px hit area, text centered, visual size kept.
        ...(isMobile ? { minHeight: 40, display: "inline-flex", alignItems: "center", justifyContent: "center" } : null),
      }}
    >
      {on ? "− " : "+ "}{children}
    </button>
  );
}

// Custom tooltip: date, price, intraday %, % since range start, vs SPY, MA values.
function PriceChartTooltip({
  active,
  label,
  payload,
  filtered,
  showSpy,
  showSma,
}: {
  active?: boolean;
  label?: string;
  payload?: any[];
  filtered: Array<PriceRow & { spyRebased?: number | null; sma50?: number | null; sma200?: number | null }>;
  showSpy: boolean;
  showSma: boolean;
}) {
  if (!active || !payload || payload.length === 0) return null;
  // The payload entry whose dataKey is "close" carries the hovered row.
  const closeEntry = payload.find((p) => p && p.dataKey === "close") || payload[0];
  const row = closeEntry?.payload as (PriceRow & { spyRebased?: number | null; sma50?: number | null; sma200?: number | null }) | undefined;
  if (!row) return null;
  const close = typeof row.close === "number" ? row.close : null;
  const date = row.date || label || "";

  // Intraday % vs previous trading day.
  const idx = filtered.findIndex((r) => r.date === row.date);
  const prevClose = idx > 0 ? filtered[idx - 1].close : null;
  const intradayPct =
    typeof close === "number" && typeof prevClose === "number" && prevClose > 0
      ? ((close - prevClose) / prevClose) * 100
      : null;

  // % since visible range start.
  const firstClose = filtered[0]?.close;
  const rangePct =
    typeof close === "number" && typeof firstClose === "number" && firstClose > 0
      ? ((close - firstClose) / firstClose) * 100
      : null;

  // SPY rebased delta vs price delta (rough alpha proxy).
  const spyRebased = row.spyRebased;
  const firstSpyRebased = filtered.find((r) => typeof r.spyRebased === "number")?.spyRebased;
  const spyRangePct =
    typeof spyRebased === "number" && typeof firstSpyRebased === "number" && firstSpyRebased > 0
      ? ((spyRebased - firstSpyRebased) / firstSpyRebased) * 100
      : null;

  // Format helpers.
  const fmtPct = (n: number | null) => {
    if (n == null || !Number.isFinite(n)) return "—";
    const sign = n >= 0 ? "+" : "";
    return `${sign}${n.toFixed(2)}%`;
  };
  const toneColor = (n: number | null) => {
    if (n == null || !Number.isFinite(n)) return "var(--muted)";
    return n >= 0 ? "#4ade80" : "#f87171";
  };

  // Date label like "May 14, 2026".
  let dateLabel = date;
  if (date && /^\d{4}-\d{2}-\d{2}/.test(date)) {
    const [y, m, d] = date.slice(0, 10).split("-");
    const months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    dateLabel = `${months[Number(m) - 1] || m} ${Number(d)}, ${y}`;
  }

  return (
    <div
      style={{
        // Theme surface tokens (light in light mode, consistent with the app's
        // other blurbs) instead of the old hardcoded near-black, which read as
        // a black card in light mode. var(--card2) is opaque in both themes.
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: "8px 10px",
        fontSize: "0.75rem",
        color: "var(--text)",
        minWidth: 180,
        maxWidth: 280,
        boxShadow: "var(--elev-3, 0 12px 32px rgba(0,0,0,0.45))",
        // Bump above default Recharts cursor/grid so nothing renders
        // visually on top of the card.
        zIndex: 10,
      }}
    >
      <div style={{ color: "var(--muted)", fontSize: "0.68rem", marginBottom: 4 }}>
        {dateLabel}
      </div>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 4 }}>
        <span style={{ fontWeight: 700, fontSize: "0.92rem" }}>
          {typeof close === "number" ? `$${close.toFixed(2)}` : "—"}
        </span>
        {intradayPct != null && (
          <span style={{ color: toneColor(intradayPct), fontSize: "0.72rem", fontWeight: 600 }}>
            {fmtPct(intradayPct)}
          </span>
        )}
      </div>
      <div style={{ color: "var(--muted)", fontSize: "0.68rem", lineHeight: 1.45 }}>
        <span>Since range start: </span>
        <span style={{ color: toneColor(rangePct), fontWeight: 600 }}>{fmtPct(rangePct)}</span>
        {showSpy && spyRangePct != null && (
          <>
            <span> · vs SPY </span>
            <span style={{ color: toneColor(spyRangePct), fontWeight: 600 }}>
              {fmtPct(spyRangePct)}
            </span>
          </>
        )}
      </div>
      {showSma && (typeof row.sma50 === "number" || typeof row.sma200 === "number") && (
        <div
          style={{
            color: "var(--muted)",
            fontSize: "0.66rem",
            marginTop: 4,
            paddingTop: 4,
            borderTop: "1px solid var(--border)",
            lineHeight: 1.4,
          }}
        >
          {typeof row.sma50 === "number" && (
            <span>
              <span style={{ color: "#fbbf24", fontWeight: 700 }}>●</span> 50d MA{" "}
              <span style={{ color: "var(--text)", fontWeight: 600 }}>
                ${row.sma50.toFixed(2)}
              </span>
            </span>
          )}
          {typeof row.sma50 === "number" && typeof row.sma200 === "number" && (
            <span style={{ color: "var(--muted)", margin: "0 6px" }}>·</span>
          )}
          {typeof row.sma200 === "number" && (
            <span>
              <span style={{ color: "#a78bfa", fontWeight: 700 }}>●</span> 200d MA{" "}
              <span style={{ color: "var(--text)", fontWeight: 600 }}>
                ${row.sma200.toFixed(2)}
              </span>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
