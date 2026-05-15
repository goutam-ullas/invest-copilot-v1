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

const METHOD_BAR_COLORS: Record<string, string> = {
  dcf: "rgba(26, 143, 212, 0.55)",
  forward_pe: "rgba(74, 222, 128, 0.5)",
  peer: "rgba(251, 191, 36, 0.5)",
  consensus_pt: "rgba(168, 139, 250, 0.5)",
  consensus: "rgba(168, 139, 250, 0.5)",
  peg: "rgba(156, 163, 175, 0.45)",
};

function methodBarColor(k: string): string {
  return METHOD_BAR_COLORS[k.toLowerCase()] || "rgba(156, 163, 175, 0.4)";
}

function prettyMethod(m: string): string {
  const k = String(m || "").toLowerCase();
  if (k === "dcf") return "DCF";
  if (k === "forward_pe") return "Fwd P/E";
  if (k === "peer") return "Peer";
  if (k === "consensus") return "Cons EPS";
  if (k === "consensus_pt") return "Cons PT";
  if (k === "peg") return "PEG";
  return m;
}

export type MethodologyFrameProps = {
  frame?: ModelingFrame | null;
  /** Optional descriptive line for the "Approach" sub-section. Pulls
   *  from `checklist.canonical_targets.source` description (e.g.
   *  "Blended multi-method" / "Aggregate DCF fallback") so the
   *  Methodology section surfaces what the ribbon popover used to
   *  carry. */
  approachDescription?: string | null;
};

export function MethodologyFrame({ frame, approachDescription }: MethodologyFrameProps) {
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
              background: "rgba(255,255,255,0.025)",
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
                  background: "rgba(255,255,255,0.04)",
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
      {weightEntries.length > 0 && (
        <div>
          <FrameLabel>Method weights</FrameLabel>
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              width: "100%",
              minHeight: 30,
              borderRadius: 6,
              overflow: "hidden",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
              background: "rgba(255,255,255,0.015)",
              marginTop: 6,
            }}
          >
            {weightEntries.map(([k, v]) => {
              const pct = (v as number) * 100;
              const isFlagged = limits.some(
                (l) => (l.method || "").toLowerCase() === k.toLowerCase(),
              );
              const baseColor = methodBarColor(k);
              const bg = isFlagged
                ? `repeating-linear-gradient(45deg, ${baseColor} 0 4px, rgba(255,255,255,0.02) 4px 8px)`
                : baseColor;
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
                    borderRight: "1px solid rgba(255,255,255,0.06)",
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
