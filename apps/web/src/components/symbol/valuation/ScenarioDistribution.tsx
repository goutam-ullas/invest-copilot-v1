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
import {
  Area,
  ComposedChart,
  ReferenceLine,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PriceDistribution } from "@/lib/symbolTypes";
import { SectionHeader } from "./ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";

export type ScenarioDistributionProps = {
  distribution: PriceDistribution;
  currentPrice?: number | null;
  bullPrice?: number | null;
  basePrice?: number | null;
  bearPrice?: number | null;
};

const TONE_GOOD = "#4ade80";
const TONE_BAD = "#f87171";
const ACCENT = "#1A8FD4";
const MUTED = "rgba(255,255,255,0.55)";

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

export function ScenarioDistribution({
  distribution,
  currentPrice,
  bullPrice,
  basePrice,
  bearPrice,
}: ScenarioDistributionProps) {
  const isMobile = useIsMobile();
  const xs = distribution.kde.x;
  const ys = distribution.kde.y;
  if (xs.length === 0 || ys.length === 0 || xs.length !== ys.length) {
    return null;
  }

  // Build chart data. Two density series so we can colour the area
  // green above current price, red below. Each density point is
  // attributed to the matching colour by stuffing the OTHER side with
  // null — Recharts skips nulls in the Area path.
  const cp = currentPrice ?? null;
  const data = xs.map((x, i) => {
    const y = ys[i] ?? 0;
    const above = cp != null && x >= cp;
    return {
      x,
      y_above: above ? y : null,
      y_below: !above ? y : null,
      y_full: y,
    };
  });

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

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Price probability"
        hint={`${distribution.samples_count.toLocaleString()}-sample Monte Carlo over scenario assumptions`}
      />

      <div
        style={{
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          padding: "14px 16px 8px",
        }}
      >
        <div style={{ width: "100%", height: isMobile ? 180 : 220 }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={data}
              // Top margin must accommodate the P10/P50/P90 labels rendered
              // via ReferenceLine label={position:"top"} — 8px was clipping
              // them. 28px leaves ~16px above the curve plus the label font.
              margin={{ top: 28, right: 18, left: 18, bottom: 8 }}
            >
              <XAxis
                dataKey="x"
                type="number"
                domain={[xMin, xMax]}
                ticks={ticks}
                tickFormatter={(v) => fmtPrice(v)}
                tick={{ fill: MUTED, fontSize: 11 }}
                axisLine={{ stroke: "rgba(255,255,255,0.12)" }}
                tickLine={{ stroke: "rgba(255,255,255,0.12)" }}
              />
              <YAxis hide domain={[0, "dataMax"]} />
              <Tooltip
                contentStyle={{
                  background: "rgba(20,22,26,0.96)",
                  border: "1px solid rgba(255,255,255,0.12)",
                  borderRadius: 8,
                  fontSize: 12,
                  padding: "6px 10px",
                }}
                formatter={(value: any, _name: any, payload: any) => {
                  // Single combined tooltip: show the price + density.
                  return [
                    `density ${(payload?.payload?.y_full ?? 0).toExponential(2)}`,
                    fmtPrice(payload?.payload?.x),
                  ];
                }}
                labelFormatter={() => ""}
              />

              <Area
                type="monotone"
                dataKey="y_below"
                stroke={TONE_BAD}
                strokeWidth={1.5}
                fill={TONE_BAD}
                fillOpacity={0.18}
                isAnimationActive={false}
                connectNulls={false}
              />
              <Area
                type="monotone"
                dataKey="y_above"
                stroke={TONE_GOOD}
                strokeWidth={1.5}
                fill={TONE_GOOD}
                fillOpacity={0.18}
                isAnimationActive={false}
                connectNulls={false}
              />

              {/* Quantile reference lines */}
              <ReferenceLine
                x={distribution.p10}
                stroke="rgba(255,255,255,0.25)"
                strokeDasharray="3 3"
                label={{
                  value: `P10 ${fmtPrice(distribution.p10)}`,
                  position: "top",
                  fill: MUTED,
                  fontSize: 10,
                }}
              />
              <ReferenceLine
                x={distribution.p50}
                stroke="rgba(255,255,255,0.45)"
                strokeDasharray="3 3"
                label={{
                  value: `P50 ${fmtPrice(distribution.p50)}`,
                  position: "top",
                  fill: "rgba(255,255,255,0.75)",
                  fontSize: 10,
                  fontWeight: 600,
                }}
              />
              <ReferenceLine
                x={distribution.p90}
                stroke="rgba(255,255,255,0.25)"
                strokeDasharray="3 3"
                label={{
                  value: `P90 ${fmtPrice(distribution.p90)}`,
                  position: "top",
                  fill: MUTED,
                  fontSize: 10,
                }}
              />

              {cp != null && (
                <ReferenceLine
                  x={cp}
                  stroke={ACCENT}
                  strokeWidth={1.4}
                  label={{
                    value: `Now ${fmtPrice(cp)}`,
                    position: "insideBottomLeft",
                    fill: ACCENT,
                    fontSize: 10,
                    fontWeight: 600,
                  }}
                />
              )}

              {/* Scenario anchor dots on the X-axis baseline */}
              {typeof bearPrice === "number" && bearPrice >= xMin && bearPrice <= xMax && (
                <ReferenceDot
                  x={bearPrice}
                  y={0}
                  r={4}
                  fill={TONE_BAD}
                  stroke="none"
                  isFront
                />
              )}
              {typeof basePrice === "number" && basePrice >= xMin && basePrice <= xMax && (
                <ReferenceDot
                  x={basePrice}
                  y={0}
                  r={4}
                  fill={ACCENT}
                  stroke="none"
                  isFront
                />
              )}
              {typeof bullPrice === "number" && bullPrice >= xMin && bullPrice <= xMax && (
                <ReferenceDot
                  x={bullPrice}
                  y={0}
                  r={4}
                  fill={TONE_GOOD}
                  stroke="none"
                  isFront
                />
              )}
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        {/* Anchor legend strip */}
        <div
          style={{
            display: "flex",
            justifyContent: "center",
            gap: 18,
            fontSize: "0.72rem",
            color: MUTED,
            marginTop: 4,
          }}
        >
          {typeof bearPrice === "number" && (
            <span>
              <span style={{ color: TONE_BAD }}>● </span>Bear {fmtPrice(bearPrice)}
            </span>
          )}
          {typeof basePrice === "number" && (
            <span>
              <span style={{ color: ACCENT }}>● </span>Base {fmtPrice(basePrice)}
            </span>
          )}
          {typeof bullPrice === "number" && (
            <span>
              <span style={{ color: TONE_GOOD }}>● </span>Bull {fmtPrice(bullPrice)}
            </span>
          )}
        </div>
      </div>

      {/* Probability strip — only renders when current price was known. */}
      {(distribution.prob_above_current != null ||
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
            label="P(price ≥ current)"
            value={distribution.prob_above_current}
            tone={
              distribution.prob_above_current != null && distribution.prob_above_current >= 0.5
                ? "good"
                : "neutral"
            }
          />
          <ProbTile
            label="P(return ≥ +10%)"
            value={distribution.prob_return_above_10pct}
            tone="good"
          />
          <ProbTile
            label="P(return ≤ −10%)"
            value={distribution.prob_return_below_minus10pct}
            tone="bad"
          />
        </div>
      )}

      <div
        style={{
          fontSize: "0.7rem",
          color: MUTED,
          marginTop: 2,
          lineHeight: 1.5,
        }}
      >
        Expected {fmtPrice(distribution.mean)} · P10–P90 range{" "}
        {fmtPrice(distribution.p10)} – {fmtPrice(distribution.p90)} ·{" "}
        n={distribution.samples_count.toLocaleString()} trials · weights based
        on analyst-assigned scenario probabilities (empirical back-test overlay
        deferred until forward-returns table accumulates ≥60d).
      </div>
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
    tone === "good" ? TONE_GOOD : tone === "bad" ? TONE_BAD : "var(--text)";
  return (
    <div
      style={{
        background: "rgba(255,255,255,0.04)",
        border: "1px solid rgba(255,255,255,0.08)",
        borderRadius: 8,
        padding: "10px 12px",
      }}
    >
      <div style={{ fontSize: "0.66rem", color: MUTED, fontWeight: 500, marginBottom: 4 }}>
        {label}
      </div>
      <div style={{ fontSize: "1.1rem", fontWeight: 700, color }}>
        {fmtPct(value)}
      </div>
    </div>
  );
}
