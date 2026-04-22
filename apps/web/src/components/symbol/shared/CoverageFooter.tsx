"use client";

/**
 * CoverageFooter — Phase 7.7f footer disclosure rendered at the bottom
 * of each symbol tab.
 *
 * Takes the research payload and computes two lines:
 *
 *   1. "Based on:" — comma-separated list of the data sources that
 *      WERE available for this symbol (10Ks, transcripts, sell-side
 *      targets, segment disclosures, etc.)
 *   2. "Not available for this symbol:" — list of signals the tab
 *      surfaces conditionally that were missing. Mirrors the
 *      DataGapBand strips but at tab-footer level so the user sees
 *      the completeness shape in aggregate.
 *
 * Also renders a tiny LLM-metadata line — reconciled timestamp, model,
 * cache hit rate, est cost — for power users who want to know the
 * analysis is fresh.
 *
 * Graceful: when `data` is sparse (legacy rows / ETFs) we render only
 * the fields we can compute.
 */

import React from "react";

export type CoverageFooterProps = {
  /** Raw /analyst/research response. */
  data: any;
  /** Which tab this footer lives under; tailors the "what's present" vs
   *  "what's missing" lists to signals that tab actually surfaces. */
  tab: "thesis" | "valuation" | "risks" | "catalysts" | "financials";
};

export function CoverageFooter({ data, tab }: CoverageFooterProps) {
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};

  const present: string[] = [];
  const missing: string[] = [];

  // Universal — what sources fed the LA run
  if (research?.thesis || data?.narrative?.thesis) present.push("LA thesis narrative");
  if (ck?.variant_perception) present.push("variant perception");
  if (Array.isArray(ck?.catalysts) && ck.catalysts.length > 0) present.push(`${ck.catalysts.length} catalyst(s)`);
  if (typeof ck?.sell_side_pt === "number") present.push("sell-side consensus target");
  if (typeof ck?.sell_side_pt_high === "number") {
    // already implied by consensus; don't double-count here
  }

  // Tab-specific presence/absence lists — we only flag "missing" for a
  // signal the tab would have surfaced if it were available.
  if (tab === "valuation") {
    if (data?.scenario_detail) present.push("scenario analysis");
    if (ck?.reverse_dcf) present.push("reverse DCF");
    else missing.push("reverse DCF");
    if (ck?.segment_model) present.push("segment sum-of-parts");
    if (ck?.sensitivity_analysis?.ranked && ck.sensitivity_analysis.ranked.length > 0) {
      present.push("tornado sensitivity");
    } else {
      missing.push("tornado sensitivity");
    }
    if (typeof ck?.sell_side_pt !== "number") missing.push("sell-side target coverage");
  }

  if (tab === "thesis") {
    // Phase 7.24/Bug8: only surface filing-evidence presence when it
    // actually exists. Don't render a "Not available 10-K/10-Q filing
    // citations" placeholder — that wording contradicted the landing-
    // page promise and exposed a gap (inline citations aren't wired
    // yet for most rows). Stay silent when absent; re-enable the
    // presence line when evidence extraction is broadly populated.
    if (ck?.bull_champion?.items?.length) present.push("bull filing evidence");
    if (ck?.adversarial_challenge?.items?.length) present.push("bear filing evidence");
  }

  if (tab === "risks") {
    if (Array.isArray(ck?.caveats) && ck.caveats.length) present.push(`${ck.caveats.length} caveat(s)`);
  }

  if (tab === "catalysts") {
    if (typeof ck?.time_to_catalyst_days === "number") present.push("next catalyst dated");
    else missing.push("earnings calendar / next catalyst date");
  }

  // LLM metadata — from checklist_json.llm_usage (Phase 7.8b)
  const usage = ck?.llm_usage || null;
  const ts = research?.as_of || research?.analyzed_at || null;

  if (present.length === 0 && missing.length === 0 && !usage) {
    return null;
  }

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 6,
        marginTop: 24,
        paddingTop: 14,
        borderTop: "1px dashed var(--border, rgba(255,255,255,0.08))",
        fontSize: "0.7rem",
        color: "var(--muted)",
        lineHeight: 1.5,
      }}
    >
      {present.length > 0 && (
        <div>
          <span style={{ fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", fontSize: "0.62rem", marginRight: 6 }}>
            Based on
          </span>
          {present.join(" · ")}
        </div>
      )}
      {missing.length > 0 && (
        <div>
          <span style={{ fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", fontSize: "0.62rem", marginRight: 6, color: "var(--tone-warn, #fbbf24)" }}>
            Not available
          </span>
          {missing.join(" · ")}
        </div>
      )}
      {(usage || ts) && (
        <div style={{ opacity: 0.7, fontSize: "0.66rem" }}>
          {ts && <span>Reconciled {formatDate(ts)}</span>}
          {usage?.model && <span> · {usage.model}</span>}
          {typeof usage?.cache_hit_rate === "number" && (
            <span> · {Math.round(usage.cache_hit_rate * 100)}% cache hit</span>
          )}
          {typeof usage?.estimated_cost_usd === "number" && (
            <span> · est. ${usage.estimated_cost_usd.toFixed(2)}</span>
          )}
        </div>
      )}
    </div>
  );
}

function formatDate(s: string): string {
  try {
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return s;
    return d.toISOString().slice(0, 10);
  } catch {
    return s;
  }
}
