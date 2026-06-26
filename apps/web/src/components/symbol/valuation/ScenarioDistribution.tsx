"use client";

/**
 * ScenarioDistribution — Monte-Carlo probability density over price.
 *
 * Replaces the 3-bar ScenarioBars chart as the headline of the Valuation
 * tab when the backend has computed a `price_distribution` payload.
 * Frontend just plots the pre-computed KDE arrays; all stochastic work
 * happens server-side once per LA run (or lazily on read for legacy rows).
 *
 * Layout:
 *   ┌───────────────────────────────────────────┐
 *   │      ╱╲                                   │  ← KDE curve, red below
 *   │     ╱  ╲___                               │    current price, green
 *   │    ╱       ╲___                           │    above.
 *   │ ──────────────────────────────────────    │
 *   │  P10        Current  P50        P90       │  ← markers labelled.
 *   │  • Bear $135   • Base $198   • Bull $284  │  ← anchor dots below.
 *   └───────────────────────────────────────────┘
 *   P(price ≥ current $189):   62%
 *   P(return ≥ +10%):           41%
 *   P(return ≤ −10%):           18%
 *
 * Falls back to ScenarioBars when `distribution` is null.
 */

import React from "react";
import { getChartColors } from "@/components/charts/theme";
import {
  Area,
  ComposedChart,
  ReferenceArea,
  ReferenceLine,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PriceDistribution } from "@/lib/symbolTypes";
import { SectionHeader } from "./ScenarioBars";
import { Jargon } from "@/components/shared/Jargon";
import { useIsMobile } from "@/lib/useIsMobile";

export type ScenarioDistributionProps = {
  distribution: PriceDistribution;
  currentPrice?: number | null;
  bullPrice?: number | null;
  basePrice?: number | null;
  bearPrice?: number | null;
  /** Compact variant for the Idea Lab pin — strips the header, probability tiles,
   *  caption, anchor legend, bimodal banner, x-ticks and reference-line labels,
   *  and shrinks the chart to ~120px. Keeps the KDE curve + Now line + scenario
   *  dots. Default "full" → every existing surface is byte-identical.
   *
   *  "pin" = compact card sizing (no header / tiles / caption / bimodal banner)
   *  but WITH the legible labels restored: x-axis price ticks, reference-line
   *  labels (Low end / Most likely / High end / Now) and the Bear/Base/Bull
   *  anchor legend, plus a slightly taller plot (~165–190px) so they fit. Used
   *  ONLY by the Idea Lab pin now that the chart scrolls (only the strip pins). */
  variant?: "full" | "compact" | "pin";
  chartHeight?: number;
  hideHeader?: boolean;
  hideProbabilityTiles?: boolean;
  hideCaption?: boolean;
  hideAnchorLegend?: boolean;
  hideReferenceLineLabels?: boolean;
  hideBimodalBanner?: boolean;
  /** Override the XAxis `hide`. Defaults to `compact` (compact + the legacy
   *  default both hide the axis). The pin sets this false so the price ticks
   *  show. Opt-in → all existing callers unchanged. */
  hideXAxis?: boolean;
  /** Optional second density overlaid on Dawo's — the USER's client-side
   *  scenario-mixture approximation. `x` must match the main KDE grid length;
   *  rendered as ONE accent Area on top of Dawo's red/green, labelled in a
   *  2-item mini-legend ("Dawo" + the overlay label). Null → no-op, legend
   *  absent → all existing callers unaffected. */
  overlay?: { x: number[]; y: number[]; label?: string } | null;
  /** Render the overlay Area as a DASHED, lower-opacity provisional curve (the
   *  Idea Lab's client-side "Your view (est.)" estimate while dragging). When
   *  false (default — e.g. the REAL "Your simulation" Monte Carlo), the overlay
   *  is a SOLID stroke at the current ~0.10 fill. Default omitted → today's solid
   *  render, all existing callers unchanged. */
  overlayDashed?: boolean;
};

const _MUTED = "var(--muted, #64748b)";

function fmtPrice(n: number | null | undefined, decimals = 0): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return `$${n.toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

function fmtPct(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(0)}%`;
}

// 1 → "1st", 2 → "2nd", 11 → "11th", 72 → "72nd" — for the percentile tooltip.
function fmtOrdinal(n: number): string {
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return `${n}${s[(v - 20) % 10] || s[v] || s[0]}`;
}

/**
 * Choose ~`count` round-number tick positions strictly inside (lo, hi).
 * Picks a step from a 1/2/2.5/5 × 10^k ladder so labels read cleanly
 * ($50, $100, $250, etc.). Excludes the extremes themselves — the goal
 * is to drop the KDE grid-edge labels (which are kernel artefacts, not
 * meaningful quantiles); P10/P50/P90 carry the quantile information via
 * ReferenceLine labels.
 */
function pickNiceTicks(lo: number, hi: number, count = 4): number[] {
  const span = hi - lo;
  if (!Number.isFinite(span) || span <= 0) return [];
  const rawStep = span / (count + 1);
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const ladder = [1, 2, 2.5, 5, 10].map((m) => m * mag);
  const step = ladder.find((s) => span / s <= count + 1) ?? mag * 10;
  const out: number[] = [];
  const first = Math.ceil(lo / step) * step;
  // Strictly inside: skip values within 1% of the bounds so labels
  // never visually collide with the chart edge.
  const pad = span * 0.01;
  for (let v = first; v < hi - pad; v += step) {
    if (v > lo + pad) out.push(Math.round(v));
  }
  return out;
}

/**
 * Custom SVG label for percentile reference lines. Recharts injects
 * `viewBox` with the line's pixel x-position; we render a <text> element
 * with explicit textAnchor + vertical offset so labels don't pile on
 * each other when the percentiles cluster horizontally.
 *
 * 2026-05-15 — replaces the inline `label={{ value, position: "top" }}`
 * approach which couldn't control anchor or stagger.
 *
 * Exported so the ThreeWayCompare distribution overlay can reuse the same
 * percentile labelling + anchor-flip/stagger behaviour (2026-06-25).
 */
export function ProbLabel(props: any) {
  const { viewBox, text, bold = false, anchor = "middle", stagger = false } = props;
  if (!viewBox || typeof viewBox.x !== "number") return null;
  const x = viewBox.x;
  // viewBox.y is the chart plot-area top. Labels sit ABOVE it; subtract.
  // `stagger=true` pushes the label even higher into a "second row" so
  // two close-by percentiles don't overlap. Default row is y - 6 from
  // the plot top; staggered row is y - 18 (12px higher).
  const baseTop = (viewBox.y ?? 14) - 6;
  const y = stagger ? baseTop - 12 : baseTop;
  return (
    <text
      x={x}
      y={y}
      style={{ fill: bold ? "var(--text)" : "var(--muted)" }}
      fontSize={bold ? 11 : 10}
      fontWeight={bold ? 700 : 400}
      textAnchor={anchor}
    >
      {text}
    </text>
  );
}

/**
 * Custom label for the "Now" reference line. Positioned at the BOTTOM
 * of the chart with anchor that flips based on which side of the chart
 * the current price sits on (so the label never collides with the
 * percentile labels above and doesn't overflow the chart edge).
 *
 * Exported for reuse by the ThreeWayCompare distribution overlay
 * (2026-06-25).
 */
export function NowLabel(props: any) {
  const { viewBox, text, side } = props;
  if (!viewBox || typeof viewBox.x !== "number") return null;
  const x = viewBox.x;
  const y = (viewBox.y ?? 0) + (viewBox.height ?? 0) - 6;
  // side: "left" → anchor start (text extends right from line)
  //       "right" → anchor end (text extends left from line)
  const textAnchor = side === "right" ? "end" : "start";
  // Offset away from the line by a few px so the text doesn't touch
  // the line itself.
  const dx = side === "right" ? -6 : 6;
  return (
    <text
      x={x + dx}
      y={y}
      fill="var(--text)"
      fontSize={10}
      fontWeight={600}
      textAnchor={textAnchor}
    >
      {text}
    </text>
  );
}

/**
 * Build a Recharts `<XAxis tick={...}>` render fn that colours each price
 * tick by its position relative to the current price `cp` — red below,
 * green above, warn at the line. Mirrors ScenarioDistribution's own inline
 * tick so the ThreeWayCompare overlay reads identically. When `cp` is null
 * the ticks fall back to a neutral muted fill.
 *
 * Exported (2026-06-25) so the directional-tick colour-coding is shared,
 * not duplicated. ScenarioDistribution keeps its byte-identical inline tick;
 * this is for the second consumer.
 */
export function makeDirectionalPriceTick(cp: number | null | undefined) {
  return (props: any) => {
    const { x: tx, y: ty, payload } = props;
    const v = payload?.value;
    const fill =
      cp != null && typeof v === "number"
        ? v < cp - 0.01
          ? "var(--tone-bad)"
          : v > cp + 0.01
            ? "var(--tone-good)"
            : "var(--tone-warn)"
        : _MUTED;
    return (
      <text x={tx} y={ty + 12} textAnchor="middle" fill={fill} fontSize={11}>
        {fmtPrice(v)}
      </text>
    );
  };
}

/**
 * The "● Bear $X · ● Base $X · ● Bull $X" anchor-legend strip. Extracted
 * verbatim from ScenarioDistribution's own legend JSX so the scenario-price
 * key reads identically wherever it appears. Renders only the prices that are
 * finite numbers. `align` controls justification (the source centres it).
 *
 * Exported (2026-06-25) for the ThreeWayCompare distribution overlay.
 */
export function AnchorLegend({
  bearPrice,
  basePrice,
  bullPrice,
  align = "center",
}: {
  bearPrice?: number | null;
  basePrice?: number | null;
  bullPrice?: number | null;
  align?: "center" | "flex-start";
}) {
  const has =
    typeof bearPrice === "number" ||
    typeof basePrice === "number" ||
    typeof bullPrice === "number";
  if (!has) return null;
  return (
    <div
      style={{
        display: "flex",
        justifyContent: align === "center" ? "center" : "flex-start",
        gap: 18,
        fontSize: "0.72rem",
        color: _MUTED,
        marginTop: 4,
      }}
    >
      {typeof bearPrice === "number" && (
        <span style={{ color: "var(--tone-bad)" }}>
          ● Bear <span className="rd-num">{fmtPrice(bearPrice)}</span>
        </span>
      )}
      {typeof basePrice === "number" && (
        <span style={{ color: "var(--text)" }}>
          ● Base <span className="rd-num">{fmtPrice(basePrice)}</span>
        </span>
      )}
      {typeof bullPrice === "number" && (
        <span style={{ color: "var(--tone-good)" }}>
          ● Bull <span className="rd-num">{fmtPrice(bullPrice)}</span>
        </span>
      )}
    </div>
  );
}

/**
 * Detect a bimodal-looking density by counting local maxima in `ys` that
 * rise to at least `minPeakRatio` of the global max. We use a windowed
 * peak test (a point is a peak if it's >= its 5 neighbours on each
 * side) to avoid counting jitter as separate peaks.
 *
 * Returns true when there are ≥2 such peaks separated by a clear valley
 * (a point between them dropping to ≤ 40% of the smaller peak height).
 * The lay-user explainer renders only when this returns true.
 */
function detectBimodal(ys: number[], minPeakRatio = 0.30): boolean {
  if (!Array.isArray(ys) || ys.length < 20) return false;
  const max = Math.max(...ys);
  if (max <= 0) return false;
  const threshold = max * minPeakRatio;
  const window = Math.max(3, Math.floor(ys.length / 40));
  const peaks: number[] = [];
  for (let i = window; i < ys.length - window; i++) {
    const v = ys[i];
    if (v < threshold) continue;
    let isPeak = true;
    for (let k = 1; k <= window; k++) {
      if (ys[i - k] > v || ys[i + k] > v) {
        isPeak = false;
        break;
      }
    }
    if (isPeak) peaks.push(i);
  }
  if (peaks.length < 2) return false;
  // Require a clear valley between any two peaks.
  for (let p = 1; p < peaks.length; p++) {
    const a = peaks[p - 1];
    const b = peaks[p];
    let valley = Infinity;
    for (let i = a + 1; i < b; i++) {
      if (ys[i] < valley) valley = ys[i];
    }
    const smaller = Math.min(ys[a], ys[b]);
    if (valley <= smaller * 0.4) return true;
  }
  return false;
}

export function ScenarioDistribution({
  distribution,
  currentPrice,
  bullPrice,
  basePrice,
  bearPrice,
  variant = "full",
  chartHeight,
  hideHeader,
  hideProbabilityTiles,
  hideCaption,
  hideAnchorLegend,
  hideReferenceLineLabels,
  hideBimodalBanner,
  hideXAxis,
  overlay,
  overlayDashed = false,
}: ScenarioDistributionProps) {
  const isMobile = useIsMobile();
  const cc = getChartColors();
  // Compact = the Idea Lab pin's small chart sizing. It turns on every hide-flag
  // and shrinks the plot; individual flags can still be overridden by the caller.
  // "pin" shares compact's card sizing but DEFAULTS the label flags back ON
  // (x-axis ticks + reference-line labels + anchor legend), since the pin chart
  // now scrolls and has room — only the bulky bits (tiles / caption / bimodal)
  // stay hidden. Both compact and pin still let the caller override any flag.
  const compact = variant === "compact" || variant === "pin";
  const pin = variant === "pin";
  // For the pin, label-bearing flags default to NOT hidden (compact would hide
  // them); the bulky-content flags still default hidden like compact.
  const labelDefaultHidden = pin ? false : compact;
  const noHeader = hideHeader ?? compact;
  const noTiles = hideProbabilityTiles ?? compact;
  const noCaption = hideCaption ?? compact;
  const noLegend = hideAnchorLegend ?? labelDefaultHidden;
  const noRefLabels = hideReferenceLineLabels ?? labelDefaultHidden;
  // Mobile review (C2): the in-chart SVG percentile labels (Low end / Most
  // likely / High end) collide on one row at 375px even with the anchor/stagger
  // logic. On mobile in the full variant, suppress the SVG labels and render an
  // HTML flex row below the chart instead (space-between, can't overlap). The
  // pin/compact variants and desktop are untouched.
  const mobileLabelRow = isMobile && !compact && !noRefLabels;
  const noSvgRefLabels = noRefLabels || mobileLabelRow;
  const noBimodal = hideBimodalBanner ?? compact;
  // XAxis is hidden for compact by default; the pin shows it (so price ticks
  // read). Explicit `hideXAxis` always wins.
  const noXAxis = hideXAxis ?? (pin ? false : compact);
  const plotHeight =
    chartHeight ?? (pin ? (isMobile ? 165 : 185) : compact ? (isMobile ? 110 : 120) : isMobile ? 180 : 220);
  const xs = distribution.kde.x;
  const ys = distribution.kde.y;
  if (xs.length === 0 || ys.length === 0 || xs.length !== ys.length) {
    return null;
  }

  // Build chart data. Two density series so we can colour the area
  // green above current price, red below. Each density point is
  // attributed to the matching colour by stuffing the OTHER side with
  // null — Recharts skips nulls in the Area path.
  //
  // 2026-05-15 — boundary-vertex fix. The seam grid point (the first
  // x ≥ cp) is emitted on BOTH series so the two Area shapes share
  // a vertex at the same coordinate. Without this, the red and green
  // areas met one pixel apart at the boundary and rendered a visible
  // gap at the "Now" line — a cosmetic bug users perceived as broken.
  const cp = currentPrice ?? null;

  // Cumulative percentile (CDF) at each grid point — the share of simulated
  // outcomes at or below this price. Far clearer to a lay reader than raw KDE
  // density, so it's what the hover tooltip shows. Trapezoidal integral over
  // the full KDE grid (incl. clipped tails), normalized to 0–100.
  const _cdfTotal = (() => {
    let t = 0;
    for (let i = 1; i < xs.length; i++) t += 0.5 * (ys[i] + ys[i - 1]) * (xs[i] - xs[i - 1]);
    return t > 0 ? t : 1;
  })();
  const pctById: number[] = [];
  {
    let cum = 0;
    for (let i = 0; i < xs.length; i++) {
      if (i > 0) cum += 0.5 * (ys[i] + ys[i - 1]) * (xs[i] - xs[i - 1]);
      pctById[i] = Math.min(100, Math.max(0, (cum / _cdfTotal) * 100));
    }
  }

  // The user's overlay density (Idea Lab pin) — merged per grid point as
  // `y_overlay` so a single accent Area can render on top of Dawo's red/green.
  // Only when the overlay grid matches the main KDE grid length (the Lab builds
  // it on Dawo's own `kde.x`); otherwise it's a no-op.
  const overlayY: number[] | null =
    overlay && Array.isArray(overlay.x) && Array.isArray(overlay.y) && overlay.x.length === xs.length
      ? overlay.y
      : null;

  const data = xs.map((x, i) => {
    const y = ys[i] ?? 0;
    const pct = pctById[i];
    const y_overlay = overlayY ? overlayY[i] ?? null : null;
    if (cp == null) return { x, y_above: y, y_below: null, y_full: y, y_overlay, pct };
    const above = x > cp;
    const isBoundary = i > 0 && xs[i - 1] < cp && x >= cp;
    return {
      x,
      y_above: above || isBoundary ? y : null,
      y_below: !above || isBoundary ? y : null,
      y_full: y,
      y_overlay,
      pct,
    };
  });

  // Detect bimodal distributions so we can show the lay-user explainer.
  // Bimodal = two distinct probability humps with a clear valley
  // between them (typically base + bull clustering); to a lay reader
  // the gap can look like missing data, so we annotate it explicitly.
  const isBimodal = detectBimodal(ys);

  // Bracket the chart at P5-tighter-than-P10 / P95-wider-than-P90 to
  // show the tails without including unrepresentative noise.
  const rawXMin = xs[0];
  const rawXMax = xs[xs.length - 1];
  // KDE Gaussian kernels can spill past the data minimum, producing
  // negative-price grid points for wide-bandwidth distributions (e.g.
  // NVDA's left tail reaches −$37). Negative prices are meaningless, so
  // clamp the visible domain to ≥0. Out-of-domain density points are
  // dropped by Recharts automatically.
  const xMin = Math.max(0, rawXMin);
  const xMax = rawXMax;

  // Build interior round-number ticks so the axis doesn't label the raw
  // KDE grid edges (those are kernel-bandwidth artefacts, not informative
  // quantiles — P10/P50/P90 are surfaced as ReferenceLine labels instead).
  const ticks = pickNiceTicks(xMin, xMax, 4);

  // 2026-05-15 — label collision avoidance. When percentile markers
  // cluster horizontally (P10/P50 close, or P50/P90 close, or "Now"
  // close to P50), the labels overlapped because all three rendered
  // centered at the same y position. Compute proximity flags so we
  // can (a) anchor side-labels away from the centerline and
  // (b) stagger vertically when even that's not enough.
  const span = xMax - xMin || 1;
  const p10p50Gap = (distribution.p50 - distribution.p10) / span;
  const p50p90Gap = (distribution.p90 - distribution.p50) / span;
  const PROX = 0.12;       // labels within 12% of domain width = "close"
  const STAGGER = 0.06;    // within 6% = still too close after anchor flip → stagger
  const p10Lower = p10p50Gap < STAGGER;
  const p90Lower = p50p90Gap < STAGGER;
  // "Now" label position — anchor based on which side of the median
  // it sits on so it never overlaps the P50 label above. If Now is to
  // the LEFT of P50 we put the label on the left side of the line
  // (extending further left); if to the right of P50, put it on the
  // right side. Edge cases (Now very close to xMin/xMax) handled by
  // textAnchor.
  const nowSide: "left" | "right" =
    cp != null && cp >= distribution.p50 ? "right" : "left";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: compact ? 4 : 10 }}>
      {!noHeader && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <SectionHeader
            title="Price probability"
            hint={`${distribution.samples_count.toLocaleString()}-sample Monte Carlo over scenario assumptions`}
          />
          <Jargon term="price_probability_chart" iconOnly />
        </div>
      )}

      {/* Bimodal explainer — only when the density has two distinct
          humps with a clear valley between them. Lay readers might
          otherwise see the dip and assume the chart is broken. */}
      {!noBimodal && isBimodal && (
        <div
          style={{
            fontSize: "0.74rem",
            color: _MUTED,
            lineHeight: 1.5,
            padding: "8px 12px",
            background: "var(--bg-inset)",
            border: "1px solid var(--border)",
            borderLeft: "2px solid var(--accent, #1A8FD4)",
            borderRadius: 6,
          }}
        >
          <strong style={{ color: "var(--text)" }}>Two peaks?</strong>{" "}
          Outcomes here cluster around two distinct cases (typically base
          and bull). The dip between them is real low-probability space —
          not missing data. The chart is showing that the most likely
          outcomes split into two regions rather than forming a single
          bell curve.
        </div>
      )}

      <div
        style={{
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          padding: compact ? "8px 10px 4px" : "14px 16px 8px",
        }}
      >
        <div style={{ width: "100%", height: plotHeight }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={data}
              // Top margin must accommodate the percentile labels (full only).
              // 2026-05-15 — bumped from 28 → 42 to leave room for the
              // staggered second row when P10 or P90 sits close to P50
              // (ProbLabel pushes the staggered label 12px higher). Compact
              // drops the labels, so the top margin shrinks to reclaim height.
              // Bottom margin: when the x-axis ticks render (full + pin), reserve
              // room so they don't clip; the label-less compact keeps it tight.
              margin={{ top: noRefLabels ? 10 : 42, right: 18, left: 18, bottom: noXAxis ? 2 : 8 }}
            >
              <XAxis
                dataKey="x"
                type="number"
                domain={[xMin, xMax]}
                ticks={ticks}
                hide={noXAxis}
                tick={(props: any) => {
                  const { x: tx, y: ty, payload } = props;
                  const v = payload?.value;
                  const fill = cp != null && typeof v === "number"
                    ? v < cp - 0.01 ? "var(--tone-bad)" : v > cp + 0.01 ? "var(--tone-good)" : "var(--tone-warn)"
                    : _MUTED;
                  return (
                    <text x={tx} y={ty + 12} textAnchor="middle" fill={fill} fontSize={11}>
                      {fmtPrice(v)}
                    </text>
                  );
                }}
                axisLine={{ stroke: cc.grid }}
                tickLine={{ stroke: cc.grid }}
              />
              <YAxis hide domain={[0, "dataMax"]} />
              <Tooltip
                contentStyle={{
                  background: "var(--card2, var(--card))",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  fontSize: 12,
                  padding: "6px 10px",
                  boxShadow: "var(--elev-2)",
                  color: "var(--text)",
                }}
                itemStyle={{ color: "var(--text)" }}
                formatter={(value: any, _name: any, payload: any) => {
                  // Single combined tooltip: price + percentile (share of
                  // simulated outcomes at or below this price) — far more
                  // legible to a lay reader than raw KDE density.
                  const p = payload?.payload?.pct;
                  return [
                    p != null ? `${fmtOrdinal(Math.round(p))} percentile` : "",
                    fmtPrice(payload?.payload?.x),
                  ];
                }}
                labelFormatter={() => ""}
              />

              {/* Baseline shade across the full domain. Reads as a
                  faint "this is the full range of outcomes" strip so
                  the eye sees one continuous chart even where the
                  density is near-zero between bimodal peaks. */}
              <ReferenceArea
                x1={xMin}
                x2={xMax}
                y1={0}
                y2={0}
                strokeOpacity={0}
                fill={cc.cardBg}
                fillOpacity={1}
              />

              <Area
                type="monotone"
                dataKey="y_below"
                stroke="var(--tone-bad)"
                strokeWidth={1.5}
                fill="var(--tone-bad)"
                fillOpacity={0.28}
                isAnimationActive={false}
                connectNulls={false}
              />
              <Area
                type="monotone"
                dataKey="y_above"
                stroke="var(--tone-good)"
                strokeWidth={1.5}
                fill="var(--tone-good)"
                fillOpacity={0.28}
                isAnimationActive={false}
                connectNulls={false}
              />

              {/* The user's overlay density (Idea Lab pin) — ONE accent Area on
                  top of Dawo's red/green. Single colour (it's "you", not split
                  by current price). No-op when no overlay grid matched. Dashed +
                  lower fill when it's the provisional client-side ESTIMATE; solid
                  at full fill for the REAL "Your simulation" Monte Carlo. */}
              {overlayY && (
                <Area
                  type="monotone"
                  dataKey="y_overlay"
                  stroke="var(--accent)"
                  strokeWidth={1.5}
                  strokeDasharray={overlayDashed ? "4 3" : undefined}
                  fill="var(--accent)"
                  fillOpacity={overlayDashed ? 0.06 : 0.1}
                  isAnimationActive={false}
                  connectNulls
                />
              )}

              {/* Quantile reference lines — labels rendered via the
                  ProbLabel custom component so we can flip textAnchor
                  (P10 anchors right → label extends LEFT, away from
                  P50; P90 mirrored) and optionally stagger vertically
                  when percentiles cluster horizontally. This eliminates
                  the label-overlap that happens when P10 / P50 / Now
                  fall within a tight band. */}
              <ReferenceLine
                x={distribution.p10}
                stroke={cc.referenceLine}
                strokeDasharray="3 3"
                label={
                  noSvgRefLabels ? undefined : (
                    <ProbLabel
                      text={`Low end · ${fmtPrice(distribution.p10)}`}
                      anchor={p10p50Gap < PROX ? "end" : "middle"}
                      stagger={p10Lower}
                    />
                  )
                }
              />
              <ReferenceLine
                x={distribution.p50}
                stroke={cc.gridStrong}
                strokeDasharray="3 3"
                label={
                  noSvgRefLabels ? undefined : (
                    <ProbLabel
                      text={`Most likely · ${fmtPrice(distribution.p50)}`}
                      bold
                      anchor="middle"
                    />
                  )
                }
              />
              <ReferenceLine
                x={distribution.p90}
                stroke={cc.referenceLine}
                strokeDasharray="3 3"
                label={
                  noSvgRefLabels ? undefined : (
                    <ProbLabel
                      text={`High end · ${fmtPrice(distribution.p90)}`}
                      anchor={p50p90Gap < PROX ? "start" : "middle"}
                      stagger={p90Lower}
                    />
                  )
                }
              />

              {cp != null && (
                <ReferenceLine
                  x={cp}
                  stroke="var(--text)"
                  strokeWidth={1.4}
                  strokeDasharray="4 3"
                  label={noRefLabels ? undefined : <NowLabel text={`Now ${fmtPrice(cp)}`} side={nowSide} />}
                />
              )}

              {/* Scenario anchor dots on the X-axis baseline */}
              {typeof bearPrice === "number" && bearPrice >= xMin && bearPrice <= xMax && (
                <ReferenceDot
                  x={bearPrice}
                  y={0}
                  r={4}
                  fill="var(--tone-bad)"
                  stroke="none"
                  isFront
                />
              )}
              {typeof basePrice === "number" && basePrice >= xMin && basePrice <= xMax && (
                <ReferenceDot
                  x={basePrice}
                  y={0}
                  r={4}
                  fill="var(--text)"
                  stroke="none"
                  isFront
                />
              )}
              {typeof bullPrice === "number" && bullPrice >= xMin && bullPrice <= xMax && (
                <ReferenceDot
                  x={bullPrice}
                  y={0}
                  r={4}
                  fill="var(--tone-good)"
                  stroke="none"
                  isFront
                />
              )}
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        {/* Mobile percentile row (C2) — replaces the colliding in-chart SVG
            labels at 375px. space-between guarantees Low/Most likely/High can't
            overlap; nowrap values keep each on one line. */}
        {mobileLabelRow && (
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "baseline",
              gap: 8,
              marginTop: 4,
              fontSize: "0.66rem",
              color: _MUTED,
            }}
          >
            <span style={{ textAlign: "left", whiteSpace: "nowrap" }}>
              Low end{" "}
              <span className="rd-num" style={{ color: "var(--text-2, var(--muted))" }}>
                {fmtPrice(distribution.p10)}
              </span>
            </span>
            <span style={{ textAlign: "center", whiteSpace: "nowrap" }}>
              Most likely{" "}
              <span className="rd-num" style={{ color: "var(--text)", fontWeight: 700 }}>
                {fmtPrice(distribution.p50)}
              </span>
            </span>
            <span style={{ textAlign: "right", whiteSpace: "nowrap" }}>
              High end{" "}
              <span className="rd-num" style={{ color: "var(--text-2, var(--muted))" }}>
                {fmtPrice(distribution.p90)}
              </span>
            </span>
          </div>
        )}

        {/* Anchor legend strip */}
        {!noLegend && (
          <div
            style={{
              display: "flex",
              justifyContent: "center",
              gap: 18,
              fontSize: "0.72rem",
              color: _MUTED,
              marginTop: 4,
            }}
          >
            {typeof bearPrice === "number" && (
              <span style={{ color: "var(--tone-bad)" }}>
                ● Bear <span className="rd-num">{fmtPrice(bearPrice)}</span>
              </span>
            )}
            {typeof basePrice === "number" && (
              <span style={{ color: "var(--text)" }}>
                ● Base <span className="rd-num">{fmtPrice(basePrice)}</span>
              </span>
            )}
            {typeof bullPrice === "number" && (
              <span style={{ color: "var(--tone-good)" }}>
                ● Bull <span className="rd-num">{fmtPrice(bullPrice)}</span>
              </span>
            )}
          </div>
        )}

        {/* Distribution mini-legend — only when the user's overlay is present.
            A tiny "Dawo" vs "Your view (est.)" key so the two densities read.
            Absent without an overlay → existing callers unaffected. */}
        {overlayY && (
          <div
            style={{
              display: "flex",
              justifyContent: "center",
              gap: 16,
              fontSize: "0.68rem",
              color: _MUTED,
              marginTop: 4,
            }}
          >
            <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <span style={{ width: 9, height: 9, borderRadius: 2, background: "var(--tone-good)", display: "inline-block" }} />
              Dawo
            </span>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <span style={{ width: 9, height: 9, borderRadius: 2, background: "var(--accent)", display: "inline-block" }} />
              {overlay?.label ?? "Your view (est.)"}
            </span>
          </div>
        )}
      </div>

      {/* Probability strip — only renders when current price was known. */}
      {!noTiles && (distribution.prob_above_current != null ||
        distribution.prob_return_above_10pct != null ||
        distribution.prob_return_below_minus10pct != null) && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
            gap: 10,
            marginTop: 4,
          }}
        >
          <ProbTile
            label="Probability price will be higher than current"
            value={distribution.prob_above_current}
            tone={
              distribution.prob_above_current != null && distribution.prob_above_current >= 0.5
                ? "good"
                : "neutral"
            }
          />
          <ProbTile
            label="Probability return will exceed +10%"
            value={distribution.prob_return_above_10pct}
            tone="good"
          />
          <ProbTile
            label="Probability return will fall below −10%"
            value={distribution.prob_return_below_minus10pct}
            tone="bad"
          />
        </div>
      )}

      {!noCaption && (
        <div
          style={{
            fontSize: "0.7rem",
            color: _MUTED,
            marginTop: 2,
            lineHeight: 1.5,
          }}
        >
          Most-likely outcome <strong className="rd-num" style={{ color: "var(--text)" }}>
            {fmtPrice(distribution.mean)}
          </strong> · 80% of simulated outcomes fall between{" "}
          <strong className="rd-num" style={{ color: "var(--text)" }}>{fmtPrice(distribution.p10)}</strong>{" "}
          and{" "}
          <strong className="rd-num" style={{ color: "var(--text)" }}>{fmtPrice(distribution.p90)}</strong>{" "}
          — the "reasonable range." <span className="rd-num">{distribution.samples_count.toLocaleString()}</span>{" "}
          simulated paths, weighted by our scenario probabilities.
        </div>
      )}
    </div>
  );
}

function ProbTile({
  label,
  value,
  tone,
}: {
  label: string;
  value: number | null;
  tone: "good" | "bad" | "neutral";
}) {
  const color =
    tone === "good" ? "var(--tone-good)" : tone === "bad" ? "var(--tone-bad)" : "var(--text)";
  return (
    <div
      style={{
        background: "var(--bg-inset)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: "10px 12px",
      }}
    >
      <div style={{ fontSize: "0.66rem", color: "var(--muted)", fontWeight: 500, marginBottom: 4 }}>
        {label}
      </div>
      <div className="rd-num" style={{ fontSize: "1.1rem", fontWeight: 700, color }}>
        {fmtPct(value)}
      </div>
    </div>
  );
}
