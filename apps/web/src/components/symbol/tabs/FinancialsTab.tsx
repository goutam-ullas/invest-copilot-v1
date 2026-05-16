"use client";

/**
 * FinancialsTab — Phase 7 PR3 + Phase H5 + Phase N3.
 *
 * Phase N3 substantially thickens this previously-thin tab with three
 * new cards drawing from forensic_signals fields that were already
 * populated in the database but not surfaced to the API:
 *   • HeadlineMetrics — scale, growth, FCF yield, ROIC, dilution
 *   • EarningsQualityCard — accruals, cash conversion, beat rate
 *   • CapitalAllocationCard — yields, capex/R&D intensity, reinvestment
 *
 * Below those, the existing forensic 4-card glance + segment donut +
 * mix trend (already polished in Phase H5 and I6) stay intact.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { SegmentRevenueDonut } from "../financials/SegmentRevenueDonut";
import { SegmentMixTrend } from "../financials/SegmentMixTrend";
import { SegmentRevenueTrend } from "../financials/SegmentRevenueTrend";
import { ForensicsGrid } from "../financials/ForensicsGrid";
import { HeadlineMetrics } from "../financials/HeadlineMetrics";
import { EarningsQualityCard } from "../financials/EarningsQualityCard";
import { CapitalAllocationCard } from "../financials/CapitalAllocationCard";
import { TabSectionDivider } from "./TabSectionDivider";
import { useIsMobile } from "@/lib/useIsMobile";

export type FinancialsTabProps = {
  data?: any | null;
  segments: any | null;
  forensic?: any | null;
  lazyLoad: (section: LazySection) => void;
};

export function FinancialsTab({ data, segments, forensic, lazyLoad }: FinancialsTabProps) {
  const isMobile = useIsMobile();
  useEffect(() => {
    lazyLoad("segments");
    lazyLoad("forensic");
  }, [lazyLoad]);

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const valMetrics = ck?.valuation_metrics || {};
  const priceSnap = research?.price_snapshot || data?.price_snapshot || {};

  // Derive beat rate from guidance_track_record when present (lazy-loaded
  // already by ThesisTab + CatalystsTab; reading it here is idempotent).
  const trackRecord = ck?.guidance_track_record || null;
  const beats = typeof trackRecord?.n_beat === "number" ? trackRecord.n_beat : null;
  const total =
    trackRecord && typeof trackRecord.quarters_evaluated === "number"
      ? trackRecord.quarters_evaluated
      : (trackRecord?.n_beat ?? 0) + (trackRecord?.n_met ?? 0) + (trackRecord?.n_miss ?? 0);
  const beatRate = beats != null && total > 0 ? beats / total : null;

  // Pull from valuation_metrics for headline metrics. rev_cagr_3y +
  // fwd_eps_growth come from quant_briefing enrichment.
  const fcfYield: number | null =
    typeof valMetrics?.fcf_yield === "number" ? valMetrics.fcf_yield : null;

  const latest = segments?.latest || [];
  const history = segments?.history || {};

  // Phase T — macro-group conditional flags (mirrors Phase R2 on
  // Valuation tab + Phase S1 on Risks & Opportunities tab).
  const hasScaleGrowth =
    !!priceSnap?.market_cap ||
    !!valMetrics?.market_cap ||
    typeof fcfYield === "number" ||
    typeof forensic?.roic === "number" ||
    typeof valMetrics?.rev_cagr_3y === "number" ||
    typeof valMetrics?.fwd_eps_growth === "number" ||
    typeof forensic?.share_dilution_1y === "number";
  const hasQualityCapital =
    !!forensic ||
    typeof beatRate === "number";
  const hasSegments = latest.length > 0 || Object.keys(history).length > 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* ─── Scale & growth ─────────────────────────────────── */}
      {hasScaleGrowth && <TabSectionDivider label="Scale & growth" />}
      <HeadlineMetrics
        marketCap={priceSnap?.market_cap ?? valMetrics?.market_cap ?? null}
        fcfYield={fcfYield}
        roic={forensic?.roic ?? null}
        revCagr3y={valMetrics?.rev_cagr_3y ?? null}
        fwdEpsGrowth={valMetrics?.fwd_eps_growth ?? null}
        shareDilution1y={forensic?.share_dilution_1y ?? null}
      />

      {/* ─── Segment composition ────────────────────────────── */}
      {/* Phase Q (May 2026) — moved UP above quality & capital
          allocation. Rationale: segment mix frames where quality and
          capital are concentrated (e.g. "AWS is 17% of revenue but 60%
          of operating income"); composition reads BEFORE the per-
          segment quality discussion below. */}
      {hasSegments && <TabSectionDivider label="Segment composition" />}
      <SegmentRevenueDonut segments={latest} />
      <SegmentMixTrend history={history} />
      <SegmentRevenueTrend history={history} />

      {/* ─── Quality & capital allocation ───────────────────── */}
      {hasQualityCapital && (
        <TabSectionDivider label="Quality & capital allocation" />
      )}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : "repeat(auto-fit, minmax(320px, 1fr))",
          gap: isMobile ? 14 : 22,
        }}
      >
        <EarningsQualityCard
          accrualsRatio={forensic?.accruals_ratio ?? null}
          cashConversionRatio={forensic?.cash_conversion_ratio ?? forensic?.fcf_conversion ?? null}
          beatRate={beatRate}
          beatRateLookback={typeof total === "number" && total > 0 ? total : null}
          earningsSustainability={forensic?.earnings_sustainability ?? null}
          receivablesVsRevenue={
            typeof forensic?.receivables_vs_revenue_growth === "number"
              ? forensic.receivables_vs_revenue_growth
              : null
          }
        />
        <CapitalAllocationCard
          divYield={priceSnap?.div_yield ?? valMetrics?.div_yield ?? null}
          buybackYield={forensic?.buyback_yield ?? null}
          shareholderYield={forensic?.shareholder_yield ?? null}
          capexIntensity={forensic?.capex_intensity ?? null}
          capexTrend={forensic?.capex_trend ?? null}
          rdIntensity={forensic?.rd_intensity ?? null}
          reinvestmentRate={forensic?.reinvestment_rate ?? null}
          effectiveTaxRate={forensic?.effective_tax_rate ?? null}
          dividendSustainability={forensic?.dividend_sustainability ?? null}
        />
      </div>
      <ForensicsGrid forensic={forensic} />
    </div>
  );
}
