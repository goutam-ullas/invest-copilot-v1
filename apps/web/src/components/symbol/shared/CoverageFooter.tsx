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
 * Also renders a small "Reconciled YYYY-MM-DD" freshness stamp so
 * users know when this analysis was last run. The pre-Q LLM-internal
 * metadata (model name, cache hit rate, estimated cost) has been
 * dropped from the user-facing footer — those are dev/telemetry
 * fields, not user-decision-relevant, and were leaking into the demo.
 * They remain on the analyst_research row in `checklist_json.llm_usage`
 * for ops visibility.
 *
 * Graceful: when `data` is sparse (legacy rows / ETFs) we render only
 * the fields we can compute.
 */

import React from "react";
import { CitationPill } from "./CitationPill";

/**
 * Phase 7.25/A3 — collect every provenance pointer attached to the
 * research payload into a single list of source pills. The data is
 * already persisted across `bull_champion.items[]`, `sell_side_pt_*`
 * (with `analyst_count` + `fetched_at` from `sell_side_ratings` once
 * B5/B8 lands), `catalysts[0].source_url` (once B2 lands), etc.
 * We fall back silently on any field that isn't wired yet, so this
 * component ships safely before each backend wire-up.
 */
type SourceCitation = {
  label: string;
  tooltip?: string;
  url?: string | null;
};

function collectSources(data: any, research: any, ck: any): SourceCitation[] {
  const out: SourceCitation[] = [];
  const seen = new Set<string>();
  const add = (c: SourceCitation) => {
    const key = (c.url || "") + "|" + c.label;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(c);
  };

  // Preferred: aggregated top-level `sources[]` populated by the
  // backend (Phase 7.25/B8). When the shape lands, use it verbatim
  // and skip the field-by-field scan below.
  const aggregated = (data?.sources ?? research?.sources ?? null) as any[] | null;
  if (Array.isArray(aggregated) && aggregated.length) {
    for (const s of aggregated) {
      if (!s || typeof s !== "object") continue;
      const label = typeof s.label === "string" ? s.label : null;
      if (!label) continue;
      add({
        label,
        tooltip: typeof s.tooltip === "string" ? s.tooltip : undefined,
        url: typeof s.url === "string" ? s.url : null,
      });
    }
    return out;
  }

  // Fallback: best-effort scan. Each helper below silently skips when
  // the expected field isn't present, so the strip degrades gracefully
  // on legacy rows or ETFs.

  // (a) 10-K / 10-Q filing evidence — pull accession from the first
  // bull_champion or adversarial_challenge item (both share one
  // accession per LA run since they read filing_risk_factors /
  // filing_opportunities at the same fiscal year).
  const champItems: any[] =
    (Array.isArray(ck?.bull_champion?.items) && ck.bull_champion.items) ||
    (Array.isArray(ck?.adversarial_challenge?.items) && ck.adversarial_challenge.items) ||
    [];
  if (champItems.length > 0) {
    const first = champItems[0] || {};
    const src: string | undefined = first.source_line;
    const url: string | undefined = first.source_url;
    // source_line looks like "10-K Item 1A · Accession 0000320193-..."
    // Extract the accession-prefix for the label.
    const accMatch = typeof src === "string" && src.match(/Accession ([\w-]+)/);
    const label = accMatch ? `10-K · ${accMatch[1]}` : "SEC filing";
    add({ label, tooltip: src, url });
  }

  // (b) Sell-side consensus. When `sell_side_meta` is populated
  // (Phase 7.25/B5: analyst_count + fetched_at + provider), cite the
  // panel. Otherwise keep a minimal pill for the consensus target
  // value alone.
  const meta = ck?.sell_side_meta || ck?.sell_side || null;
  const fetchedAt: string | null =
    (meta && (meta.fetched_at || meta.as_of)) ||
    research?.sell_side_ratings_fetched_at ||
    null;
  const analystCount: number | null = meta?.analyst_count ?? null;
  if (typeof ck?.sell_side_pt === "number") {
    const parts: string[] = [];
    if (analystCount) parts.push(`${analystCount} analysts`);
    if (fetchedAt) parts.push(fmtDateShort(fetchedAt));
    const label = parts.length > 0 ? `Street: ${parts.join(" · ")}` : "Street consensus";
    add({
      label,
      tooltip: `Sell-side consensus target $${ck.sell_side_pt.toFixed(2)}`,
    });
  }

  // (c) Transcript / earnings call citation. When `transcript_meta`
  // lands (Phase 7.25/B3), carries an exact call date + url. Fall
  // back to the quarter label when only that's populated.
  const tMeta = ck?.transcript_meta || null;
  const tDate: string | null =
    (tMeta && (tMeta.call_date || tMeta.event_date)) || null;
  const tQuarter: string | null = tMeta?.quarter_label || ck?.transcript_quarter || null;
  const tUrl: string | null = tMeta?.url || null;
  if (tDate || tQuarter) {
    add({
      label: tDate ? `Earnings call · ${fmtDateShort(tDate)}` : `Earnings call · ${tQuarter}`,
      tooltip: tQuarter ? `${tQuarter} transcript signals` : "Earnings call signals",
      url: tUrl,
    });
  }

  // (d) Segment data vintage. `segments_meta.fiscal_year` after B6.
  const segMeta = data?.segments_meta || research?.segments_meta || null;
  if (segMeta?.fiscal_year) {
    add({
      label: `Segments FY${segMeta.fiscal_year}`,
      tooltip: `Revenue segmentation as of FY${segMeta.fiscal_year} ${segMeta.period || ""}`.trim(),
    });
  }

  // (e) Price source label (FMP / Finnhub / Polygon / Stooq). Already
  // present on price_snapshot.source. Useful to see which provider is
  // currently feeding the live quote on the hero.
  const ps = data?.price_snapshot || research?.price_snapshot || null;
  if (ps?.source && typeof ps.source === "string") {
    add({
      label: `Live quote · ${ps.source}`,
      tooltip: `Intraday price via ${ps.source}`,
    });
  }

  return out;
}

function fmtDateShort(s: string): string {
  try {
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return s;
    return d.toISOString().slice(0, 10);
  } catch {
    return s;
  }
}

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

  // Phase 7.25/A3 — Sources strip: one CitationPill per upstream
  // provenance pointer found in the payload.
  const sources = collectSources(data, research, ck);

  if (present.length === 0 && missing.length === 0 && !usage && sources.length === 0) {
    return null;
  }

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 8,
        marginTop: 24,
        paddingTop: 14,
        borderTop: "1px dashed var(--border, rgba(255,255,255,0.08))",
        fontSize: "0.7rem",
        color: "var(--muted)",
        lineHeight: 1.5,
      }}
    >
      {sources.length > 0 && (
        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
          <span
            style={{
              fontWeight: 700,
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              fontSize: "0.62rem",
              marginRight: 2,
            }}
          >
            Sources
          </span>
          {sources.map((s, i) => (
            <CitationPill
              key={`src-${i}`}
              label={s.label}
              tooltip={s.tooltip}
              url={s.url}
              compact
            />
          ))}
        </div>
      )}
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
      {/* Phase Q (2026-05) — drop the LLM-internal telemetry from the
          user-facing footer: model name, cache-hit rate, est-cost
          aren't user-decision-relevant and were leaking onto demo
          pages. Keep only "Reconciled <date>" since freshness IS
          user-relevant. */}
      {ts && (
        <div style={{ opacity: 0.7, fontSize: "0.66rem" }}>
          <span>Reconciled {formatDate(ts)}</span>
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
