"use client";

/**
 * ViewRibbon — Phase 7.38 compact verdict surface.
 *
 * Replaces ViewPanel as the PRIMARY verdict slot in the hero. Phase
 * 7.38 inverts the visual hierarchy so the scenario range (TargetStrip
 * + chart scenarioBands) is dominant and the directional call +
 * target sit in a narrow horizontal strip below. This reinforces the
 * Phase 7.36 framing ("research, not predictions") — the point
 * estimate is still on-screen but no longer the headline visual.
 *
 * Layout (left-to-right, single row):
 *   [POSITIVE pill]  [conviction bar]  ·  Target $X  (+12% upside)  ·  [methodology pill]
 *
 * Clicking the ribbon opens a popover with the full old ViewPanel
 * breakdown (gauge, methodology tooltip, etc.) so depth isn't lost.
 */

import React, { useState } from "react";
import { ViewGauge } from "./ViewGauge";
import { JargonTerm } from "../shared/JargonTerm";

export type ViewRibbonProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  conviction?: number | null;
  baseTargetPrice?: number | null;
  upsidePct?: number | null;
  targetIsProbWeighted?: boolean;
  triadSource?: string | null;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "POSITIVE" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "NEGATIVE" };
  return { color: "var(--tone-warn, #fbbf24)", label: "NEUTRAL" };
}

function targetLabel(targetIsProbWeighted?: boolean, triadSource?: string | null): string {
  if (!targetIsProbWeighted) return "DCF base";
  if (triadSource === "blended_multi_method") return "multi-method";
  if (triadSource === "segment_weighted") return "segment SOTP";
  if (triadSource === "aggregate_dcf") return "DCF";
  if (triadSource === "forward_pe_only") return "forward P/E";
  return "blended";
}

function targetTooltip(targetIsProbWeighted?: boolean, triadSource?: string | null): string {
  if (!targetIsProbWeighted) {
    return "DCF base-case target. Post-Phase 7.2 runs will show a probability-weighted expected price instead.";
  }
  if (triadSource === "blended_multi_method") {
    return "Blended multi-method target: probability-weighted blend of DCF + Forward P/E + consensus + peer regression. Bull/bear scaled from the DCF scenarios' dispersion ratio.";
  }
  if (triadSource === "segment_weighted") {
    return "Segment-weighted sum-of-parts: bull/base/bear projected per business segment with per-segment revenue + margin, then probability-weighted.";
  }
  if (triadSource === "aggregate_dcf") {
    return "Aggregate single-company DCF (bull/base/bear), then probability-weighted. Fallback when neither blended nor segment data are available.";
  }
  if (triadSource === "forward_pe_only") {
    return "Forward P/E anchor (banks / REITs / insurance — traditional DCF doesn't apply). Base = consensus NTM EPS × sector median P/E.";
  }
  return "Probability-weighted expected price: bull × p_bull + base × p_base + bear × p_bear.";
}

export function ViewRibbon(props: ViewRibbonProps) {
  const {
    view,
    conviction,
    baseTargetPrice,
    upsidePct,
    targetIsProbWeighted,
    triadSource,
  } = props;

  const [popoverOpen, setPopoverOpen] = useState(false);
  const tone = viewTone(view);
  const label = targetLabel(targetIsProbWeighted, triadSource);
  const tooltip = targetTooltip(targetIsProbWeighted, triadSource);

  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const upsideColor = !hasUpside
    ? "var(--muted)"
    : upsidePct! >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";

  return (
    <div style={{ position: "relative" }}>
      <button
        type="button"
        onClick={() => setPopoverOpen((v) => !v)}
        aria-expanded={popoverOpen}
        aria-label="Open research view details"
        style={{
          display: "flex",
          alignItems: "center",
          gap: 14,
          width: "100%",
          padding: "10px 14px",
          background: "var(--card, #15171a)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          cursor: "pointer",
          color: "inherit",
          fontFamily: "inherit",
          textAlign: "left",
          flexWrap: "wrap",
        }}
      >
        {/* View badge */}
        <span
          style={{
            display: "inline-flex",
            padding: "3px 10px",
            borderRadius: 5,
            background: `${tone.color}18`,
            border: `1px solid ${tone.color}50`,
            color: tone.color,
            fontSize: "0.7rem",
            fontWeight: 800,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            flexShrink: 0,
          }}
        >
          {tone.label}
        </span>

        {/* Conviction bar (narrow) */}
        {typeof conviction === "number" && conviction > 0 && (
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
            <ViewGauge view={view} conviction={conviction} variant="bar" size={100} />
          </span>
        )}

        {/* Target + upside */}
        <span style={{ display: "inline-flex", alignItems: "baseline", gap: 8, flex: 1, minWidth: 120 }}>
          <span
            style={{
              fontSize: "0.6rem",
              fontWeight: 700,
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
            }}
          >
            Target
          </span>
          <span
            style={{
              fontSize: "1.05rem",
              fontWeight: 700,
              color: "var(--text)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {typeof baseTargetPrice === "number" ? `$${baseTargetPrice.toFixed(2)}` : "—"}
          </span>
          {hasUpside && (
            <span
              style={{
                fontSize: "0.82rem",
                fontWeight: 700,
                color: upsideColor,
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {upsidePct! >= 0 ? "+" : ""}
              {upsidePct!.toFixed(1)}%
            </span>
          )}
        </span>

        {/* Methodology chip (click-stop so tooltip hover doesn't toggle popover) */}
        <span
          title={tooltip}
          onClick={(e) => e.stopPropagation()}
          style={{
            fontSize: "0.7rem",
            fontWeight: 500,
            color: "var(--muted)",
            padding: "2px 8px",
            borderRadius: 4,
            background: "var(--card2, rgba(255,255,255,0.03))",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            flexShrink: 0,
          }}
        >
          <JargonTerm term={label} />
        </span>

        {/* Caret indicating more detail available */}
        <span aria-hidden="true" style={{ color: "var(--muted)", fontSize: "0.7rem", flexShrink: 0 }}>
          {popoverOpen ? "▲" : "▼"}
        </span>
      </button>

      {popoverOpen && (
        <div
          role="dialog"
          aria-label="Research view methodology"
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            left: 0,
            right: 0,
            zIndex: 20,
            padding: "14px 16px",
            background: "var(--card, #15171a)",
            border: "1px solid var(--border, rgba(255,255,255,0.14))",
            borderRadius: 10,
            boxShadow: "0 8px 24px rgba(0,0,0,0.4)",
            fontSize: "0.78rem",
            color: "var(--text)",
            lineHeight: 1.6,
          }}
        >
          <div style={{ fontSize: "0.6rem", fontWeight: 800, color: "var(--muted)", letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 6 }}>
            How this research view was built
          </div>
          <p style={{ margin: 0 }}>{tooltip}</p>
          <p style={{ margin: "8px 0 0", color: "var(--muted)", fontSize: "0.72rem" }}>
            This is research, not a prediction. The view holds while the conditions listed in the Thesis tab hold.
          </p>
        </div>
      )}
    </div>
  );
}
