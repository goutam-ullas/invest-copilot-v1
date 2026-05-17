"use client";

/**
 * SotpWaterfall — sum-of-parts DCF waterfall.
 *
 * Bars per segment (positive contributions) + net cash / (− debt) → total
 * equity value. Rendered as horizontal stacked bars with per-segment
 * fraction-of-total labels and a final "= Equity" summary tile.
 */

import React from "react";
import type { SegmentModelOutput } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "./ScenarioBars";

export type SotpWaterfallProps = {
  segmentModel?: SegmentModelOutput | null;
};

// A modest color palette for segments — cycles through blues/teals/purples/etc.
const PALETTE = [
  "#1A8FD4",
  "#4ade80",
  "#a78bfa",
  "#fbbf24",
  "#22d3ee",
  "#fb7185",
  "#84cc16",
  "#f472b6",
];

export function SotpWaterfall({ segmentModel }: SotpWaterfallProps) {
  const segments = segmentModel?.segments ?? [];
  if (segments.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Segment sum-of-parts" />
        <EmptyState label="No segment breakdown available for this symbol." />
      </div>
    );
  }

  const totalEv = segmentModel?.total_enterprise_value || 0;
  const netDebt = segmentModel?.net_debt || 0;
  const equity = segmentModel?.equity_value || totalEv - netDebt;
  const impliedPrice = segmentModel?.implied_price;

  // 2026-05-17 — pick a single bar mode for the whole chart so the
  // widths are consistent (and we can name what they represent). The
  // previous per-segment cascade mixed dcf%, revenue%, and 1/n fallbacks
  // into the same bar, which produced ambiguous "equal-looking" widths
  // when most segments fell into the 1/n branch.
  const allHaveDcf = segments.every(
    (s) => typeof s.dcf_value === "number" && Number.isFinite(s.dcf_value as number),
  );
  const totalRevenue = segments.reduce(
    (acc, s) => acc + (typeof s.current_revenue === "number" ? s.current_revenue : 0),
    0,
  );
  const allHaveRevenue = segments.every(
    (s) => typeof s.current_revenue === "number" && Number.isFinite(s.current_revenue as number),
  );
  const anyHaveRevFrac = segments.some(
    (s) => typeof s.fraction_of_revenue === "number" && Number.isFinite(s.fraction_of_revenue as number),
  );

  type BarMode = "ev" | "revenue" | "placeholder";
  const barMode: BarMode = allHaveDcf && totalEv > 0
    ? "ev"
    : (allHaveRevenue && totalRevenue > 0) || anyHaveRevFrac
    ? "revenue"
    : "placeholder";

  const widths = segments.map((seg) => {
    if (barMode === "ev") return (seg.dcf_value as number) / totalEv;
    if (barMode === "revenue") {
      if (typeof seg.fraction_of_revenue === "number") return seg.fraction_of_revenue;
      if (typeof seg.current_revenue === "number" && totalRevenue > 0) {
        return seg.current_revenue / totalRevenue;
      }
      return 1 / segments.length;
    }
    return 1 / segments.length;
  });

  const captionByMode: Record<BarMode, string> = {
    ev: "Share of total enterprise value",
    revenue: "Share of revenue",
    placeholder: "Equal weighting (segment value not modeled)",
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Segment sum-of-parts" hint="Contributions to total enterprise value" />
      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 12,
        }}
      >
        {/* Caption — names what the bar widths mean. */}
        <div
          style={{
            fontSize: "0.66rem",
            color: barMode === "placeholder" ? "var(--tone-warn, #fbbf24)" : "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.06em",
            fontWeight: 600,
          }}
        >
          {captionByMode[barMode]}
        </div>

        {/* Stacked horizontal bar of segment widths */}
        <div
          style={{
            display: "flex",
            gap: 2,
            height: 28,
            borderRadius: 6,
            overflow: "hidden",
            background: "var(--border, rgba(255,255,255,0.06))",
          }}
        >
          {segments.map((seg, i) => {
            const frac = widths[i];
            const pct = frac * 100;
            return (
              <div
                key={seg.name + i}
                title={`${seg.name}: ${pct.toFixed(1)}%`}
                style={{
                  flexBasis: `${pct}%`,
                  background: PALETTE[i % PALETTE.length],
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  minWidth: 0,
                  overflow: "hidden",
                  color: "rgba(0,0,0,0.78)",
                  fontWeight: 700,
                  fontSize: "0.66rem",
                  fontVariantNumeric: "tabular-nums",
                  whiteSpace: "nowrap",
                }}
              >
                {/* Inline % label inside the bar when wide enough to fit.
                    Below ~8% the chip would overflow; hover tooltip
                    (title attribute) carries the value at any width. */}
                {pct >= 8 ? `${pct.toFixed(0)}%` : ""}
              </div>
            );
          })}
        </div>

        {/* Per-segment rows */}
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {segments.map((seg, i) => {
            const frac = barMode === "placeholder" ? null : widths[i];
            return (
              <div
                key={seg.name + i}
                style={{
                  display: "grid",
                  gridTemplateColumns: "14px 1fr auto auto",
                  gap: 10,
                  alignItems: "center",
                  fontSize: "0.76rem",
                }}
              >
                <div
                  style={{
                    width: 10,
                    height: 10,
                    borderRadius: 2,
                    background: PALETTE[i % PALETTE.length],
                  }}
                />
                <span style={{ color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis" }}>
                  {seg.name}
                </span>
                <span style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums", fontSize: "0.72rem" }}>
                  {typeof seg.current_revenue === "number"
                    ? `$${(seg.current_revenue / 1e9).toFixed(1)}B rev`
                    : ""}
                </span>
                <span
                  style={{
                    color: "var(--text)",
                    fontWeight: 600,
                    fontVariantNumeric: "tabular-nums",
                    minWidth: 56,
                    textAlign: "right",
                  }}
                >
                  {typeof frac === "number" ? `${(frac * 100).toFixed(0)}%` : "—"}
                </span>
              </div>
            );
          })}
        </div>

        {/* Summary strip */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
            gap: 10,
            paddingTop: 10,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.08))",
          }}
        >
          <SummaryTile label="Total EV" value={formatBillion(totalEv)} />
          <SummaryTile label="Net debt" value={formatBillion(netDebt)} tone={netDebt > 0 ? "bad" : "good"} />
          <SummaryTile label="Equity value" value={formatBillion(equity)} />
          {typeof impliedPrice === "number" && (
            <SummaryTile
              label="Implied price"
              value={`$${impliedPrice.toFixed(2)}`}
              tone="good"
            />
          )}
        </div>
      </div>
    </div>
  );
}

function SummaryTile({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "good" | "bad";
}) {
  const color =
    tone === "good"
      ? "var(--tone-good, #4ade80)"
      : tone === "bad"
      ? "var(--tone-bad, #f87171)"
      : "var(--text)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <span style={{ fontSize: "0.58rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
        {label}
      </span>
      <span style={{ fontSize: "0.92rem", fontWeight: 700, color, fontVariantNumeric: "tabular-nums" }}>
        {value}
      </span>
    </div>
  );
}

function formatBillion(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e9) return `${v >= 0 ? "$" : "-$"}${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${v >= 0 ? "$" : "-$"}${(abs / 1e6).toFixed(0)}M`;
  return `${v >= 0 ? "$" : "-$"}${abs.toFixed(0)}`;
}
