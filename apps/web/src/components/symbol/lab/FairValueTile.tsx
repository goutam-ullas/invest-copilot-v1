"use client";

/**
 * A fair-value tile without a verdict (driver-model plan, Phase 4).
 *
 * Replaces the call card inside the Lab's Dawo · Your · Street triad. It shows
 * a label, a price, its distance from today's price and the bear/base/bull
 * rail — and no chip that tells the user what to think. Accepts the old
 * card's props so the Lab's wiring is unchanged; `view` and `conviction` are
 * accepted and ignored.
 */
import React from "react";

type Props = {
  symbol: string;
  view?: string | null;
  conviction?: number | null;
  currentPrice: number | null;
  baseTargetPrice: number | null;
  baseScenarioPrice?: number | null;
  isBlended?: boolean;
  bearPrice?: number | null;
  bullPrice?: number | null;
  upsidePct?: number | null;
  viewLabel?: string;
  viewLinkHref?: string | null;
  accentColor?: "dawo" | "you" | "street" | string;
  dense?: boolean;
  fairValueLabel?: string;
  headerNote?: React.ReactNode;
  /** Replaces the bear/bull rail line when the headline is not a scenario figure (the driver read). */
  railNote?: React.ReactNode;
  primaryMethod?: string | null;
  methodsVsPrice?: unknown;
  valuationRange?: unknown;
};

const usd = (v: number | null | undefined) =>
  v == null || Number.isNaN(v) ? "—" : `$${v.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const pct = (v: number | null | undefined) =>
  v == null || Number.isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;

export function FairValueTile({ currentPrice, baseTargetPrice, bearPrice, bullPrice, upsidePct, viewLabel, accentColor, fairValueLabel, headerNote, railNote }: Props) {
  const accent = accentColor === "you" ? "var(--tone-info, #22d3ee)" : accentColor === "street" ? "var(--muted)" : "var(--accent, #1A8FD4)";
  const up = upsidePct ?? (baseTargetPrice != null && currentPrice ? baseTargetPrice / currentPrice - 1 : null);
  return (
    <div style={{ padding: "12px 14px", borderRadius: 10, border: "1px solid var(--border, rgba(255,255,255,0.08))",
                  background: "var(--card, rgba(255,255,255,0.03))", borderTop: `2px solid ${accent}`, display: "grid", gap: 6 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span style={{ fontSize: "0.68rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
          {viewLabel || "Fair value"}
        </span>
        {headerNote}
      </div>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
        <span style={{ fontSize: "1.35rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>{usd(baseTargetPrice)}</span>
        <span style={{ fontSize: "0.8rem", color: up == null ? "var(--muted)" : up >= 0 ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)" }}>
          {pct(up)} vs today
        </span>
      </div>
      <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
        {railNote ?? <>{fairValueLabel || "Fair value"} · bear {usd(bearPrice)} · bull {usd(bullPrice)}</>}
      </div>
    </div>
  );
}
