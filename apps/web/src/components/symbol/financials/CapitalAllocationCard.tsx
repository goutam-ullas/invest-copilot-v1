"use client";

/**
 * CapitalAllocationCard — Phase N3.
 *
 * Surfaces how the company returns capital to shareholders (dividends,
 * buybacks) and how aggressively it reinvests (capex intensity, R&D
 * intensity, reinvestment rate). Complements ForensicsGrid (financial
 * health) and EarningsQualityCard (signal underneath earnings) on the
 * Financials tab.
 *
 * Each row hides individually when its source is null. Card hides when
 * all rows are absent.
 */

import React from "react";
import { SectionHeader } from "../valuation/ScenarioBars";

export type CapitalAllocationCardProps = {
  divYield?: number | null;
  buybackYield?: number | null;
  shareholderYield?: number | null;
  capexIntensity?: number | null;
  capexTrend?: string | null;
  rdIntensity?: number | null;
  reinvestmentRate?: number | null;
  effectiveTaxRate?: number | null;
  dividendSustainability?: string | null;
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

function captionForDivYield(y: number): { caption: string; tone: Tone } {
  if (y >= 5) return { caption: "high yield", tone: "good" };
  if (y >= 2) return { caption: "yielder", tone: "good" };
  if (y > 0) return { caption: "token payout", tone: "muted" };
  return { caption: "no dividend", tone: "muted" };
}
function captionForBuyback(y: number): { caption: string; tone: Tone } {
  if (y >= 5) return { caption: "aggressive", tone: "good" };
  if (y >= 2) return { caption: "consistent", tone: "good" };
  if (y > 0) return { caption: "modest", tone: "muted" };
  return { caption: "net dilution", tone: "warn" };
}
function captionForCapexIntensity(c: number): { caption: string; tone: Tone } {
  // c is fraction of revenue (0.05 = 5%)
  const pct = c * 100;
  if (pct >= 15) return { caption: "heavy capex", tone: "warn" };
  if (pct >= 5) return { caption: "moderate", tone: "muted" };
  if (pct > 0) return { caption: "asset-light", tone: "good" };
  return { caption: "—", tone: "muted" };
}
function captionForRdIntensity(r: number): { caption: string; tone: Tone } {
  const pct = r * 100;
  if (pct >= 15) return { caption: "R&D-heavy", tone: "good" };
  if (pct >= 5) return { caption: "innovating", tone: "good" };
  if (pct > 0) return { caption: "low R&D", tone: "muted" };
  return { caption: "—", tone: "muted" };
}
function captionForReinvestment(r: number): { caption: string; tone: Tone } {
  const pct = r * 100;
  if (pct >= 50) return { caption: "growth mode", tone: "good" };
  if (pct >= 20) return { caption: "balanced", tone: "muted" };
  if (pct > 0) return { caption: "harvesting", tone: "muted" };
  return { caption: "—", tone: "muted" };
}
function captionForTaxRate(t: number): { caption: string; tone: Tone } {
  const pct = t * 100;
  if (pct >= 30) return { caption: "high tax", tone: "muted" };
  if (pct >= 15) return { caption: "normal", tone: "muted" };
  if (pct > 0) return { caption: "low tax", tone: "muted" };
  return { caption: "—", tone: "muted" };
}
function captionForDivSustainability(s: string): { caption: string; tone: Tone } {
  const k = s.toLowerCase();
  if (k.includes("safe") || k.includes("strong")) return { caption: s, tone: "good" };
  if (k.includes("at risk") || k.includes("strained")) return { caption: s, tone: "warn" };
  if (k.includes("unsafe") || k.includes("cut")) return { caption: s, tone: "bad" };
  return { caption: s, tone: "muted" };
}

type Row = {
  label: string;
  value: string;
  caption?: string;
  tone?: Tone;
  hint?: string;
};

export function CapitalAllocationCard(props: CapitalAllocationCardProps) {
  const rows: Row[] = [];

  // Total shareholder yield (div + buyback) — derive when both present
  if (
    typeof props.divYield === "number" &&
    Number.isFinite(props.divYield) &&
    typeof props.buybackYield === "number" &&
    Number.isFinite(props.buybackYield)
  ) {
    const total = props.divYield + props.buybackYield;
    const tone: Tone = total >= 5 ? "good" : total >= 2 ? "good" : "muted";
    rows.push({
      label: "Shareholder yield (div + buyback)",
      value: fmtPct(total),
      tone,
      caption: total >= 5 ? "strong return" : total >= 2 ? "balanced" : "thin",
      hint: "Combined dividend + buyback yield. >5% suggests shareholder-friendly capital allocation.",
    });
  }

  if (typeof props.divYield === "number" && Number.isFinite(props.divYield)) {
    const c = captionForDivYield(props.divYield);
    rows.push({
      label: "Dividend yield",
      value: fmtPct(props.divYield, 2),
      caption: c.caption,
      tone: c.tone,
    });
  }
  if (typeof props.buybackYield === "number" && Number.isFinite(props.buybackYield)) {
    const c = captionForBuyback(props.buybackYield);
    rows.push({
      label: "Buyback yield (TTM)",
      value: fmtPct(props.buybackYield),
      caption: c.caption,
      tone: c.tone,
      hint: "Net buyback as % of market cap. Positive = shares retired; negative = net issuance.",
    });
  }
  if (props.dividendSustainability && typeof props.dividendSustainability === "string") {
    const c = captionForDivSustainability(props.dividendSustainability);
    rows.push({
      label: "Dividend sustainability",
      value: c.caption,
      tone: c.tone,
      hint: "Qualitative payout-coverage tag derived from FCF coverage + payout ratio.",
    });
  }
  if (typeof props.capexIntensity === "number" && Number.isFinite(props.capexIntensity)) {
    const c = captionForCapexIntensity(props.capexIntensity);
    const trendNote = props.capexTrend ? ` · ${props.capexTrend}` : "";
    rows.push({
      label: "Capex intensity",
      value: fmtPct(props.capexIntensity * 100),
      caption: c.caption + trendNote,
      tone: c.tone,
      hint: "Capex / revenue. Higher = more capital-intensive (manufacturing, energy, REITs).",
    });
  }
  if (typeof props.rdIntensity === "number" && Number.isFinite(props.rdIntensity)) {
    const c = captionForRdIntensity(props.rdIntensity);
    rows.push({
      label: "R&D intensity",
      value: fmtPct(props.rdIntensity * 100),
      caption: c.caption,
      tone: c.tone,
      hint: "R&D / revenue. >15% common in software / biotech; <2% in mature consumer staples.",
    });
  }
  if (typeof props.reinvestmentRate === "number" && Number.isFinite(props.reinvestmentRate)) {
    const c = captionForReinvestment(props.reinvestmentRate);
    rows.push({
      label: "Reinvestment rate",
      value: fmtPct(props.reinvestmentRate * 100),
      caption: c.caption,
      tone: c.tone,
      hint: "Fraction of operating cash flow reinvested in capex + R&D vs returned to shareholders.",
    });
  }
  if (typeof props.effectiveTaxRate === "number" && Number.isFinite(props.effectiveTaxRate)) {
    const c = captionForTaxRate(props.effectiveTaxRate);
    rows.push({
      label: "Effective tax rate",
      value: fmtPct(props.effectiveTaxRate * 100),
      caption: c.caption,
      tone: c.tone,
    });
  }

  if (rows.length === 0) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Capital allocation"
        hint="How capital flows in and out — to shareholders vs back into the business"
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
