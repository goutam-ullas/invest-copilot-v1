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
  Line,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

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
};

export function HeroPriceChart(props: HeroPriceChartProps) {
  const { priceSeries, targetLow, targetBase, targetHigh, view, variant = "default" } = props;
  const [range, setRange] = useState<Range>("1y");
  const isPrimary = variant === "primary";
  const chartHeight = isPrimary ? 260 : 200;

  const filtered = useMemo(() => {
    const cutoff = cutoffForRange(range);
    const f = (priceSeries || []).filter((p) => p.date >= cutoff);
    return f.length >= 2 ? f : priceSeries || [];
  }, [priceSeries, range]);

  // Compute the Y domain. Expand to include the target band + some headroom
  // so the bands aren't clipped on extreme scenarios.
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
    // Pad 4%
    const pad = Math.max(0.01, (yMax - yMin) * 0.04);
    return [yMin - pad, yMax + pad];
  }, [filtered, targetLow, targetBase, targetHigh]);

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
          Price · target band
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
              margin={{ top: 6, right: 10, bottom: 2, left: 0 }}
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

              {/* Target band zones. Stacked from bottom: red, amber, green. */}
              {hasAnyTarget && xMin && xMax && (
                <>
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
              )}

              <Line
                type="monotone"
                dataKey="close"
                stroke="var(--accent, #1A8FD4)"
                strokeWidth={1.6}
                dot={false}
                isAnimationActive={false}
              />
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
    </div>
  );
}
