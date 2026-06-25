"use client";

/**
 * MethodologyFrame — 2026-05-15 IA-redesign follow-up.
 *
 * Surfaces `scenario_detail.modeling_frame` as a top-of-page block on
 * the Valuation tab. Carries the LA's per-symbol framing logic that
 * the IA redesign accidentally hid:
 *
 *   • business_model classification (e.g. "ai_infrastructure_platform")
 *   • business_model gloss (plain-English summary of what that frame
 *     implies for valuation)
 *   • modeling_rationale (why this frame for THIS symbol)
 *   • primary_value_drivers (pills)
 *   • valuation_method_weights (segmented horizontal bar)
 *   • method_limits (flagged methods + per-method "why" notes)
 *
 * Content was previously inside `ScenarioAnalysisPanel.FrameHeader`,
 * which became unmounted when the IA redesign retired the panel. This
 * component restores it as a top-level section on Valuation & Quality.
 *
 * For a one-line summary version (used on the Thesis tab), see
 * `MethodologySummary.tsx` — same data, much shorter render.
 */

import React from "react";
import type { ModelingFrame } from "@/lib/symbolTypes";
import { prettifyEnum, businessModelGloss } from "../shared/labelFormat";
// Shared method-bar vocabulary (colors + flagged hatch + pretty labels) —
// also consumed by the editable canvas MethodWeightBar so the two surfaces
// never drift. (Interactive Valuation Phase 1.)
import { methodBarColor, methodFlaggedFill, prettyMethod } from "./methodStyle";

export type MethodologyFrameProps = {
  frame?: ModelingFrame | null;
  /** Optional descriptive line for the "Approach" sub-section. Pulls
   *  from `checklist.canonical_targets.source` description (e.g.
   *  "Blended multi-method" / "Aggregate DCF fallback") so the
   *  Methodology section surfaces what the ribbon popover used to
   *  carry. */
  approachDescription?: string | null;
  /** When provided, renders an "Adjust →" affordance on the read-only
   *  Method weights bar (Interactive Valuation Phase 1). The consumer
   *  (board ValuationTab) toggles an inline editable MethodWeightBar. */
  onAdjustWeights?: () => void;
  /** Reflects whether the inline editor is currently open (toggles the
   *  affordance label between "Adjust →" and "Hide"). */
  adjusting?: boolean;
  /** Omit the read-only "Method weights" segmented bar entirely. Used by the
   *  Idea Lab, where the editable "Method weights — drag the blend" control
   *  renders the same weights just below, so the read-only bar is redundant.
   *  Default false → the Brief/Quality usages render the bar unchanged. */
  hideWeights?: boolean;
};

export function MethodologyFrame({ frame, approachDescription, onAdjustWeights, adjusting, hideWeights }: MethodologyFrameProps) {
  if (!frame) return null;
  const weights = frame.valuation_method_weights || {};
  const weightEntries = Object.entries(weights).filter(
    ([, v]) => typeof v === "number" && (v as number) > 0,
  );
  weightEntries.sort((a, b) => (b[1] as number) - (a[1] as number));
  const limits = frame.method_limits || [];
  const drivers = frame.primary_value_drivers || [];
  const gloss = frame.business_model ? businessModelGloss(frame.business_model) : null;

  const hasAny =
    !!frame.business_model ||
    !!frame.modeling_rationale ||
    drivers.length > 0 ||
    weightEntries.length > 0 ||
    limits.length > 0 ||
    !!approachDescription;
  if (!hasAny) return null;

  return (
    <div
      style={{
        padding: "16px 18px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 16,
      }}
    >
      {/* Hero — business model classification + gloss */}
      {frame.business_model && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <FrameLabel>Modeling frame</FrameLabel>
          <div
            style={{
              fontSize: "1.05rem",
              fontWeight: 700,
              color: "var(--text)",
              lineHeight: 1.25,
            }}
          >
            {prettifyEnum(frame.business_model)}
          </div>
          {gloss && (
            <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
              {gloss}
            </div>
          )}
        </div>
      )}

      {/* Approach — pulled from checklist.canonical_targets.source */}
      {approachDescription && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            paddingTop: 12,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
          }}
        >
          <FrameLabel>Approach</FrameLabel>
          <div style={{ fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.55 }}>
            {approachDescription}
          </div>
        </div>
      )}

      {/* Why this frame — modeling_rationale */}
      {frame.modeling_rationale && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            paddingTop: 12,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
          }}
        >
          <FrameLabel>Why this frame · per-symbol logic</FrameLabel>
          <div
            style={{
              fontSize: "0.8rem",
              color: "var(--text)",
              lineHeight: 1.55,
              padding: "10px 12px",
              background: "var(--bg-inset)",
              borderLeft: "2px solid var(--border, rgba(255,255,255,0.15))",
              borderRadius: "0 6px 6px 0",
            }}
          >
            {frame.modeling_rationale}
          </div>
        </div>
      )}

      {/* Primary drivers */}
      {drivers.length > 0 && (
        <div>
          <FrameLabel>Primary drivers</FrameLabel>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 6 }}>
            {drivers.map((d) => (
              <span
                key={d}
                style={{
                  display: "inline-block",
                  padding: "4px 10px",
                  fontSize: "0.72rem",
                  color: "var(--text)",
                  background: "var(--bg-inset)",
                  border: "1px solid var(--border, rgba(255,255,255,0.1))",
                  borderRadius: 999,
                  lineHeight: 1.3,
                  whiteSpace: "nowrap",
                }}
              >
                {prettifyEnum(d)}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Method weights — segmented bar */}
      {!hideWeights && weightEntries.length > 0 && (
        <div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <FrameLabel>Method weights</FrameLabel>
            {onAdjustWeights && (
              <button
                type="button"
                onClick={onAdjustWeights}
                title="Adjust the method weights and see the blended fair value reprice live"
                style={{
                  fontSize: "0.64rem",
                  fontWeight: 600,
                  color: "var(--text-2, var(--muted))",
                  background: "transparent",
                  border: "1px solid var(--border)",
                  borderRadius: 5,
                  padding: "2px 8px",
                  cursor: "pointer",
                  fontFamily: "inherit",
                  whiteSpace: "nowrap",
                }}
              >
                {adjusting ? "Hide" : "Adjust →"}
              </button>
            )}
          </div>
          {/* Read-only weights bar — hidden while adjusting, since the editable
              MethodWeightBar renders the same weights below (show once). */}
          {!adjusting && (
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              width: "100%",
              minHeight: 30,
              borderRadius: 6,
              overflow: "hidden",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
              background: "var(--bg-inset)",
              marginTop: 6,
            }}
          >
            {weightEntries.map(([k, v]) => {
              const pct = (v as number) * 100;
              const isFlagged = limits.some(
                (l) => (l.method || "").toLowerCase() === k.toLowerCase(),
              );
              const bg = isFlagged ? methodFlaggedFill(k) : methodBarColor(k);
              return (
                <div
                  key={k}
                  title={
                    isFlagged
                      ? `${prettyMethod(k)} ${pct.toFixed(0)}% — flagged in method_limits`
                      : `${prettyMethod(k)} ${pct.toFixed(0)}%`
                  }
                  style={{
                    flexGrow: pct,
                    flexBasis: 0,
                    minWidth: 80,
                    height: 30,
                    background: bg,
                    borderRight: "1px solid var(--border)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 6,
                    padding: "0 8px",
                    fontSize: "0.7rem",
                    fontWeight: 600,
                    color: isFlagged ? "var(--muted)" : "var(--text)",
                    textDecoration: isFlagged ? "line-through" : "none",
                    whiteSpace: "nowrap",
                    boxSizing: "border-box",
                  }}
                >
                  <span>{prettyMethod(k)}</span>
                  <span
                    className="rd-num"
                    style={{
                      fontVariantNumeric: "tabular-nums",
                      color: "var(--muted)",
                      fontSize: "0.66rem",
                      fontWeight: 700,
                    }}
                  >
                    {Math.round(pct)}%
                  </span>
                </div>
              );
            })}
          </div>
          )}
        </div>
      )}

      {/* Method limits — per-method warning rows */}
      {limits.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {limits.map((l, i) => (
            <div
              key={i}
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
                fontSize: "0.74rem",
                color: "var(--muted)",
                lineHeight: 1.4,
              }}
            >
              <span
                style={{
                  flex: "0 0 auto",
                  padding: "2px 8px",
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  color: "var(--tone-bad, #f87171)",
                  background: "rgba(248,113,113,0.08)",
                  border: "1px solid rgba(248,113,113,0.25)",
                  borderRadius: 4,
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  whiteSpace: "nowrap",
                }}
              >
                {prettyMethod(l.method || "")} flagged
              </span>
              {l.why && (
                <span style={{ color: "var(--muted)", lineHeight: 1.5 }}>{l.why}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function FrameLabel({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="rd-sechead"
      style={{
        fontSize: "0.6rem",
        fontWeight: 700,
        color: "var(--muted)",
        textTransform: "uppercase",
        letterSpacing: "0.08em",
      }}
    >
      {children}
    </div>
  );
}
