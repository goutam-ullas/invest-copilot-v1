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
  /** Phase M2 — modeling_frame.valuation_method_weights for the segmented
   *  weights bar in the popover. Null/empty hides the sub-section. */
  methodWeights?: Record<string, number> | null;
  /** Phase M2 — modeling_frame.method_limits to flag methods with hatched
   *  fill on the weights bar. */
  methodLimits?: Array<{ method?: string | null; why?: string | null }> | null;
  /** Phase M2 — per-scenario blended prices for the probability-weighted
   *  blend table in the popover. */
  scenarioBlendedPrices?: {
    bear?: number | null;
    base?: number | null;
    bull?: number | null;
  } | null;
  /** Phase M2 — scenario probability weights for the blend table. */
  scenarioProbs?: {
    bear?: number | null;
    base?: number | null;
    bull?: number | null;
  } | null;
  /** Phase M2 — server-computed expected_price; rendered as the total of
   *  the blend table (don't recompute client-side). */
  expectedPrice?: number | null;
  /** Phase V1 — next-catalyst chip merged into the ribbon strip
   *  (replacing the standalone NextCatalystChip row below the ribbon).
   *  Days until the next catalyst from `time_to_catalyst_days` field. */
  timeToCatalystDays?: number | null;
  /** Phase V1 — next catalyst event title (e.g. "Q3 FY26 earnings"). */
  nextCatalystTitle?: string | null;
  /** Phase V1 — click handler that navigates to the Catalysts tab. */
  onCatalystClick?: () => void;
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

// Phase M2 — same per-method tints as the K1 Modeling Frame card. Kept in
// sync intentionally so the bar in the popover reads identically to the
// fuller bar on the Valuation tab.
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
function prettyScenario(s: string): string {
  if (s === "bear") return "Bear";
  if (s === "base") return "Base";
  if (s === "bull") return "Bull";
  return s;
}

export function ViewRibbon(props: ViewRibbonProps) {
  const {
    view,
    conviction,
    baseTargetPrice,
    upsidePct,
    targetIsProbWeighted,
    triadSource,
    methodWeights,
    methodLimits,
    scenarioBlendedPrices,
    scenarioProbs,
    expectedPrice,
    timeToCatalystDays,
    nextCatalystTitle,
    onCatalystClick,
  } = props;

  // Phase V1 — catalyst-chip tone: red < 7d (event imminent), warn 7-30d,
  // muted >30d. Hidden when no catalyst data is present.
  const hasCatalyst =
    typeof timeToCatalystDays === "number" &&
    Number.isFinite(timeToCatalystDays) &&
    timeToCatalystDays >= 0;
  const catalystTone = hasCatalyst
    ? timeToCatalystDays! < 7
      ? "var(--tone-bad, #f87171)"
      : timeToCatalystDays! <= 30
      ? "var(--tone-warn, #fbbf24)"
      : "var(--muted)"
    : "var(--muted)";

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

        {/* Phase V1 — next-catalyst chip merged into the ribbon (was a
            standalone NextCatalystChip row below). Click navigates to
            Catalysts tab without toggling the ribbon popover. */}
        {hasCatalyst && (
          <span
            onClick={(e) => {
              e.stopPropagation();
              if (onCatalystClick) onCatalystClick();
            }}
            title={
              nextCatalystTitle
                ? `Next catalyst in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"} — ${nextCatalystTitle}`
                : `Next catalyst in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"}`
            }
            style={{
              display: "inline-flex",
              alignItems: "baseline",
              gap: 6,
              fontSize: "0.7rem",
              fontWeight: 600,
              color: catalystTone,
              padding: "2px 8px",
              borderRadius: 4,
              background: `${catalystTone}10`,
              border: `1px solid ${catalystTone}40`,
              cursor: onCatalystClick ? "pointer" : "default",
              flexShrink: 0,
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
              maxWidth: 280,
            }}
          >
            <span aria-hidden style={{ fontSize: "0.78rem" }}>⚡</span>
            <span style={{ fontFamily: "var(--mono, ui-monospace, monospace)", fontWeight: 700 }}>
              {timeToCatalystDays}d
            </span>
            {nextCatalystTitle && (
              <span style={{ color: "var(--muted)", fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis" }}>
                · {nextCatalystTitle}
              </span>
            )}
          </span>
        )}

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
            padding: "16px 18px",
            background: "var(--card, #15171a)",
            border: "1px solid var(--border, rgba(255,255,255,0.14))",
            borderRadius: 10,
            boxShadow: "0 8px 24px rgba(0,0,0,0.4)",
            fontSize: "0.78rem",
            color: "var(--text)",
            lineHeight: 1.6,
            maxHeight: "60vh",
            overflowY: "auto",
            display: "flex",
            flexDirection: "column",
            gap: 14,
          }}
        >
          <div
            style={{
              fontSize: "0.6rem",
              fontWeight: 800,
              color: "var(--muted)",
              letterSpacing: "0.08em",
              textTransform: "uppercase",
            }}
          >
            How this research view was built
          </div>

          {/* Approach — original triadSource description */}
          <PopoverSubSection label="Approach">
            <p style={{ margin: 0, fontSize: "0.78rem", lineHeight: 1.55 }}>{tooltip}</p>
          </PopoverSubSection>

          {/* Method weights bar — pulls from modeling_frame.valuation_method_weights */}
          <MethodWeightsSubSection
            weights={methodWeights}
            limits={methodLimits}
          />

          {/* Probability-weighted blend table — pulls from
              per_scenario_blended_prices + scenario_probabilities + expected_price */}
          <BlendTableSubSection
            blended={scenarioBlendedPrices}
            probs={scenarioProbs}
            expected={expectedPrice}
          />

          {/* Footer caveat (kept from prior popover) + link to Valuation tab */}
          <div
            style={{
              paddingTop: 10,
              borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            <p
              style={{
                margin: 0,
                color: "var(--muted)",
                fontSize: "0.72rem",
                lineHeight: 1.5,
              }}
            >
              This is research, not a prediction. The view holds while the
              conditions listed in the Thesis tab hold.
            </p>
            <p
              style={{
                margin: 0,
                color: "var(--muted)",
                fontSize: "0.66rem",
                fontStyle: "italic",
                opacity: 0.85,
              }}
            >
              See Valuation tab for the full modeling frame.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

// ───────────────────────────────────────────────────────────────────────
// Phase M2 — popover sub-section helpers
// ───────────────────────────────────────────────────────────────────────

function PopoverSubSection({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div
        style={{
          fontSize: "0.6rem",
          fontWeight: 700,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
        }}
      >
        {label}
      </div>
      {children}
    </div>
  );
}

function MethodWeightsSubSection({
  weights,
  limits,
}: {
  weights?: Record<string, number> | null;
  limits?: Array<{ method?: string | null; why?: string | null }> | null;
}) {
  if (!weights) return null;
  const entries = Object.entries(weights).filter(
    ([, v]) => typeof v === "number" && (v as number) > 0,
  );
  if (entries.length === 0) return null;
  // Sort by weight desc — same convention as the K1 Modeling Frame card.
  entries.sort((a, b) => (b[1] as number) - (a[1] as number));
  const lim = limits || [];
  const flaggedSet = new Set(
    lim.map((l) => (l.method || "").toLowerCase()).filter(Boolean),
  );
  return (
    <PopoverSubSection label="Method weights">
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          width: "100%",
          minHeight: 26,
          borderRadius: 5,
          overflow: "hidden",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          background: "rgba(255,255,255,0.015)",
        }}
      >
        {entries.map(([k, v]) => {
          const pct = (v as number) * 100;
          const isFlagged = flaggedSet.has(k.toLowerCase());
          const baseColor = methodBarColor(k);
          const bg = isFlagged
            ? `repeating-linear-gradient(45deg, ${baseColor} 0 4px, rgba(255,255,255,0.02) 4px 8px)`
            : baseColor;
          return (
            <div
              key={k}
              title={
                isFlagged
                  ? `${prettyMethod(k)} ${pct.toFixed(0)}% — flagged`
                  : `${prettyMethod(k)} ${pct.toFixed(0)}%`
              }
              style={{
                flexGrow: pct,
                flexBasis: 0,
                minWidth: 60,
                height: 26,
                background: bg,
                borderRight: "1px solid rgba(255,255,255,0.06)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 5,
                padding: "0 6px",
                fontSize: "0.66rem",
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
                  fontSize: "0.62rem",
                  fontWeight: 700,
                }}
              >
                {Math.round(pct)}%
              </span>
            </div>
          );
        })}
      </div>
      {lim.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4, marginTop: 4 }}>
          {lim.map((l, i) => (
            <div
              key={i}
              style={{
                fontSize: "0.66rem",
                color: "var(--muted)",
                lineHeight: 1.4,
                display: "flex",
                gap: 6,
                alignItems: "baseline",
                flexWrap: "wrap",
              }}
            >
              <span style={{ color: "var(--tone-bad, #f87171)", fontWeight: 700 }}>
                ⚠ {prettyMethod(l.method || "")} flagged
              </span>
              {l.why && <span style={{ opacity: 0.85 }}>— {l.why}</span>}
            </div>
          ))}
        </div>
      )}
    </PopoverSubSection>
  );
}

function BlendTableSubSection({
  blended,
  probs,
  expected,
}: {
  blended?: { bear?: number | null; base?: number | null; bull?: number | null } | null;
  probs?: { bear?: number | null; base?: number | null; bull?: number | null } | null;
  expected?: number | null;
}) {
  if (!blended || !probs) return null;
  const order: Array<"bear" | "base" | "bull"> = ["bear", "base", "bull"];
  const rows = order
    .map((s) => ({
      key: s,
      price: blended[s],
      prob: probs[s],
    }))
    .filter(
      (r) =>
        typeof r.price === "number" &&
        Number.isFinite(r.price) &&
        typeof r.prob === "number" &&
        Number.isFinite(r.prob),
    );
  if (rows.length < 2 || typeof expected !== "number" || !Number.isFinite(expected)) {
    return null;
  }
  return (
    <PopoverSubSection label="Probability-weighted blend">
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: 2,
          fontSize: "0.74rem",
          fontFamily: "var(--mono, ui-monospace, monospace)",
          fontVariantNumeric: "tabular-nums",
          padding: "8px 10px",
          background: "rgba(255,255,255,0.025)",
          border: "1px solid var(--border, rgba(255,255,255,0.06))",
          borderRadius: 6,
        }}
      >
        {rows.map((r) => {
          const contrib = (r.price as number) * (r.prob as number);
          return (
            <div
              key={r.key}
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(48px, 1fr) minmax(60px, 1fr) minmax(48px, 0.8fr) minmax(56px, 1fr)",
                gap: 6,
                color: "var(--muted)",
              }}
            >
              <span style={{ color: "var(--text)", fontWeight: 600 }}>
                {prettyScenario(r.key)}
              </span>
              <span style={{ textAlign: "right" }}>${(r.price as number).toFixed(0)}</span>
              <span style={{ textAlign: "right" }}>
                × {Math.round((r.prob as number) * 100)}%
              </span>
              <span style={{ textAlign: "right", color: "var(--text)" }}>
                = ${contrib.toFixed(0)}
              </span>
            </div>
          );
        })}
        <div
          style={{
            borderTop: "1px solid var(--border, rgba(255,255,255,0.12))",
            marginTop: 4,
            paddingTop: 4,
            display: "grid",
            gridTemplateColumns: "55px 75px 60px 70px",
            gap: 6,
            color: "var(--text)",
            fontWeight: 700,
          }}
        >
          <span style={{ gridColumn: "1 / span 3" }}>Expected target</span>
          <span style={{ textAlign: "right" }}>= ${expected.toFixed(0)}</span>
        </div>
      </div>
    </PopoverSubSection>
  );
}
