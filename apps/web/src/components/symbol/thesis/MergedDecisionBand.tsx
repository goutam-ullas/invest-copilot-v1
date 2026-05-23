"use client";

/**
 * MergedDecisionBand — single consolidated verdict strip at the top of
 * the Thesis tab. Phase Q1 (May 2026) redesign that absorbs both:
 *
 *   • the hero's `ViewRibbon` style (view + conviction + target + upside)
 *   • the older `ThesisDecisionBand` (view + expected + R/R + 3 scenarios)
 *
 * into one horizontal strip with a left-edge tone color so the reader
 * gets the decision summary in a single pass instead of comparing two
 * near-duplicate bars stacked on top of each other.
 *
 *   ┃[POSITIVE]  ▰▰▰▰▰▰▰▱ 75   Target $440 +67%   Expected $420 +59%   R/R 2.4×   ┃ Bear $321  Base $420  Bull $602
 *
 * Reuses `ViewGauge variant="bar"` from ../hero/ViewGauge for the
 * conviction segment. Graceful degradation: when expected / scenarios /
 * R/R / conviction are absent (legacy / ETF / pre-Phase-7.5 rows), the
 * corresponding chip simply omits.
 */

import React from "react";
import { ViewGauge } from "../hero/ViewGauge";
import { useIsMobile } from "@/lib/useIsMobile";

export type MergedDecisionBandProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  conviction?: number | null;
  headlineTarget?: number | null;
  upsidePct?: number | null;
  expectedPrice?: number | null;
  currentPrice?: number | null;
  bearPrice?: number | null;
  basePrice?: number | null;
  bullPrice?: number | null;
  /** Range-based risk/reward: (target_high − price) / (price − target_low). */
  riskRewardRatio?: number | null;
  /** WS4c — probability-weighted reward/risk: expected upside / expected
   *  downside across the scenario triad. Preferred when present because it
   *  agrees with the prob-weighted verdict (a wide-range bear-weighted name
   *  can have range R/R > 2 yet a NEGATIVE view; this ratio reflects that). */
  probWeightedRR?: number | null;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "UNDERVALUED" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "OVERVALUED" };
  return { color: "var(--tone-warn, #fbbf24)", label: "FAIR VALUE" };
}

function fmtPrice(v: number | null | undefined): string | null {
  if (typeof v !== "number" || !Number.isFinite(v)) return null;
  if (Math.abs(v) >= 100) return `$${v.toFixed(0)}`;
  return `$${v.toFixed(2)}`;
}

export function MergedDecisionBand(props: MergedDecisionBandProps) {
  const isMobile = useIsMobile();
  const tone = viewTone(props.view);
  const targetStr = fmtPrice(props.headlineTarget);
  const expectedStr = fmtPrice(props.expectedPrice);
  const hasUpside =
    typeof props.upsidePct === "number" && Number.isFinite(props.upsidePct);
  const upsideColor = hasUpside
    ? props.upsidePct! >= 0
      ? "var(--tone-good, #4ade80)"
      : "var(--tone-bad, #f87171)"
    : "var(--muted)";
  const showConviction =
    typeof props.conviction === "number" && Number.isFinite(props.conviction);

  // If literally no verdict fields are populated, render nothing
  // (graceful absence on legacy rows / ETFs).
  const anyContent = targetStr || expectedStr || showConviction;
  if (!anyContent) return null;

  // Decide whether to suppress one of (target | expected) when they're
  // visually identical to avoid the reader thinking the page is
  // duplicating numbers. Most Phase 7.5+ rows have expected ≠ target.
  const targetEqExpected =
    typeof props.headlineTarget === "number" &&
    typeof props.expectedPrice === "number" &&
    Math.abs(props.headlineTarget - props.expectedPrice) < 0.5;
  const showTarget = !!targetStr && !targetEqExpected;
  const showExpected = !!expectedStr;

  return (
    <div
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: isMobile ? 10 : 18,
        padding: isMobile ? "10px 12px" : "14px 16px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `4px solid ${tone.color}`,
        borderRadius: 10,
      }}
    >
      {/* View pill */}
      <span
        style={{
          padding: "4px 11px",
          fontSize: "0.68rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: tone.color,
          background: `${tone.color}1a`,
          border: `1px solid ${tone.color}50`,
          borderRadius: 5,
          flexShrink: 0,
        }}
      >
        {tone.label}
      </span>

      {/* Conviction gauge — reuses ViewGauge bar variant. Sized down a
          touch (140px) so it sits comfortably next to the other chips. */}
      {showConviction && (
        <ViewGauge
          view={props.view ?? null}
          conviction={props.conviction!}
          variant="bar"
          size={140}
        />
      )}

      {/* Headline target — suppressed when equal to expected. 2026-05-15
          relabeled "Target" → "12-mo target" so the horizon convention
          (sell-side standard) is explicit at every render site. */}
      {showTarget && (
        <LabeledPrice
          label="12-mo target"
          price={targetStr!}
          upsidePct={hasUpside ? props.upsidePct! : null}
          upsideColor={upsideColor}
        />
      )}

      {/* Expected target (probability-weighted blend) */}
      {showExpected && (
        <LabeledPrice
          label="Expected"
          price={expectedStr!}
          upsidePct={
            showTarget
              ? null /* upside already shown next to target */
              : hasUpside
              ? props.upsidePct!
              : null
          }
          upsideColor={upsideColor}
        />
      )}

      {/* R/R — prefer the probability-weighted ratio (WS4c) when present
          because it agrees with the prob-weighted verdict; fall back to the
          range-based ratio. Each variant is labelled so the number can't be
          misread as the other. */}
      {(() => {
        const pw = props.probWeightedRR;
        const usePw = typeof pw === "number" && Number.isFinite(pw) && pw > 0;
        const range = props.riskRewardRatio;
        const useRange =
          !usePw &&
          typeof range === "number" &&
          Number.isFinite(range) &&
          range > 0;
        if (!usePw && !useRange) return null;
        const value = usePw ? (pw as number) : (range as number);
        const label = usePw ? "R/R ·pw" : "R/R ·range";
        const title = usePw
          ? "Probability-weighted reward/risk: expected upside / expected downside across the bear/base/bull triad, weighted by scenario probabilities. Agrees with the prob-weighted verdict. >1.5× attractive; <1.0× skewed downside."
          : "Range reward/risk: (target_high − price) / (price − target_low). Measures the SPAN of the scenario triad, ignoring how likely each tail is. >2.0× attractive; <1.0× skewed downside.";
        return (
          <span
            style={{
              fontSize: "0.72rem",
              color: "var(--muted)",
              fontWeight: 600,
              fontFamily: "var(--mono, ui-monospace, monospace)",
              padding: "3px 9px",
              background: "rgba(255,255,255,0.04)",
              borderRadius: 4,
            }}
            title={title}
          >
            {label.replace("路", "·")} {value.toFixed(1)}×
          </span>
        );
      })()}

      {/* 2026-05-15 IA redesign — bear/base/bull scenario chips removed
          from this band. The new Scenarios tab walkthrough below renders
          the three scenarios as expandable cards with full context
          (catalyst, assumptions, supporting cases, method prices). The
          mini chips here were a redundant headline-of-the-headline that
          duplicated the walkthrough's card headers. Keeping the band
          focused on the single verdict line keeps the verdict-at-a-glance
          rhythm without making the user squint at two parallel scenario
          renderings. */}
    </div>
  );
}

function LabeledPrice({
  label,
  price,
  upsidePct,
  upsideColor,
}: {
  label: string;
  price: string;
  upsidePct: number | null;
  upsideColor: string;
}) {
  return (
    <span style={{ display: "inline-flex", alignItems: "baseline", gap: 6 }}>
      <span
        style={{
          fontSize: "0.6rem",
          fontWeight: 700,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
        }}
      >
        {label}
      </span>
      <span
        style={{
          fontSize: "0.94rem",
          fontWeight: 700,
          color: "var(--text)",
          fontFamily: "var(--mono, ui-monospace, monospace)",
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {price}
      </span>
      {typeof upsidePct === "number" && Number.isFinite(upsidePct) && (
        <span
          style={{
            fontSize: "0.78rem",
            fontWeight: 700,
            color: upsideColor,
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {upsidePct >= 0 ? "+" : ""}
          {upsidePct.toFixed(0)}%
        </span>
      )}
    </span>
  );
}

// 2026-05-15 — ScenarioChip + pctVs removed (scenario chip strip
// retired by the IA redesign; the new Scenarios tab walkthrough owns
// the bull/base/bear renderings now).
