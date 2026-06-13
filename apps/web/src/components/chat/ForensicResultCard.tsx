"use client";

/**
 * ForensicResultCard — rich inline renderer for the `forensic_check`
 * tool result.
 *
 * 2026-05-15 — pairs the chat's existing rich renderers (StressTest,
 * MonteCarlo, HistoricalReplay) for the forensic_check tool. Was
 * previously falling back to a collapsible JSON dump.
 *
 * Input shape (from copilot_tools._forensic_check):
 *   {
 *     type: "forensic_check",
 *     symbol: "AAPL",
 *     signals: {
 *       beneish_m, beneish_flag, piotroski_f, piotroski_signals,
 *       accruals_ratio, cash_conversion_ratio, interpretation, ...
 *     }
 *   }
 *
 * Reuses the same threshold logic as the per-symbol Financials tab's
 * ForensicsGrid so the visual language matches.
 */

import React from "react";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

type ForensicSignals = {
  beneish_m?: number | null;
  beneish_flag?: boolean | null;
  piotroski_f?: number | null;
  piotroski_signals?: number | null;
  accruals_ratio?: number | null;
  cash_conversion_ratio?: number | null;
  fcf_conversion?: number | null;
  interpretation?: string | null;
  data_quality?: string | null;
};

export type ForensicResult = {
  type?: string;
  symbol?: string;
  is_etf?: boolean;
  message?: string;
  signals?: ForensicSignals | null;
  error?: string | null;
};

type Props = {
  data: ForensicResult;
  onOpenResearch?: (symbol: string) => void;
};

const TONE = {
  good: "var(--text)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
} as const;

type Tone = keyof typeof TONE;

type Badge = {
  label: string;
  value: string;
  status: string;
  tone: Tone;
  tip: string;
  term?: GlossaryTerm;
};

function buildBadges(signals: ForensicSignals): Badge[] {
  const out: Badge[] = [];

  // Beneish M — earnings manipulation likelihood
  if (typeof signals.beneish_m === "number" && Number.isFinite(signals.beneish_m)) {
    const m = signals.beneish_m;
    const flagged = signals.beneish_flag === true;
    out.push({
      label: "Beneish M",
      term: "beneish_m",
      value: m.toFixed(2),
      status: flagged ? "Flagged" : "Clean",
      tone: flagged ? "bad" : "good",
      tip: flagged
        ? "M > −1.78 — elevated risk of accounting manipulation. Read the Item 7 MD&A on the Catalysts tab for context."
        : "M ≤ −2.22 — typical of clean accounting profile.",
    });
  }

  // Piotroski F — financial-strength scorecard
  if (typeof signals.piotroski_f === "number" && Number.isFinite(signals.piotroski_f)) {
    const f = signals.piotroski_f;
    const tone: Tone = f >= 7 ? "good" : f >= 4 ? "warn" : "bad";
    const status = f >= 7 ? "Strong" : f >= 4 ? "Average" : "Weak";
    out.push({
      label: "Piotroski F",
      term: "piotroski_f",
      value: `${f}/9`,
      status,
      tone,
      tip: `Higher is better. 7-9 strong, 4-6 average, 0-3 weak fundamentals.`,
    });
  }

  // Accruals — quality of reported earnings
  if (typeof signals.accruals_ratio === "number" && Number.isFinite(signals.accruals_ratio)) {
    const a = signals.accruals_ratio;
    const abs = Math.abs(a);
    const tone: Tone = abs <= 0.05 ? "good" : abs <= 0.10 ? "warn" : "bad";
    const status = abs <= 0.05 ? "Clean" : abs <= 0.10 ? "Moderate" : "Elevated";
    out.push({
      label: "Accruals",
      term: "accruals_ratio",
      value: `${(a * 100).toFixed(1)}%`,
      status,
      tone,
      tip: "How much of reported profit is non-cash. ≤5% clean, 5-10% moderate, >10% quality concern.",
    });
  }

  // Cash conversion
  const cc =
    typeof signals.cash_conversion_ratio === "number"
      ? signals.cash_conversion_ratio
      : typeof signals.fcf_conversion === "number"
      ? signals.fcf_conversion
      : null;
  if (typeof cc === "number" && Number.isFinite(cc)) {
    const tone: Tone = cc >= 0.85 ? "good" : cc >= 0.5 ? "warn" : "bad";
    const status = cc >= 1.0 ? "Excellent" : cc >= 0.85 ? "Healthy" : cc >= 0.5 ? "Watch" : "Weak";
    out.push({
      label: "Cash conversion",
      term: "cash_conversion",
      value: cc.toFixed(2),
      status,
      tone,
      tip: "FCF ÷ Net income. ≥1.0 excellent, 0.85-1.0 healthy, <0.5 cash-quality red flag.",
    });
  }

  return out;
}

export function ForensicResultCard({ data, onOpenResearch }: Props) {
  if (!data || typeof data !== "object") return null;
  const symbol = (data.symbol || "").toUpperCase();

  // ETF or coverage-gated response — render a single muted line.
  if (data.is_etf || (typeof data.message === "string" && data.message)) {
    return (
      <div style={mutedCardStyle}>
        <strong>{symbol}</strong>: {data.message || "Forensic checks not applicable."}
      </div>
    );
  }
  if (data.error) {
    return (
      <div style={mutedCardStyle}>
        <strong>{symbol}</strong>: {data.error}
      </div>
    );
  }
  if (!data.signals) {
    return (
      <div style={mutedCardStyle}>
        <strong>{symbol}</strong>: No forensic signals available yet.
      </div>
    );
  }

  const badges = buildBadges(data.signals);
  if (badges.length === 0) {
    return (
      <div style={mutedCardStyle}>
        <strong>{symbol}</strong>: Forensic data sparse — no usable signals on file.
      </div>
    );
  }

  // Overall tone = worst-of badges (drives the left-edge accent color).
  const worst: Tone = badges.some((b) => b.tone === "bad")
    ? "bad"
    : badges.some((b) => b.tone === "warn")
    ? "warn"
    : "good";

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `3px solid ${worst === "bad" ? "var(--tone-bad, #f87171)" : "var(--border-strong, var(--border))"}`,
        borderRadius: 8,
        padding: "10px 12px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <button
          type="button"
          onClick={onOpenResearch ? () => onOpenResearch(symbol) : undefined}
          disabled={!onOpenResearch}
          style={{
            background: "none",
            border: "none",
            padding: 0,
            color: "var(--text)",
            fontSize: "0.92rem",
            fontWeight: 700,
            cursor: onOpenResearch ? "pointer" : "default",
            fontFamily: "inherit",
            textDecoration: onOpenResearch ? "underline" : "none",
            textUnderlineOffset: 2,
            textDecorationColor: "var(--border-strong, var(--border))",
          }}
        >
          {symbol}
        </button>
        <span
          style={{
            fontSize: "0.6rem",
            fontWeight: 800,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: "var(--muted)",
          }}
        >
          Forensic check
        </span>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(100px, 1fr))", gap: 6 }}>
        {badges.map((b, i) => (
          <BadgeTile key={i} badge={b} />
        ))}
      </div>

      {data.signals.interpretation && (
        <div style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.5 }}>
          {data.signals.interpretation}
        </div>
      )}
    </div>
  );
}

function BadgeTile({ badge }: { badge: Badge }) {
  return (
    <div
      style={{
        background: "var(--bg-inset, var(--card2))",
        border: "1px solid var(--border)",
        borderRadius: 6,
        padding: "4px 8px",
        display: "flex",
        flexDirection: "column",
        gap: 1,
      }}
      title={badge.tip}
    >
      <div
        style={{
          fontSize: "0.56rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          fontWeight: 600,
          display: "inline-flex",
          alignItems: "center",
          gap: 3,
        }}
      >
        {badge.label}
        {badge.term && <Jargon term={badge.term} iconOnly />}
      </div>
      <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
        <span style={{ fontSize: "0.86rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
          {badge.value}
        </span>
        <span style={{ fontSize: "0.66rem", fontWeight: 700, color: TONE[badge.tone], textTransform: "uppercase", letterSpacing: "0.04em" }}>
          {badge.status}
        </span>
      </div>
    </div>
  );
}

const mutedCardStyle: React.CSSProperties = {
  fontSize: "0.78rem",
  color: "var(--muted)",
  padding: "8px 10px",
  background: "var(--bg-inset)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  fontStyle: "italic",
  lineHeight: 1.5,
};
