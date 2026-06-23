"use client";

/**
 * TornadoChart — Phase 6.1b sensitivity analysis visualization.
 *
 * Horizontal bar chart: one row per assumption, bar span from
 * `price_down` to `price_up`, centered on `baseline_price`. Red on
 * downside half, green on upside half. Sort descending by |span|.
 */

import React from "react";
import type { SensitivityAnalysis, SensitivityVariable } from "@/lib/symbolTypes";
import { SectionHeader } from "./ScenarioBars";
import { DataGapBand } from "./DataGapBand";
import { useIsMobile } from "@/lib/useIsMobile";

export type TornadoChartProps = {
  sensitivity?: SensitivityAnalysis | null;
  onBarClick?: (assumption: string) => void;
  /** Phase 7.5 modeling_frame from scenario_detail. Used to detect when the
   *  Lead Analyst zeroed DCF in `valuation_method_weights` (e.g. AI-optionality
   *  semis where DCF terminal value isn't diagnostic). When DCF is excluded
   *  from the blend, the tornado tool correctly suppresses itself — the
   *  data-gap message should explain that's a methodology choice, not a bug. */
  modelingFrame?: {
    valuation_method_weights?: Record<string, number> | null;
    method_limits?: { method?: string; why?: string }[] | null;
  } | null;
  /** True when the symbol has a populated narrative_sensitivity payload — the
   *  business-specific driver tornado below this card still gives the user
   *  actionable sensitivity even when the DCF tornado is suppressed. */
  hasNarrativeDrivers?: boolean;
};

function fmtSignedDollar(v: number): string {
  if (!Number.isFinite(v)) return "—";
  const abs = Math.abs(v);
  const sign = v >= 0 ? "+" : "−";
  if (abs >= 1000) return `${sign}$${(abs / 1000).toFixed(1)}k`;
  if (abs >= 100) return `${sign}$${abs.toFixed(0)}`;
  return `${sign}$${abs.toFixed(1)}`;
}

const LABEL_MAP: Record<string, string> = {
  base_growth: "Revenue growth",
  margin_y5: "Year-5 margin",
  terminal_growth: "Terminal growth",
  exit_multiple: "Exit multiple",
  wacc: "WACC",
  wacc_risk_premium_bps: "WACC risk premium",
};

export function TornadoChart({
  sensitivity,
  modelingFrame,
  hasNarrativeDrivers,
  onBarClick,
}: TornadoChartProps) {
  const isMobile = useIsMobile();
  if (!sensitivity?.ranked || sensitivity.ranked.length === 0) {
    // When the analyst deliberately zeroed DCF in the blend, the tornado
    // tool suppresses itself — the message below should reflect that
    // methodology choice instead of reading like a pipeline failure.
    const dcfWeight = modelingFrame?.valuation_method_weights?.dcf;
    const dcfExcluded = typeof dcfWeight === "number" && dcfWeight < 0.05;
    const dcfRationale =
      modelingFrame?.method_limits?.find((l) => l?.method === "dcf")?.why ?? null;

    let gap: string;
    if (dcfExcluded) {
      gap = `Lead Analyst excluded DCF from the valuation blend (weight ${(
        dcfWeight! * 100
      ).toFixed(0)}%). Tornado analysis shocks DCF inputs ±10%, so it's only meaningful when DCF carries weight in the blend.`;
      if (dcfRationale) gap += ` Analyst rationale: "${dcfRationale}"`;
      if (hasNarrativeDrivers) {
        gap += " See Scenario sensitivity drivers below for the business-specific levers that move the target.";
      }
    } else {
      gap =
        "Tornado tool didn't run on this row. The agent skipped run_tornado_analysis (it's an optional Step 3b tool, fired when bull-bear spread > 40% of price). Re-analysis will pick this up if the spread widens.";
    }

    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Tornado sensitivity" hint="Which assumption moves the target most" />
        <DataGapBand
          title="Tornado sensitivity"
          explains="Ranks how much the price target would change if each assumption (growth, margin, WACC, exit multiple) shifted ±10%. Readers instantly see whether the model is most exposed to growth risk vs margin risk vs discount-rate risk."
          gap={gap}
        />
      </div>
    );
  }

  const baseline = sensitivity.baseline_price || 0;
  // Phase 7.24/Bug 6 — display-time safety clamp. Rows persisted before
  // the backend cap landed (or rows where the tornado wasn't suppressed
  // despite a zeroed DCF) can carry ±6600% style explosions. Cap every
  // per-assumption delta AND the derived span at ±500% for display only.
  // The raw stored value is preserved in the tooltip so ops can still
  // diagnose the underlying degeneracy.
  const DISPLAY_CAP_PCT = 500;
  const clampDelta = (v: unknown): number => {
    if (typeof v !== "number" || !Number.isFinite(v)) return 0;
    if (v > DISPLAY_CAP_PCT) return DISPLAY_CAP_PCT;
    if (v < -DISPLAY_CAP_PCT) return -DISPLAY_CAP_PCT;
    return v;
  };
  // Sort by |span_pct| descending — most sensitive on top
  const rows = [...sensitivity.ranked]
    .filter((r): r is SensitivityVariable => !!r && typeof r.span_pct === "number")
    .map((r) => {
      const du = clampDelta(r.delta_up_pct);
      const dd = clampDelta(r.delta_down_pct);
      const rawSpan = typeof r.span_pct === "number" ? r.span_pct : 0;
      const clampedSpan = Math.min(rawSpan, 2 * DISPLAY_CAP_PCT);
      const wasClamped =
        du !== r.delta_up_pct || dd !== r.delta_down_pct || clampedSpan !== rawSpan;
      return {
        ...r,
        delta_up_pct: du,
        delta_down_pct: dd,
        span_pct: clampedSpan,
        _display_clamped: wasClamped,
        _raw_span_pct: rawSpan,
      };
    })
    .sort((a, b) => Math.abs(b.span_pct) - Math.abs(a.span_pct));

  if (rows.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Tornado sensitivity" />
        <DataGapBand
          title="Tornado sensitivity"
          explains="Ranks how much the price target would change if each assumption (growth, margin, WACC, exit multiple) shifted ±10%."
          gap="Sensitivity object present but no variables ranked — usually means every assumption tied for zero sensitivity. Re-run the tornado tool with a wider shock band."
        />
      </div>
    );
  }

  const maxAbs = Math.max(
    ...rows.map((r) => Math.max(Math.abs(r.delta_up_pct), Math.abs(r.delta_down_pct))),
  );
  const scale = maxAbs > 0 ? 100 / maxAbs : 1; // normalize widths to %

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Tornado sensitivity"
        hint={
          sensitivity.shock_pct
            ? `±${(sensitivity.shock_pct * 100).toFixed(0)}% shock to each input`
            : undefined
        }
      />
      <div
        style={{
          padding: isMobile ? "10px 12px" : "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: isMobile ? 4 : 8,
        }}
      >
        {rows.map((row, i) => {
          const label = LABEL_MAP[row.assumption] || row.assumption.replace(/_/g, " ");
          const isTop = sensitivity.top_sensitivity === row.assumption;
          const downWidth = Math.abs(row.delta_down_pct) * scale;
          const upWidth = Math.abs(row.delta_up_pct) * scale;
          const hasBaseline = baseline > 0;
          const downDollar = hasBaseline ? (baseline * row.delta_down_pct) / 100 : null;
          const upDollar = hasBaseline ? (baseline * row.delta_up_pct) / 100 : null;
          return (
            <div
              key={i}
              onClick={() => onBarClick?.(row.assumption)}
              style={{
                display: "grid",
                gridTemplateColumns: isMobile ? "82px 1fr 70px" : "140px 1fr 110px",
                gap: isMobile ? 6 : 10,
                alignItems: "center",
                padding: isMobile ? "4px 6px" : "6px 8px",
                borderRadius: 6,
                cursor: onBarClick ? "pointer" : undefined,
                background: isTop ? "rgba(26,143,212,0.08)" : "transparent",
                border: isTop
                  ? "1px solid rgba(26,143,212,0.3)"
                  : "1px solid transparent",
              }}
            >
              <div
                style={{
                  fontSize: isMobile ? "0.66rem" : "0.74rem",
                  fontWeight: isTop ? 700 : 500,
                  color: "var(--text)",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                  textTransform: "capitalize",
                }}
                title={row.assumption}
              >
                {label}
              </div>
              <div
                style={{
                  position: "relative",
                  height: isMobile ? 16 : 20,
                  display: "flex",
                  justifyContent: "center",
                }}
              >
                {/* Center line (baseline) */}
                <div
                  style={{
                    position: "absolute",
                    top: 0,
                    bottom: 0,
                    left: "50%",
                    width: 1,
                    background: "var(--border, rgba(255,255,255,0.2))",
                  }}
                />
                {/* Down (red) bar — grows left */}
                <div
                  style={{
                    position: "absolute",
                    right: "50%",
                    top: 3,
                    bottom: 3,
                    width: `${downWidth / 2}%`,
                    background:
                      row.delta_down_pct < 0
                        ? "var(--tone-bad, #f87171)"
                        : "var(--tone-good, #4ade80)",
                    opacity: 0.75,
                    borderRadius: 2,
                  }}
                />
                {/* Up (green) bar — grows right */}
                <div
                  style={{
                    position: "absolute",
                    left: "50%",
                    top: 3,
                    bottom: 3,
                    width: `${upWidth / 2}%`,
                    background:
                      row.delta_up_pct > 0
                        ? "var(--tone-good, #4ade80)"
                        : "var(--tone-bad, #f87171)",
                    opacity: 0.75,
                    borderRadius: 2,
                  }}
                />
              </div>
              <div
                style={{
                  fontSize: isMobile ? "0.62rem" : "0.7rem",
                  textAlign: "right",
                  fontVariantNumeric: "tabular-nums",
                  fontFamily: "var(--mono, ui-monospace, monospace)",
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "flex-end",
                  gap: 1,
                  lineHeight: 1.2,
                }}
                title={
                  (row as any)._display_clamped
                    ? `Clamped for display — raw span ±${((row as any)._raw_span_pct / 2).toFixed(0)}% (DCF degenerate for this symbol)`
                    : `down ${row.delta_down_pct.toFixed(1)}% · up ${row.delta_up_pct.toFixed(1)}%`
                }
              >
                {hasBaseline && upDollar != null && downDollar != null && !(row as any)._display_clamped ? (
                  <>
                    <span className="rd-num" style={{ color: upDollar >= 0 ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)" }}>
                      {fmtSignedDollar(upDollar)}
                    </span>
                    <span className="rd-num" style={{ color: downDollar < 0 ? "var(--tone-bad, #f87171)" : "var(--tone-good, #4ade80)" }}>
                      {fmtSignedDollar(downDollar)}
                    </span>
                  </>
                ) : (
                  <span className="rd-num" style={{ color: (row as any)._display_clamped ? "var(--tone-warn, #fbbf24)" : "var(--muted)" }}>
                    ±{(row.span_pct / 2).toFixed(0)}%
                    {(row as any)._display_clamped ? "*" : ""}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
      {(() => {
        // Phase 7.24/Bug 6 follow-up — the interpretation string is baked at
        // write time and carries the pre-clamp numbers (e.g. "compound
        // confidence band of ±6600%"). If any row was display-clamped, or
        // the raw interpretation text itself contains a >300% figure, swap
        // the stored prose for a truthful replacement that matches what
        // the bars actually show.
        const anyClamped = rows.some((r) => (r as any)._display_clamped);
        const interp = sensitivity.interpretation || "";
        const interpHasExtreme = /±\s*(?:[3-9]\d{2}|\d{4,})(?:\.\d+)?%/.test(interp);
        if (anyClamped || interpHasExtreme) {
          return (
            <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
              Sensitivity through the DCF was extreme for this symbol (baseline
              near zero or a method-weight mismatch). Values capped at ±500% —
              treat the bar widths as ordinal, not as a calibrated range.
            </div>
          );
        }
        return interp ? (
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
            {interp}
          </div>
        ) : null;
      })()}
      {sensitivity.source === "deterministic_fallback" && (
        <div style={{ fontSize: "0.64rem", color: "var(--muted)", opacity: 0.7, fontStyle: "italic" }}>
          Computed post-run by shocking each input ±10% through the DCF.
        </div>
      )}
    </div>
  );
}
