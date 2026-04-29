"use client";

/**
 * EarningsQualityCard — Phase N3.
 *
 * Quality-of-earnings checks complementary to the ForensicsGrid headline
 * scores. Where ForensicsGrid surfaces composite scores (Piotroski F,
 * Beneish M, Altman Z, FCF Quality), this card surfaces the underlying
 * SIGNAL components that drive earnings credibility:
 *   • Accruals ratio — reported earnings vs cash flow gap
 *   • Cash conversion — operating cash flow / net income
 *   • Beat rate — historical earnings beat percentage
 *   • Earnings sustainability — qualitative tag (durable / volatile / etc.)
 *
 * Each row hides individually when its source field is null. When all
 * four are absent, the entire card hides.
 */

import React from "react";
import { SectionHeader } from "../valuation/ScenarioBars";

export type EarningsQualityCardProps = {
  accrualsRatio?: number | null;
  cashConversionRatio?: number | null;
  beatRate?: number | null;
  beatRateLookback?: number | null; // count of quarters used
  earningsSustainability?: string | null;
  receivablesVsRevenue?: number | null;
};

type Tone = "good" | "warn" | "bad" | "muted";

const TONE_COLOR: Record<Tone, string> = {
  good: "var(--tone-good, #4ade80)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};

function fmtPct(v: number, decimals = 1): string {
  return `${v.toFixed(decimals)}%`;
}

function fmtRatio(v: number): string {
  return `${v.toFixed(2)}×`;
}

function captionForAccruals(a: number): { caption: string; tone: Tone } {
  if (a <= 0.05) return { caption: "clean", tone: "good" };
  if (a <= 0.10) return { caption: "moderate", tone: "muted" };
  return { caption: "elevated · earnings-quality risk", tone: "bad" };
}
function captionForCashConv(r: number): { caption: string; tone: Tone } {
  if (r >= 1.10) return { caption: "healthy", tone: "good" };
  if (r >= 0.85) return { caption: "in line", tone: "muted" };
  if (r > 0) return { caption: "weak — earnings outpace cash", tone: "warn" };
  return { caption: "negative cash conversion", tone: "bad" };
}
function captionForBeatRate(b: number): { caption: string; tone: Tone } {
  if (b >= 0.75) return { caption: "consistent beats", tone: "good" };
  if (b >= 0.5) return { caption: "mixed", tone: "muted" };
  return { caption: "regular misses", tone: "bad" };
}
function captionForReceivables(r: number): { caption: string; tone: Tone } {
  // r is delta in pp between receivables growth and revenue growth.
  // Positive = receivables growing FASTER than revenue (channel stuffing risk).
  if (r >= 5) return { caption: "channel stuffing risk", tone: "bad" };
  if (r >= 2) return { caption: "watching", tone: "warn" };
  return { caption: "in line", tone: "muted" };
}
function captionForSustainability(s: string): { caption: string; tone: Tone } {
  const k = s.toLowerCase();
  if (k.includes("durable") || k.includes("strong")) return { caption: s, tone: "good" };
  if (k.includes("volatile") || k.includes("weak") || k.includes("declining"))
    return { caption: s, tone: "warn" };
  if (k.includes("manipulation") || k.includes("flag"))
    return { caption: s, tone: "bad" };
  return { caption: s, tone: "muted" };
}

type Row = {
  label: string;
  value: string;
  caption?: string;
  tone?: Tone;
  hint?: string;
};

export function EarningsQualityCard(props: EarningsQualityCardProps) {
  const rows: Row[] = [];

  if (typeof props.accrualsRatio === "number" && Number.isFinite(props.accrualsRatio)) {
    const c = captionForAccruals(props.accrualsRatio);
    rows.push({
      label: "Accruals ratio",
      value: props.accrualsRatio.toFixed(3),
      caption: c.caption,
      tone: c.tone,
      hint: "(Net income − cash from operations) / total assets. > 0.10 flags earnings-quality risk.",
    });
  }
  if (typeof props.cashConversionRatio === "number" && Number.isFinite(props.cashConversionRatio)) {
    const c = captionForCashConv(props.cashConversionRatio);
    rows.push({
      label: "Cash conversion",
      value: fmtRatio(props.cashConversionRatio),
      caption: c.caption,
      tone: c.tone,
      hint: "Operating cash flow / net income. >1.10× = cash flow validates earnings.",
    });
  }
  if (typeof props.beatRate === "number" && Number.isFinite(props.beatRate)) {
    const c = captionForBeatRate(props.beatRate);
    const lookbackText = props.beatRateLookback
      ? ` (last ${props.beatRateLookback}q)`
      : "";
    rows.push({
      label: "EPS beat rate" + lookbackText,
      value: fmtPct(props.beatRate * 100, 0),
      caption: c.caption,
      tone: c.tone,
      hint: "Fraction of quarters where reported EPS exceeded consensus.",
    });
  }
  if (typeof props.receivablesVsRevenue === "number" && Number.isFinite(props.receivablesVsRevenue)) {
    const c = captionForReceivables(props.receivablesVsRevenue);
    rows.push({
      label: "AR vs revenue growth",
      value: `${props.receivablesVsRevenue > 0 ? "+" : ""}${props.receivablesVsRevenue.toFixed(1)}pp`,
      caption: c.caption,
      tone: c.tone,
      hint: "Receivables growth minus revenue growth (pp). Positive = customers paying slower OR aggressive bookings.",
    });
  }
  if (props.earningsSustainability && typeof props.earningsSustainability === "string") {
    const c = captionForSustainability(props.earningsSustainability);
    rows.push({
      label: "Earnings sustainability",
      value: c.caption,
      tone: c.tone,
      hint: "Qualitative tag from forensic engine combining trend, volatility, and reinvestment quality.",
    });
  }

  if (rows.length === 0) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Earnings quality"
        hint="What's underneath the headline scores"
      />
      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        {rows.map((r) => (
          <Row key={r.label} {...r} />
        ))}
      </div>
    </div>
  );
}

function Row(r: Row) {
  const captionColor = r.tone ? TONE_COLOR[r.tone] : "var(--muted)";
  return (
    <div
      title={r.hint}
      style={{
        display: "grid",
        gridTemplateColumns: "1.1fr 0.7fr 1.4fr",
        gap: 10,
        alignItems: "baseline",
        fontSize: "0.78rem",
      }}
    >
      <div style={{ color: "var(--muted)", fontSize: "0.7rem" }}>{r.label}</div>
      <div
        style={{
          color: "var(--text)",
          fontWeight: 700,
          fontVariantNumeric: "tabular-nums",
          fontFamily: "var(--mono, ui-monospace, monospace)",
          textAlign: "right",
        }}
      >
        {r.value}
      </div>
      {r.caption && (
        <div
          style={{
            color: captionColor,
            fontSize: "0.7rem",
            fontWeight: 500,
            textTransform: "lowercase",
            textAlign: "right",
          }}
        >
          {r.caption}
        </div>
      )}
    </div>
  );
}
