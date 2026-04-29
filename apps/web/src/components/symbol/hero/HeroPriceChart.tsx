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

import React, { useMemo, useState } from "react";
import {
  CartesianGrid,
  ComposedChart,
  Customized,
  Line,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PriceEvent } from "./priceEventClassifier";
import { legendLabelFor, weeksAgo } from "./priceEventClassifier";

export type PriceRow = {
  date: string; // ISO "YYYY-MM-DD"
  close: number;
};

type Range = "1m" | "3m" | "6m" | "1y" | "5y";
const RANGES: { key: Range; label: string }[] = [
  { key: "1m", label: "1M" },
  { key: "3m", label: "3M" },
  { key: "6m", label: "6M" },
  { key: "1y", label: "1Y" },
  { key: "5y", label: "5Y" },
];

function cutoffForRange(r: Range): string {
  const now = new Date();
  const d = new Date(now);
  switch (r) {
    case "1m":
      d.setMonth(now.getMonth() - 1);
      break;
    case "3m":
      d.setMonth(now.getMonth() - 3);
      break;
    case "6m":
      d.setMonth(now.getMonth() - 6);
      break;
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
  muted: "rgba(255,255,255,0.35)",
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
  reported: "rgba(255,255,255,0.7)",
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
  const { priceSeries, targetLow, targetBase, targetHigh, view, variant = "default", markers, events } = props;
  const [range, setRange] = useState<Range>("1y");
  const isPrimary = variant === "primary";
  const chartHeight = isPrimary ? 260 : 200;
  const useMarkers = Array.isArray(markers) && markers.length > 0;

  const filtered = useMemo(() => {
    const cutoff = cutoffForRange(range);
    const f = (priceSeries || []).filter((p) => p.date >= cutoff);
    return f.length >= 2 ? f : priceSeries || [];
  }, [priceSeries, range]);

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
    if (useMarkers && markers) {
      for (const m of markers) {
        if (typeof m.value === "number" && Number.isFinite(m.value)) {
          yMin = Math.min(yMin, m.value);
          yMax = Math.max(yMax, m.value);
        }
      }
    }
    // Pad 4%
    const pad = Math.max(0.01, (yMax - yMin) * 0.04);
    return [yMin - pad, yMax + pad];
  }, [filtered, targetLow, targetBase, targetHigh, useMarkers, markers]);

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
  }, [events, filtered]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <span
          style={{
            fontSize: "0.68rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: "var(--muted)",
          }}
        >
          {/* Phase J1 — V3 import: title reflects the active range and
              cites both target + scenario markers as the chart's role. */}
          {`Price · ${range.toUpperCase()} · with target & scenario markers`}
        </span>
        <div style={{ display: "flex", gap: 2 }}>
          {RANGES.map((r) => (
            <button
              key={r.key}
              type="button"
              onClick={() => setRange(r.key)}
              style={{
                fontSize: "0.62rem",
                fontWeight: range === r.key ? 700 : 500,
                color: range === r.key ? "var(--accent, #1A8FD4)" : "var(--muted)",
                background:
                  range === r.key ? "rgba(26,143,212,0.12)" : "transparent",
                border: "none",
                borderRadius: 6,
                padding: "3px 8px",
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      <div style={{ width: "100%", height: chartHeight }}>
        {filtered.length > 1 ? (
          <ResponsiveContainer>
            <ComposedChart
              data={filtered}
              // Phase J1 — V3 import: reserve a wider right gutter so the
              // collision-avoidance label column has room for `$NNN Label`
              // pairs without overlapping the price line.
              margin={{ top: 6, right: useMarkers ? 96 : 10, bottom: 2, left: 0 }}
            >
              <CartesianGrid
                strokeDasharray="3 3"
                stroke="rgba(255,255,255,0.09)"
                horizontal={true}
                vertical={false}
              />
              <XAxis
                dataKey="date"
                tick={{ fontSize: 10, fill: "#9ca3af" }}
                tickLine={false}
                axisLine={{ stroke: "rgba(255,255,255,0.18)" }}
                minTickGap={32}
                tickFormatter={(d: string) => {
                  const parts = d.split("-");
                  if (parts.length !== 3) return d;
                  const [y, m, day] = parts;
                  const months = [
                    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
                  ];
                  const mShort = months[Number(m) - 1] || m;
                  return range === "1m" || range === "3m"
                    ? `${mShort} ${Number(day)}`
                    : `${mShort} '${y.slice(2)}`;
                }}
              />
              <YAxis
                domain={yDomain}
                tick={{ fontSize: 10, fill: "#9ca3af" }}
                tickLine={false}
                axisLine={false}
                width={44}
                tickFormatter={(v: number) => `$${Math.round(v)}`}
              />
              <Tooltip
                contentStyle={{
                  background: "var(--card2, #1a1c20)",
                  border: "1px solid var(--border, rgba(255,255,255,0.08))",
                  borderRadius: 8,
                  fontSize: "0.75rem",
                }}
                labelStyle={{ color: "var(--muted)", fontSize: "0.7rem" }}
                formatter={(v: any) => [`$${Number(v).toFixed(2)}`, "Price"]}
                labelFormatter={(l) => l}
              />

              {/* Phase H1 — when discrete markers are provided, render
                  them as labeled reference lines and skip the legacy
                  band tinting. Otherwise the band rendering kicks in
                  (preserves backward compatibility with any caller
                  not yet on markers). */}
              {useMarkers && markers ? (
                <>
                  {markers.map((m) => (
                    <ReferenceLine
                      key={m.id}
                      y={m.value}
                      stroke={TONE_COLORS[m.tone]}
                      strokeDasharray={STYLE_DASH[m.style ?? "solid"]}
                      strokeWidth={m.thick ? 1.8 : 1}
                      strokeOpacity={m.tone === "muted" ? 0.55 : 0.95}
                      ifOverflow="extendDomain"
                    />
                  ))}
                  {/* Phase J1 — V3 import: bare ReferenceLines above, then
                      a single Customized SVG layer renders `$NNN Label` on
                      the right with collision avoidance. The legacy per-
                      marker `insideTopRight` Recharts label stacked when
                      two markers landed within ~10px — V3 expects clean
                      one-per-row spacing regardless of value clustering. */}
                  <Customized
                    component={(props: any) => (
                      <MarkerLabelColumn {...props} markers={markers} />
                    )}
                  />
                </>
              ) : hasAnyTarget && xMin && xMax ? (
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
                stroke="var(--accent, #1A8FD4)"
                strokeWidth={1.6}
                dot={false}
                isAnimationActive={false}
              />

              {/* Phase J2 — event dots (earnings + guidance) layered ON TOP
                  of the price line. Customized gives access to the chart's
                  scale context so each dot lands at the correct (date,
                  close) position even after Recharts adjusts the plot
                  area. Hidden when no events fall in range. */}
              {eventsInRange.length > 0 && (
                <Customized
                  component={(p: any) => (
                    <EventDotLayer
                      {...p}
                      events={eventsInRange}
                      filteredDates={filtered.map((r) => r.date)}
                    />
                  )}
                />
              )}
            </ComposedChart>
          </ResponsiveContainer>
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
      </div>

      {/* Phase J2 — event legend below the chart. Renders one numbered chip
          per visible dot: `w8 · Q3 FY26: beat`. Wraps on narrow viewports
          via auto-fit grid. Hidden entirely when no events. */}
      {eventsInRange.length > 0 && <EventLegend events={eventsInRange} />}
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

/**
 * Phase J1 — V3 import: collision-aware right-column label layer.
 *
 * Receives Recharts' internal scale context (yAxisMap + offset/width/height
 * via the chart props) and lays out one row per marker on the right side
 * of the plot:
 *   `$NNN  Label`
 * Sorted top-to-bottom by Y; if two markers land within MIN_GAP, the
 * lower one is pushed down. Anchored to the y-scale so the row sits at
 * the marker's actual Y when there's room, and only displaces under
 * collision.
 */
const MIN_LABEL_GAP_PX = 13;
function MarkerLabelColumn(props: any) {
  const { yAxisMap, offset, markers } = props || {};
  const ya = yAxisMap && (yAxisMap[0] || yAxisMap["0"] || Object.values(yAxisMap)[0]);
  if (!ya || typeof ya.scale !== "function" || !offset || !Array.isArray(markers) || markers.length === 0) {
    return null;
  }
  const yScale = ya.scale;
  const plotTop = offset.top ?? 0;
  const plotBottom = (offset.top ?? 0) + (offset.height ?? 0);
  const plotRight = (offset.left ?? 0) + (offset.width ?? 0);
  // Right column begins just past the plot's right edge.
  const colX = plotRight + 6;

  // Sort by value descending (top of plot first), compute Y, then walk
  // top-to-bottom pushing collisions downward.
  const sorted = [...markers]
    .filter((m: PriceMarker) => typeof m.value === "number" && Number.isFinite(m.value))
    .sort((a: PriceMarker, b: PriceMarker) => b.value - a.value);

  let lastY = -Infinity;
  const positioned = sorted.map((m: PriceMarker) => {
    let y = yScale(m.value);
    if (!Number.isFinite(y)) y = plotTop;
    if (y < plotTop) y = plotTop;
    if (y > plotBottom) y = plotBottom;
    if (y - lastY < MIN_LABEL_GAP_PX) y = lastY + MIN_LABEL_GAP_PX;
    lastY = y;
    return { m, y };
  });

  return (
    <g>
      {positioned.map(({ m, y }) => {
        const color = TONE_COLORS[m.tone];
        const priceText = `$${m.value.toFixed(m.value < 100 ? 2 : 0)}`;
        return (
          <g key={m.id}>
            <text
              x={colX}
              y={y + 3}
              fill={color}
              fontSize={10}
              fontWeight={m.thick ? 700 : 600}
              fontFamily="var(--mono, ui-monospace, monospace)"
              opacity={m.tone === "muted" ? 0.85 : 1}
            >
              {priceText}
            </text>
            <text
              x={colX + 38}
              y={y + 3}
              fill={color}
              fontSize={9}
              fontWeight={500}
              opacity={m.tone === "muted" ? 0.7 : 0.85}
            >
              {m.label}
            </text>
          </g>
        );
      })}
    </g>
  );
}

/**
 * Phase J2 — event dot layer. Plots each in-range event at (date, close)
 * via the chart's x/y scales. Larger event-classification ring outside a
 * smaller solid dot makes the marker readable against the price line
 * without obscuring it.
 */
function EventDotLayer(props: any) {
  const { xAxisMap, yAxisMap, events, filteredDates } = props || {};
  const xa = xAxisMap && (xAxisMap[0] || xAxisMap["0"] || Object.values(xAxisMap)[0]);
  const ya = yAxisMap && (yAxisMap[0] || yAxisMap["0"] || Object.values(yAxisMap)[0]);
  if (!xa || !ya || typeof xa.scale !== "function" || typeof ya.scale !== "function") return null;
  if (!Array.isArray(events) || events.length === 0) return null;

  // The category x-scale takes a date string (matches dataKey="date" rows);
  // when bandwidth() exists (band scale), center the dot in its band.
  const xScale = xa.scale;
  const bandwidth = typeof xScale.bandwidth === "function" ? xScale.bandwidth() : 0;

  return (
    <g>
      {events.map((e: any) => {
        const sx = xScale(e.snappedDate);
        const sy = ya.scale(e.snappedClose);
        if (!Number.isFinite(sx) || !Number.isFinite(sy)) return null;
        const cx = sx + bandwidth / 2;
        const cy = sy;
        const color = EVENT_COLOR[e.classification] || EVENT_COLOR.reported;
        return (
          <g key={e.id}>
            {/* Dark halo so the dot sits cleanly on the price line regardless
                of whether the line passes behind it. */}
            <circle cx={cx} cy={cy} r={6.5} fill="rgba(0,0,0,0.55)" />
            <circle cx={cx} cy={cy} r={5} fill={color} stroke="rgba(0,0,0,0.35)" strokeWidth={1} />
            {/* Native browser tooltip — cheap and doesn't fight Recharts'
                own Tooltip component. */}
            <title>
              {`${e.date} · ${legendLabelFor(e)}${e.detail ? "\n" + e.detail : ""}`}
            </title>
          </g>
        );
      })}
    </g>
  );
}
