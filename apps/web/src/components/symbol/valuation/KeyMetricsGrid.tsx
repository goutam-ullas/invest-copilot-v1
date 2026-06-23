"use client";

/**
 * KeyMetricsGrid — extracted grid of valuation multiples and key
 * metrics. Keeps the pattern from legacy SymbolCard but wrapped as
 * a reusable tab component.
 */

import React from "react";
import { SectionHeader } from "./ScenarioBars";
import { CitationPill } from "../shared/CitationPill";
import { useIsMobile } from "@/lib/useIsMobile";
import { Jargon } from "@/components/shared/Jargon";
import { ClickableMetric } from "@/components/shared/ClickableMetric";
import type { GlossaryTerm } from "@/lib/glossary";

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
  source?: string | null;
  onAskDawo?: (prompt: string) => void;
  symbol?: string;
};

type Tile = {
  label: string;
  value: string;
  hint?: string;
  caption?: string;
  captionTone?: "good" | "warn" | "bad" | "muted";
  // Phase Q-glossary (2026-05-15) — when set, the tile label gets a
  // hoverable (?) icon backed by the central glossary. Optional so
  // non-jargon tiles (e.g. "Market cap", "52w range") stay clean.
  term?: GlossaryTerm;
};

// Phase I4 — V3 import: each tile gets a 3rd-row tone-context caption.
// Value-derived heuristics — no new data plumbing needed. Comparative
// captions (vs peer median, YoY) are best-effort and left muted when
// the comparator isn't available.
function captionForBeta(b: number): { caption: string; tone: Tile["captionTone"] } {
  if (b >= 1.3) return { caption: "high vol", tone: "warn" };
  if (b <= 0.8) return { caption: "defensive", tone: "good" };
  return { caption: "market", tone: "muted" };
}
function captionForFcfYield(y: number): { caption: string; tone: Tile["captionTone"] } {
  // y is a decimal (e.g. 0.045 = 4.5%)
  if (y >= 0.05) return { caption: "rich", tone: "good" };
  if (y >= 0.02) return { caption: "healthy", tone: "good" };
  if (y > 0) return { caption: "thin", tone: "warn" };
  return { caption: "negative", tone: "bad" };
}
function captionForFwdPE(pe: number): { caption: string; tone: Tile["captionTone"] } {
  if (pe < 0) return { caption: "loss-making", tone: "bad" };
  if (pe >= 35) return { caption: "elevated", tone: "warn" };
  if (pe >= 15) return { caption: "in line", tone: "muted" };
  return { caption: "discount", tone: "good" };
}
function captionForEvEbitda(m: number): { caption: string; tone: Tile["captionTone"] } {
  if (m < 0) return { caption: "negative EBITDA", tone: "bad" };
  if (m >= 25) return { caption: "elevated", tone: "warn" };
  if (m >= 10) return { caption: "in line", tone: "muted" };
  return { caption: "discount", tone: "good" };
}
function captionForPEG(p: number): { caption: string; tone: Tile["captionTone"] } {
  if (p <= 0) return { caption: "n/a", tone: "muted" };
  if (p < 1) return { caption: "growth at value", tone: "good" };
  if (p < 1.5) return { caption: "fair", tone: "muted" };
  return { caption: "expensive", tone: "warn" };
}
function captionForDivYield(y: number): { caption: string; tone: Tile["captionTone"] } {
  if (y >= 0.04) return { caption: "high yield", tone: "good" };
  if (y >= 0.01) return { caption: "yielder", tone: "muted" };
  if (y > 0) return { caption: "token payout", tone: "muted" };
  return { caption: "growth name", tone: "muted" };
}
function captionForMarketCap(v: number): { caption: string; tone: Tile["captionTone"] } {
  if (v >= 200e9) return { caption: "mega cap", tone: "muted" };
  if (v >= 10e9) return { caption: "large cap", tone: "muted" };
  if (v >= 2e9) return { caption: "mid cap", tone: "muted" };
  if (v > 0) return { caption: "small cap", tone: "warn" };
  return { caption: "—", tone: "muted" };
}

export function KeyMetricsGrid(props: KeyMetricsGridProps) {
  const isMobile = useIsMobile();
  const tiles: Tile[] = [];

  const pushTile = (t: Tile) => tiles.push(t);

  if (typeof props.peFwd === "number" && Number.isFinite(props.peFwd)) {
    const c = captionForFwdPE(props.peFwd);
    pushTile({ label: "Fwd P/E", value: props.peFwd.toFixed(1), caption: c.caption, captionTone: c.tone, term: "pe_fwd" });
  }
  if (typeof props.evEbitda === "number" && Number.isFinite(props.evEbitda)) {
    const c = captionForEvEbitda(props.evEbitda);
    pushTile({ label: "EV/EBITDA", value: props.evEbitda.toFixed(1), caption: c.caption, captionTone: c.tone, term: "ev_ebitda" });
  }
  if (typeof props.fcfYield === "number" && Number.isFinite(props.fcfYield)) {
    const c = captionForFcfYield(props.fcfYield);
    pushTile({ label: "FCF yield", value: `${(props.fcfYield * 100).toFixed(1)}%`, caption: c.caption, captionTone: c.tone, term: "fcf_yield" });
  }
  if (typeof props.pegRatio === "number" && Number.isFinite(props.pegRatio)) {
    const c = captionForPEG(props.pegRatio);
    pushTile({ label: "PEG", value: props.pegRatio.toFixed(2), caption: c.caption, captionTone: c.tone, term: "peg" });
  }
  if (typeof props.beta === "number" && Number.isFinite(props.beta)) {
    const c = captionForBeta(props.beta);
    pushTile({ label: "Beta", value: props.beta.toFixed(2), caption: c.caption, captionTone: c.tone, term: "beta" });
  }
  if (typeof props.divYield === "number" && Number.isFinite(props.divYield)) {
    const c = captionForDivYield(props.divYield);
    pushTile({ label: "Div yield", value: `${(props.divYield * 100).toFixed(2)}%`, caption: c.caption, captionTone: c.tone, term: "div_yield" });
  }
  if (typeof props.marketCap === "number" && Number.isFinite(props.marketCap)) {
    const c = captionForMarketCap(props.marketCap);
    pushTile({ label: "Market cap", value: formatMarketCap(props.marketCap), caption: c.caption, captionTone: c.tone });
  }
  if (typeof props.high52 === "number" && typeof props.low52 === "number") {
    // Position within 52w range as the caption
    const range = props.high52 - props.low52;
    const caption = range > 0 ? `${range.toFixed(0)} pt range` : "flat range";
    tiles.push({
      label: "52w range",
      value: `$${props.low52.toFixed(0)} – $${props.high52.toFixed(0)}`,
      caption,
      captionTone: "muted",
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
          // Phase I4 — V3 import: dense 4-col grid (auto-fit min 150px so
          // narrow viewports still collapse). Each tile is 3 rows now.
          gridTemplateColumns: `repeat(auto-fit, minmax(${isMobile ? 130 : 150}px, 1fr))`,
          gap: isMobile ? 8 : 10,
        }}
      >
        {tiles.map((t) => (
          <MetricTile key={t.label} {...t} isMobile={isMobile} onAskDawo={props.onAskDawo} symbol={props.symbol} />
        ))}
      </div>
    </div>
  );
}

function MetricTile({ label, value, hint, caption, captionTone, isMobile, term, onAskDawo, symbol }: Tile & { isMobile?: boolean; onAskDawo?: (p: string) => void; symbol?: string }) {
  const captionColor =
    captionTone === "good" ? "var(--tone-good, #4ade80)"
    : captionTone === "warn" ? "var(--tone-warn, #fbbf24)"
    : captionTone === "bad" ? "var(--tone-bad, #f87171)"
    : "var(--muted)";
  return (
    <div
      title={hint}
      style={{
        padding: isMobile ? "10px 12px" : "12px 14px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.06))",
        borderRadius: 8,
        display: "flex",
        flexDirection: "column",
        gap: 4,
      }}
    >
      <div
        style={{
          fontSize: "0.58rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          display: "flex",
          alignItems: "center",
          gap: 4,
        }}
      >
        <span>{label}</span>
        {term && <Jargon term={term} iconOnly />}
      </div>
      <div
        className="rd-num"
        style={{
          fontSize: "1rem",
          fontWeight: 700,
          color: "var(--text)",
          fontVariantNumeric: "tabular-nums",
          fontFamily: "var(--mono, ui-monospace, monospace)",
          lineHeight: 1.1,
        }}
      >
        {onAskDawo ? (
          <ClickableMetric label={label} value={value} symbol={symbol} onAskDawo={onAskDawo} context={caption}>
            {value}
          </ClickableMetric>
        ) : value}
      </div>
      {caption && (
        <div
          style={{
            fontSize: "0.66rem",
            color: captionColor,
            fontWeight: 600,
            textTransform: "lowercase",
            letterSpacing: "0.02em",
          }}
        >
          {caption}
        </div>
      )}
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
