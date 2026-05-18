"use client";

/**
 * ThesisDecisionBand — Phase O1.
 *
 * Single horizontal strip at the top of the bottom-of-tab Thesis section
 * surfacing the decision-summary numbers as a TL;DR before the prose.
 * Mirrors what ViewRibbon shows up top, but anchored to the Thesis
 * section so a mid-scroll reader doesn't have to jump back to the hero.
 *
 *   [POSITIVE]  Expected $440.85 · +67%      Bear $321 (-22%)
 *                                            Base $420 (+59%)
 *   R/R 2.4×                                 Bull $602 (+128%)
 *
 * Renders nothing when none of the source fields are populated
 * (graceful absence on legacy rows / ETFs).
 */

import React from "react";

export type ThesisDecisionBandProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  expectedPrice?: number | null;
  upsidePct?: number | null;
  currentPrice?: number | null;
  bearPrice?: number | null;
  basePrice?: number | null;
  bullPrice?: number | null;
  /** R/R ratio when present in checklist_json. */
  riskRewardRatio?: number | null;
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

function pctVs(v: number, current: number): { text: string; color: string } {
  if (!Number.isFinite(current) || current <= 0)
    return { text: "—", color: "var(--muted)" };
  const pct = ((v - current) / current) * 100;
  const sign = pct >= 0 ? "+" : "";
  const color =
    pct >= 0 ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)";
  return { text: `${sign}${pct.toFixed(0)}%`, color };
}

export function ThesisDecisionBand(props: ThesisDecisionBandProps) {
  const tone = viewTone(props.view);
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
  const showAny = expectedStr || showBear || showBase || showBull;
  if (!showAny) return null;

  return (
    <div
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 14,
        padding: "12px 14px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `3px solid ${tone.color}`,
        borderRadius: 10,
        marginBottom: 14,
      }}
    >
      {/* View pill */}
      <span
        style={{
          padding: "3px 10px",
          fontSize: "0.66rem",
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

      {/* Expected target */}
      {expectedStr && (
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
            Expected
          </span>
          <span
            style={{
              fontSize: "0.92rem",
              fontWeight: 700,
              color: "var(--text)",
              fontFamily: "var(--mono, ui-monospace, monospace)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {expectedStr}
          </span>
          {hasUpside && (
            <span
              style={{
                fontSize: "0.78rem",
                fontWeight: 700,
                color: upsideColor,
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {props.upsidePct! >= 0 ? "+" : ""}
              {props.upsidePct!.toFixed(0)}%
            </span>
          )}
        </span>
      )}

      {/* R/R */}
      {typeof props.riskRewardRatio === "number" &&
        Number.isFinite(props.riskRewardRatio) &&
        props.riskRewardRatio > 0 && (
          <span
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              fontWeight: 600,
              fontFamily: "var(--mono, ui-monospace, monospace)",
              padding: "2px 8px",
              background: "rgba(255,255,255,0.04)",
              borderRadius: 4,
            }}
            title="Risk-reward ratio: (target_high − price) / (price − target_low). >2.0× attractive; <1.0× skewed downside."
          >
            R/R {props.riskRewardRatio.toFixed(1)}×
          </span>
        )}

      {/* Spacer */}
      <span style={{ flex: 1 }} />

      {/* Bear / Base / Bull triplet */}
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
    </div>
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
