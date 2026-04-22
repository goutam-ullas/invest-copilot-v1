"use client";

/**
 * KeyMetricsGrid — extracted grid of valuation multiples and key
 * metrics. Keeps the pattern from legacy SymbolCard but wrapped as
 * a reusable tab component.
 */

import React from "react";
import { SectionHeader } from "./ScenarioBars";
import { CitationPill } from "../shared/CitationPill";

export type KeyMetricsGridProps = {
  peFwd?: number | null;
  evEbitda?: number | null;
  fcfYield?: number | null;
  marketCap?: number | null;
  beta?: number | null;
  high52?: number | null;
  low52?: number | null;
  divYield?: number | null;
  pegRatio?: number | null;
  /** Phase 7.25/B4 — when the metrics bundle was last refreshed by the
   *  nightly enrichment job. Shown as a pill next to the section header
   *  so readers know how fresh the multiples are. */
  asOf?: string | null;
  /** Phase 7.25/B4 — primary vendor for these multiples (FMP by default,
   *  Finnhub fallback). Shown in the pill tooltip. */
  source?: string | null;
};

export function KeyMetricsGrid(props: KeyMetricsGridProps) {
  const tiles: { label: string; value: string; hint?: string }[] = [];

  const pushNumeric = (label: string, v: number | null | undefined, fmt: (x: number) => string, hint?: string) => {
    if (typeof v === "number" && Number.isFinite(v)) tiles.push({ label, value: fmt(v), hint });
  };

  pushNumeric("Fwd P/E", props.peFwd, (x) => x.toFixed(1));
  pushNumeric("EV/EBITDA", props.evEbitda, (x) => x.toFixed(1));
  pushNumeric("FCF yield", props.fcfYield, (x) => `${(x * 100).toFixed(1)}%`);
  pushNumeric("PEG", props.pegRatio, (x) => x.toFixed(2));
  pushNumeric("Beta", props.beta, (x) => x.toFixed(2));
  pushNumeric("Div yield", props.divYield, (x) => `${(x * 100).toFixed(2)}%`);
  pushNumeric("Market cap", props.marketCap, formatMarketCap);
  if (typeof props.high52 === "number" && typeof props.low52 === "number") {
    tiles.push({
      label: "52w range",
      value: `$${props.low52.toFixed(0)} – $${props.high52.toFixed(0)}`,
    });
  }

  if (tiles.length === 0) return null;

  const asOfShort =
    typeof props.asOf === "string" && props.asOf ? props.asOf.slice(0, 10) : null;
  const srcLabel = props.source || "fundamentals";
  const sourcePillLabel = asOfShort
    ? `${srcLabel} · ${asOfShort}`
    : srcLabel;
  const sourcePillTooltip = asOfShort
    ? `All multiples in this grid reflect the ${srcLabel} pull as of ${asOfShort}. Live price tiles (52w, market cap, beta) are re-fetched per session.`
    : `Multiples sourced from ${srcLabel}.`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Key metrics"
        hint={asOfShort ? `as of ${asOfShort}` : undefined}
      />
      {asOfShort && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.66rem", color: "var(--muted)" }}>
          <span>Source:</span>
          <CitationPill label={sourcePillLabel} tooltip={sourcePillTooltip} compact />
        </div>
      )}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))",
          gap: 8,
        }}
      >
        {tiles.map((t) => (
          <MetricTile key={t.label} {...t} />
        ))}
      </div>
    </div>
  );
}

function MetricTile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div
      title={hint}
      style={{
        padding: "10px 12px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.06))",
        borderRadius: 8,
        display: "flex",
        flexDirection: "column",
        gap: 3,
      }}
    >
      <div
        style={{
          fontSize: "0.58rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: "0.92rem",
          fontWeight: 700,
          color: "var(--text)",
          fontVariantNumeric: "tabular-nums",
          lineHeight: 1.1,
        }}
      >
        {value}
      </div>
    </div>
  );
}

function formatMarketCap(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}
