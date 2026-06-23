"use client";

/**
 * HeadlineMetrics — Phase N3.
 *
 * Top-of-Financials-tab card surfacing scale + growth headlines that
 * the Valuation tab's KeyMetricsGrid doesn't cover: market cap, FCF
 * yield, ROIC, 3-year revenue CAGR, forward EPS growth. Each row
 * carries a tone-coded caption (similar pattern to KeyMetricsGrid I4
 * tile captions) so the reader can scan strength/weakness at a glance.
 *
 * Renders nothing when none of the source fields are populated
 * (graceful absence on legacy rows / ETFs).
 */

import React from "react";
import { SectionHeader } from "../valuation/ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

export type HeadlineMetricsProps = {
  marketCap?: number | null;
  fcfYield?: number | null;
  roic?: number | null;
  revCagr3y?: number | null;
  fwdEpsGrowth?: number | null;
  shareDilution1y?: number | null;
};

type Tone = "good" | "warn" | "bad" | "muted";

function fmtMarketCap(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (a >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}
function fmtPct(v: number, decimals = 1): string {
  return `${v >= 0 ? "" : ""}${v.toFixed(decimals)}%`;
}

function captionForFcfYield(y: number): { caption: string; tone: Tone } {
  if (y >= 5) return { caption: "rich", tone: "good" };
  if (y >= 2) return { caption: "healthy", tone: "good" };
  if (y > 0) return { caption: "thin", tone: "warn" };
  return { caption: "negative", tone: "bad" };
}
function captionForRoic(r: number): { caption: string; tone: Tone } {
  if (r >= 0.20) return { caption: "exceptional", tone: "good" };
  if (r >= 0.12) return { caption: "strong", tone: "good" };
  if (r >= 0.07) return { caption: "average", tone: "muted" };
  if (r > 0) return { caption: "weak", tone: "warn" };
  return { caption: "destructive", tone: "bad" };
}
function captionForCagr(c: number): { caption: string; tone: Tone } {
  if (c >= 20) return { caption: "high growth", tone: "good" };
  if (c >= 10) return { caption: "solid growth", tone: "good" };
  if (c >= 3) return { caption: "modest growth", tone: "muted" };
  if (c > 0) return { caption: "slow", tone: "warn" };
  return { caption: "contracting", tone: "bad" };
}
function captionForDilution(d: number): { caption: string; tone: Tone } {
  if (d <= 0) return { caption: "buybacks", tone: "good" };
  if (d <= 1) return { caption: "minimal", tone: "muted" };
  if (d <= 3) return { caption: "moderate", tone: "warn" };
  return { caption: "heavy", tone: "bad" };
}

const TONE_COLOR: Record<Tone, string> = {
  good: "var(--tone-good, #4ade80)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};

type Tile = {
  label: string;
  value: string;
  caption?: string;
  tone?: Tone;
  hint?: string;
  term?: GlossaryTerm;
};

export function HeadlineMetrics(props: HeadlineMetricsProps) {
  const isMobile = useIsMobile();
  const tiles: Tile[] = [];

  if (typeof props.marketCap === "number" && props.marketCap > 0) {
    tiles.push({
      label: "Market cap",
      value: fmtMarketCap(props.marketCap),
      hint: "Current shares × last price",
    });
  }
  if (typeof props.fcfYield === "number" && Number.isFinite(props.fcfYield)) {
    const c = captionForFcfYield(props.fcfYield);
    tiles.push({
      label: "FCF yield",
      value: fmtPct(props.fcfYield),
      caption: c.caption,
      tone: c.tone,
      term: "fcf_yield",
    });
  }
  if (typeof props.roic === "number" && Number.isFinite(props.roic)) {
    const c = captionForRoic(props.roic);
    tiles.push({
      label: "ROIC",
      value: fmtPct(props.roic * 100),
      caption: c.caption,
      tone: c.tone,
      term: "roic",
    });
  }
  if (typeof props.revCagr3y === "number" && Number.isFinite(props.revCagr3y)) {
    const c = captionForCagr(props.revCagr3y);
    tiles.push({
      label: "Revenue CAGR (3y)",
      value: fmtPct(props.revCagr3y),
      caption: c.caption,
      tone: c.tone,
      term: "cagr",
    });
  }
  if (typeof props.fwdEpsGrowth === "number" && Number.isFinite(props.fwdEpsGrowth)) {
    const c = captionForCagr(props.fwdEpsGrowth);
    tiles.push({
      label: "EPS growth (fwd)",
      value: fmtPct(props.fwdEpsGrowth),
      caption: c.caption,
      tone: c.tone,
      hint: "Consensus next-twelve-month EPS growth",
    });
  }
  if (typeof props.shareDilution1y === "number" && Number.isFinite(props.shareDilution1y)) {
    const c = captionForDilution(props.shareDilution1y);
    tiles.push({
      label: "Share dilution (1y)",
      value: fmtPct(props.shareDilution1y),
      caption: c.caption,
      tone: c.tone,
      term: "dilution",
    });
  }

  if (tiles.length === 0) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Headline metrics"
        hint="Scale, growth, and capital efficiency at a glance"
      />
      <div
        style={{
          display: "grid",
          gridTemplateColumns: `repeat(auto-fit, minmax(${isMobile ? 110 : 150}px, 1fr))`,
          gap: isMobile ? 8 : 10,
        }}
      >
        {tiles.map((t) => (
          <Tile key={t.label} {...t} />
        ))}
      </div>
    </div>
  );
}

function Tile(t: Tile) {
  const captionColor = t.tone ? TONE_COLOR[t.tone] : "var(--muted)";
  return (
    <div
      title={t.hint}
      style={{
        padding: "12px 14px",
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
        <span>{t.label}</span>
        {t.term && <Jargon term={t.term} iconOnly />}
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
        {t.value}
      </div>
      {t.caption && (
        <div
          style={{
            fontSize: "0.66rem",
            color: captionColor,
            fontWeight: 600,
            textTransform: "lowercase",
            letterSpacing: "0.02em",
          }}
        >
          {t.caption}
        </div>
      )}
    </div>
  );
}
