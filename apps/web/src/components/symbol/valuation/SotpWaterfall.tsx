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
import { useIsMobile } from "@/lib/useIsMobile";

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
  const isMobile = useIsMobile();
  const segments = segmentModel?.segments ?? [];
  if (segments.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Segment sum-of-parts" />
        <EmptyState label="No segment valuation model is available. Reported operating segments may still appear in Company." />
      </div>
    );
  }

  const totalEv = segmentModel?.total_enterprise_value || 0;
  const netDebt = segmentModel?.net_debt || 0;
  const equity = segmentModel?.equity_value || totalEv - netDebt;
  const impliedPrice = segmentModel?.implied_price;

  // 2026-05-17 — the bar represents share of VALUE only (canonical SOTP
  // reading). Accept either `enterprise_value` (canonical field emitted
  // by the segment_model tool handler) OR legacy `dcf_value`. Also
  // accept the pre-computed `pct_of_total` so we don't have to redo the
  // division. Per-segment rows below still surface revenue as context.
  function segValue(s: typeof segments[number]): number | null {
    if (typeof s.enterprise_value === "number" && Number.isFinite(s.enterprise_value)) return s.enterprise_value;
    if (typeof s.dcf_value === "number" && Number.isFinite(s.dcf_value as number)) return s.dcf_value as number;
    return null;
  }
  function segPctOfTotal(s: typeof segments[number]): number | null {
    if (typeof s.pct_of_total === "number" && Number.isFinite(s.pct_of_total)) return s.pct_of_total;
    return null;
  }
  const allHaveValue = segments.every(
    (s) => segValue(s) !== null || segPctOfTotal(s) !== null,
  );
  const valueBarReady =
    allHaveValue &&
    (totalEv > 0 || segments.every((s) => segPctOfTotal(s) !== null));
  const widths = segments.map((seg) => {
    if (!valueBarReady) return 0;
    const pct = segPctOfTotal(seg);
    if (pct !== null) return pct;
    const ev = segValue(seg);
    if (ev !== null && totalEv > 0) return ev / totalEv;
    return 0;
  });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Segment sum-of-parts" hint="Contributions to total enterprise value" />
      <div
        style={{
          padding: isMobile ? "10px 12px" : "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: isMobile ? 8 : 12,
        }}
      >
        {valueBarReady ? (
          <>
            {/* Caption — names what the bar widths mean. */}
            <div
              style={{
                fontSize: "0.66rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                fontWeight: 600,
              }}
            >
              Share of enterprise value
            </div>

            {/* Stacked horizontal bar of segment EV widths */}
            <div
              style={{
                display: "flex",
                gap: 2,
                height: isMobile ? 22 : 28,
                borderRadius: 6,
                overflow: "hidden",
                background: "var(--border, rgba(255,255,255,0.06))",
              }}
            >
              {segments.map((seg, i) => {
                const pct = widths[i] * 100;
                return (
                  <div
                    key={seg.name + i}
                    className="rd-num"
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
                    {pct >= 8 ? `${pct.toFixed(0)}%` : ""}
                  </div>
                );
              })}
            </div>
          </>
        ) : (
          // No per-segment DCF values from the LA — be honest about it.
          // Per-segment rows below still show revenue as context.
          <div
            style={{
              fontSize: "0.72rem",
              color: "var(--muted)",
              padding: "8px 10px",
              background: "var(--bg-inset)",
              borderRadius: 6,
              border: "1px dashed var(--border)",
            }}
          >
            Per-segment enterprise-value breakdown not modeled for this symbol.
            Revenue context shown below.
          </div>
        )}

        {/* Per-segment rows */}
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {segments.map((seg, i) => {
            const frac = valueBarReady ? widths[i] : null;
            return (
              <div
                key={seg.name + i}
                style={{
                  display: "grid",
                  // Mobile drops the revenue column to keep the row in
                  // ~343px viewport without truncating the segment name.
                  gridTemplateColumns: isMobile ? "12px 1fr 44px" : "14px 1fr auto auto",
                  gap: isMobile ? 8 : 10,
                  alignItems: "center",
                  fontSize: isMobile ? "0.72rem" : "0.76rem",
                }}
              >
                <div
                  style={{
                    width: isMobile ? 8 : 10,
                    height: isMobile ? 8 : 10,
                    borderRadius: 2,
                    background: PALETTE[i % PALETTE.length],
                  }}
                />
                <span style={{ color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {seg.name}
                </span>
                {!isMobile && (
                  <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums", fontSize: "0.72rem" }}>
                    {typeof seg.current_revenue === "number"
                      ? `$${(seg.current_revenue / 1e9).toFixed(1)}B rev`
                      : ""}
                  </span>
                )}
                <span
                  className="rd-num"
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
      <span className="rd-num" style={{ fontSize: "0.92rem", fontWeight: 700, color, fontVariantNumeric: "tabular-nums" }}>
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
