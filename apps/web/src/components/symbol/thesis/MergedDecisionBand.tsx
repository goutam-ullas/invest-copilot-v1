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
  /** Risk / reward ratio when present in checklist_json. */
  riskRewardRatio?: number | null;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "POSITIVE" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "NEGATIVE" };
  return { color: "var(--tone-warn, #fbbf24)", label: "NEUTRAL" };
}

function fmtPrice(v: number | null | undefined): string | null {
  if (typeof v !== "number" || !Number.isFinite(v)) return null;
  if (Math.abs(v) >= 100) return `$${v.toFixed(0)}`;
  return `$${v.toFixed(2)}`;
}

function pctVs(v: number, current: number): { text: string; color: string } {
  if (!Number.isFinite(current) || current <= 0)
    return { text: "—", color: "var(--muted)" };
  const pct = ((v - current) / current) * 100;
  const sign = pct >= 0 ? "+" : "";
  const color =
    pct >= 0 ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)";
  return { text: `${sign}${pct.toFixed(0)}%`, color };
}

export function MergedDecisionBand(props: MergedDecisionBandProps) {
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
  const cur = typeof props.currentPrice === "number" ? props.currentPrice : 0;
  const showBear = typeof props.bearPrice === "number" && Number.isFinite(props.bearPrice);
  const showBase = typeof props.basePrice === "number" && Number.isFinite(props.basePrice);
  const showBull = typeof props.bullPrice === "number" && Number.isFinite(props.bullPrice);
  const showConviction =
    typeof props.conviction === "number" && Number.isFinite(props.conviction);

  // If literally no fields are populated, render nothing (graceful
  // absence on legacy rows / ETFs without any decision data).
  const anyContent =
    targetStr || expectedStr || showBear || showBase || showBull || showConviction;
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
        gap: 18,
        padding: "14px 16px",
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

      {/* Headline target — suppressed when equal to expected (avoids
          two identical $X chips next to each other). */}
      {showTarget && (
        <LabeledPrice
          label="Target"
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

      {/* R/R */}
      {typeof props.riskRewardRatio === "number" &&
        Number.isFinite(props.riskRewardRatio) &&
        props.riskRewardRatio > 0 && (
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
            title="Risk-reward ratio: (target_high − price) / (price − target_low). >2.0× attractive; <1.0× skewed downside."
          >
            R/R {props.riskRewardRatio.toFixed(1)}×
          </span>
        )}

      {/* Spacer pushes scenario stack to the right edge */}
      <span style={{ flex: 1 }} />

      {/* Bear / Base / Bull triplet */}
      {(showBear || showBase || showBull) && (
        <div
          style={{
            display: "inline-flex",
            gap: 8,
            alignItems: "center",
            flexWrap: "wrap",
          }}
        >
          {showBear && (
            <ScenarioChip
              label="Bear"
              price={props.bearPrice!}
              current={cur}
              color="var(--tone-bad, #f87171)"
            />
          )}
          {showBase && (
            <ScenarioChip
              label="Base"
              price={props.basePrice!}
              current={cur}
              color="var(--tone-warn, #fbbf24)"
            />
          )}
          {showBull && (
            <ScenarioChip
              label="Bull"
              price={props.bullPrice!}
              current={cur}
              color="var(--tone-good, #4ade80)"
            />
          )}
        </div>
      )}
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

function ScenarioChip({
  label,
  price,
  current,
  color,
}: {
  label: string;
  price: number;
  current: number;
  color: string;
}) {
  const dPct = current > 0 ? pctVs(price, current) : { text: "", color: "var(--muted)" };
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "baseline",
        gap: 4,
        padding: "3px 9px",
        background: `${color}10`,
        border: `1px solid ${color}30`,
        borderRadius: 6,
        fontSize: "0.74rem",
      }}
    >
      <span
        style={{
          fontSize: "0.6rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color,
        }}
      >
        {label}
      </span>
      <span
        style={{
          fontFamily: "var(--mono, ui-monospace, monospace)",
          fontVariantNumeric: "tabular-nums",
          fontWeight: 700,
          color: "var(--text)",
        }}
      >
        ${price.toFixed(0)}
      </span>
      {dPct.text && (
        <span
          style={{
            fontSize: "0.68rem",
            fontVariantNumeric: "tabular-nums",
            color: dPct.color,
            fontWeight: 600,
          }}
        >
          {dPct.text}
        </span>
      )}
    </span>
  );
}
