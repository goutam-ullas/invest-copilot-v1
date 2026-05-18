"use client";

/**
 * ViewPanel — right side of the Phase 7.1 hero mid-split.
 *
 * Text-led summary of Dawo's call on the symbol. Replaces the
 * retired VerdictStrip tiles. Shows, top-to-bottom:
 *
 *   - View badge (POSITIVE / NEUTRAL / NEGATIVE, color-coded)
 *   - ViewGauge + conviction band
 *   - Base target price + upside %
 *   - Next catalyst pill (days out + title → Catalysts tab)
 *
 * No R/R, no expected price, no guidance sparkline — those live
 * in the Thesis and Catalysts tabs. Lean hero per Phase 7.1 plan.
 *
 * Graceful: every field falls back to "—" when null.
 */

import React from "react";
import { ViewGauge } from "./ViewGauge";
import { JargonTerm } from "../shared/JargonTerm";

export type ViewPanelProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  conviction?: number | null;
  baseTargetPrice?: number | null;
  upsidePct?: number | null;
  /**
   * Phase 7.2 — when true, `baseTargetPrice` is the probability-weighted
   * `expected_price` from the reconciled verdict. When false, it's the
   * DCF base case (legacy rows). Affects the label the panel shows
   * ("prob-weighted" vs "DCF base").
   */
  targetIsProbWeighted?: boolean;
  /**
   * Phase 7.2c — which scenario triad produced the headline target.
   *  - "segment_weighted" → sum-of-parts across ≥2 business segments
   *  - "aggregate_dcf"    → single-company DCF (fallback for symbols
   *                         without FMP segment data)
   * Label reads "(segment SOTP)" / "(aggregate DCF)" respectively. When
   * null (legacy row), falls through to the older
   * prob-weighted / DCF-base labelling.
   */
  triadSource?: string | null;
  timeToCatalystDays?: number | null;
  nextCatalystTitle?: string | null;
  onCatalystClick?: () => void;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "UNDERVALUED" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "OVERVALUED" };
  return { color: "var(--tone-warn, #fbbf24)", label: "FAIR VALUE" };
}

export function ViewPanel(props: ViewPanelProps) {
  const {
    view,
    conviction,
    baseTargetPrice,
    upsidePct,
    targetIsProbWeighted,
    triadSource,
    timeToCatalystDays,
    nextCatalystTitle,
    onCatalystClick,
  } = props;

  // Label derivation. Prefer the specific triad source when present (7.2c/7.4);
  // fall back to generic prob-weighted vs DCF-base for legacy rows (pre-7.2c).
  // Keep labels short — full methodology description lives in the tooltip.
  const targetLabelSuffix = targetIsProbWeighted
    ? triadSource === "blended_multi_method"
      ? "multi-method"
      : triadSource === "segment_weighted"
      ? "segment SOTP"
      : triadSource === "aggregate_dcf"
      ? "DCF"
      : triadSource === "forward_pe_only"
      ? "forward P/E"
      : "blended"
    : "DCF base";
  const targetLabelTooltip = (() => {
    if (!targetIsProbWeighted) {
      return "DCF base-case target. Post-Phase 7.2 runs will show a probability-weighted expected price instead.";
    }
    if (triadSource === "blended_multi_method") {
      return "Blended multi-method (Phase 7.4): base anchored to the probability-weighted blend of DCF + Forward P/E + consensus + peer regression. Bull/bear scaled from the DCF scenarios' dispersion ratio. Corrects for DCF-only systemic bearishness on premium-multiple names.";
    }
    if (triadSource === "segment_weighted") {
      return "Segment-weighted sum-of-parts: bull/base/bear projected per business segment with per-segment revenue + margin, then probability-weighted. Used when blended target unavailable.";
    }
    if (triadSource === "aggregate_dcf") {
      return "Aggregate single-company DCF (bull/base/bear), then probability-weighted. Final fallback when neither the blended target nor segment data are available.";
    }
    if (triadSource === "forward_pe_only") {
      return "Forward P/E anchor (banks / REITs / insurance — traditional DCF doesn't apply). Base = consensus NTM EPS × sector median P/E. Bear = base × 0.80 derating; bull = base × 1.15 rerating.";
    }
    return "Probability-weighted expected price: bull × p_bull + base × p_base + bear × p_bear. The view is derived from this.";
  })();

  const tone = viewTone(view);

  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const upsideColor = !hasUpside
    ? "var(--muted)"
    : upsidePct! >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        // Phase 7.7k — dropped `height: 100%` + `justify-content:
        // space-between`: the pair was over-stretching the card beyond
        // the chart-column natural height (chart 226 → card 248,
        // pushing ViewPanel past the chart's x-axis). Natural height
        // with alignSelf:end on the grid cell (wired in SymbolHero)
        // instead lets the card size to content and sit at the bottom
        // of the row so its lower edge lines up with the chart's
        // x-axis baseline.
        gap: 6,
        padding: "10px 12px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
      }}
    >
      {/* Phase 7.7 — compact verdict row: badge on the left, linear conviction
          bar on the right. The old ~108px semicircle took ~140px vertical and
          an entire row to itself; this row is ~30px and lets the rest of the
          card breathe. */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
        }}
      >
        <div
          style={{
            display: "inline-flex",
            padding: "4px 12px",
            borderRadius: 16,
            background: `${tone.color}20`,
            border: `1px solid ${tone.color}50`,
            color: tone.color,
            fontSize: "0.75rem",
            fontWeight: 800,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
          }}
        >
          {tone.label}
        </div>
        <ViewGauge view={view} conviction={conviction} variant="bar" size={160} />
      </div>

      <Divider />

      {/* Dawo target + upside. Phase 7.2: the headline is `expected_price`
          (probability-weighted) when available, else the DCF base case.
          The label reflects which one we're showing so users know whether
          they're reading a prob-weighted target or a single-scenario DCF. */}
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <div
          style={{
            fontSize: "0.58rem",
            fontWeight: 700,
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
          title={targetLabelTooltip}
        >
          Dawo target {typeof baseTargetPrice === "number" && (
            <span style={{ fontWeight: 500, textTransform: "none", letterSpacing: 0, color: "var(--muted)" }}>
              (<JargonTerm term={targetLabelSuffix} />)
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span
            style={{
              fontSize: "1.2rem",
              fontWeight: 700,
              color: "var(--text)",
              lineHeight: 1.05,
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {typeof baseTargetPrice === "number"
              ? `$${baseTargetPrice.toFixed(2)}`
              : "—"}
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
              {upsidePct!.toFixed(1)}% {upsidePct! >= 0 ? "upside" : "downside"}
            </span>
          )}
        </div>
        {typeof baseTargetPrice !== "number" && (
          <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
            Dawo has not published a price target
          </div>
        )}
      </div>

      <Divider />

      {/* Next catalyst */}
      <button
        type="button"
        onClick={onCatalystClick}
        disabled={!onCatalystClick}
        style={{
          background: "transparent",
          border: "none",
          padding: 0,
          textAlign: "left",
          cursor: onCatalystClick ? "pointer" : "default",
          color: "inherit",
          fontFamily: "inherit",
          display: "flex",
          flexDirection: "column",
          gap: 3,
        }}
      >
        <div
          style={{
            fontSize: "0.58rem",
            fontWeight: 700,
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          {typeof timeToCatalystDays === "number"
            ? `Next catalyst in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"}`
            : "Next catalyst"}
        </div>
        <div
          style={{
            fontSize: "0.86rem",
            fontWeight: 600,
            color: nextCatalystTitle ? "var(--text)" : "var(--muted)",
            lineHeight: 1.35,
            display: "-webkit-box",
            WebkitLineClamp: 2,
            WebkitBoxOrient: "vertical",
            overflow: "hidden",
          }}
        >
          {/* Phase 7.39 — "Upcoming" was useless fallback copy.
              Guide the user to the Catalysts tab when no title
              was authored. */}
          {nextCatalystTitle ||
            (typeof timeToCatalystDays === "number"
              ? "Event details pending — see Catalysts tab"
              : "No scheduled events identified")}
          {onCatalystClick && nextCatalystTitle && (
            <span style={{ color: "var(--accent-text, #1A8FD4)", marginLeft: 4 }}>
              →
            </span>
          )}
        </div>
      </button>
    </div>
  );
}

function Divider() {
  return (
    <div
      aria-hidden="true"
      style={{
        height: 1,
        background: "var(--border, rgba(255,255,255,0.08))",
      }}
    />
  );
}
