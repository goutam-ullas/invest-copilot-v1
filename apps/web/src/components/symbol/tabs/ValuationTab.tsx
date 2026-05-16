"use client";

/**
 * ValuationTab — Phase Q (May 2026) redesign.
 *
 * Re-orders the valuation surface so the proof-of-work behind the
 * headline target is visible WITHOUT a click. Previously the
 * `ScenarioAnalysisPanel` (modeling_frame + per_scenario_assumptions +
 * per_scenario_method_prices + reconciliation_insights — the entire
 * "how we got here") lived inside a collapsed `ResearchSection`, so
 * users only saw the headline distribution + three secondary diagnostic
 * charts without the methodology that produced them.
 *
 * New tab rhythm — headline → reasoning → supporting → reference:
 *
 *   1. Headline target — Monte-Carlo distribution OR scenario bars
 *   2. How we got here — modeling frame + per-scenario assumptions
 *      + per-method prices + reconciliation (was collapsed; now top-level)
 *   3. Sensitivities — narrative drivers + ±10% tornado
 *   4. Cross-method check — football field vs sell-side + segment SOTP
 *   5. Alternative lenses — reverse DCF + segment sum-of-parts
 *      (were collapsed alongside methodology; now top-level)
 *   6. Reference metrics — PE fwd / EV/EBITDA / FCF yield / etc.
 */

import React, { useEffect } from "react";
import { ScenarioBars } from "../valuation/ScenarioBars";
import { ScenarioDistribution } from "../valuation/ScenarioDistribution";
import { ReverseDcfCard } from "../valuation/ReverseDcfCard";
import { TornadoChart } from "../valuation/TornadoChart";
import { NarrativeSensitivityChart } from "../valuation/NarrativeSensitivityChart";
import { SotpWaterfall } from "../valuation/SotpWaterfall";
import { FootballFieldChart, type FootballFieldMethod } from "../valuation/FootballFieldChart";
import { KeyMetricsGrid } from "../valuation/KeyMetricsGrid";
// 2026-05-15 IA redesign: FinancialsTab folded into Valuation & Quality
// so the methodology (headline + sensitivity + comps) sits next to the
// proof-of-quality (forensic flags + capital allocation + segments).
import { MethodologyFrame } from "../scenarios/MethodologyFrame";
import { approachDescription } from "../scenarios/approachHelpers";
import { SegmentRevenueDonut } from "../financials/SegmentRevenueDonut";
import { SegmentMixTrend } from "../financials/SegmentMixTrend";
import { SegmentRevenueTrend } from "../financials/SegmentRevenueTrend";
import { SegmentOperatingIncomeTrend } from "../financials/SegmentOperatingIncomeTrend";
import { SegmentMarginTrend } from "../financials/SegmentMarginTrend";
import { SegmentCapexTrend } from "../financials/SegmentCapexTrend";
import { FinancialsTrajectoryChart } from "../financials/FinancialsTrajectoryChart";
import { MarginsTrajectoryChart } from "../financials/MarginsTrajectoryChart";
import { BalanceSheetTrajectoryChart } from "../financials/BalanceSheetTrajectoryChart";
import { FCFTrajectoryChart } from "../financials/FCFTrajectoryChart";
import { CapitalReturnChart } from "../financials/CapitalReturnChart";
import { ForensicsGrid } from "../financials/ForensicsGrid";
import { HeadlineMetrics } from "../financials/HeadlineMetrics";
import { EarningsQualityCard } from "../financials/EarningsQualityCard";
import { CapitalAllocationCard } from "../financials/CapitalAllocationCard";
import { CoverageFooter } from "../shared/CoverageFooter";
import { TabSectionDivider } from "./TabSectionDivider";
import { useIsMobile } from "@/lib/useIsMobile";
import type { LazySection } from "../useSymbolData";

export type ValuationTabProps = {
  data: any;
  segments?: any | null;
  forensic?: any | null;
  financialsHistory?: any | null;
  lazyLoad?: (section: LazySection) => void;
};

export function ValuationTab({
  data,
  segments,
  forensic,
  financialsHistory,
  lazyLoad,
}: ValuationTabProps) {
  const isMobile = useIsMobile();
  // Trigger lazy loads on mount (idempotent; safe if upstream tabs
  // already triggered them).
  useEffect(() => {
    if (lazyLoad) {
      lazyLoad("segments");
      lazyLoad("forensic");
      lazyLoad("financials_history");
    }
  }, [lazyLoad]);
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const scenarios = data?.scenarios || {};
  const price: number | null =
    research?.price_snapshot?.price ?? data?.price_snapshot?.price ?? null;

  // Phase 7.7f — when the Phase 7.5+ scenario_detail is present,
  // `data.scenarios` is frequently empty (the blended prices live on
  // `scenario_detail.per_scenario_blended_prices` instead). Fall through
  // so the probability-weighted-outcomes chart has data to render
  // whenever the scenario analysis panel does. Otherwise ScenarioBars
  // degrades to a DataGapBand — and users would wonder why the sibling
  // ScenarioAnalysisPanel has prices and ScenarioBars doesn't.
  const scenarioDetailBlended = data?.scenario_detail?.per_scenario_blended_prices || null;
  const bullPrice = scenarios?.bull?.price ?? scenarioDetailBlended?.bull ?? null;
  const basePrice = scenarios?.base?.price ?? scenarioDetailBlended?.base ?? null;
  const bearPrice =
    scenarios?.bear?.price ??
    scenarioDetailBlended?.bear ??
    ck?.stress_summary?.min_price ??
    null;

  // Expected price + probabilities from stress_summary
  const stressSummary = ck?.stress_summary || null;
  const expectedPrice = stressSummary?.expected_price ?? null;
  const probs = stressSummary?.probability_weights;

  // Football field methods — collect what's available.
  // The "Dawo target range" row was removed: target_range.target_low/high
  // is the BLENDED outcome of bull/base/bear scenarios, so it produces
  // identical bars to the "Bull/bear scenarios" row. The blended bull/bear
  // range IS the Dawo target; showing both misled users into thinking
  // they were independent methods.
  const methods: FootballFieldMethod[] = [];
  if (typeof bullPrice === "number" && typeof bearPrice === "number") {
    methods.push({
      name: "Dawo bull/bear range",
      low: bearPrice,
      high: bullPrice,
      confidence: "high",
    });
  }
  if (typeof ck?.sell_side_pt_low === "number" && typeof ck?.sell_side_pt_high === "number") {
    methods.push({
      name: "Sell-side consensus",
      low: ck.sell_side_pt_low,
      high: ck.sell_side_pt_high,
      confidence: ck?.sell_side_dispersion < 0.4 ? "high" : "medium",
    });
  }
  const segModelImplied = ck?.segment_model?.implied_price;
  if (typeof segModelImplied === "number" && typeof price === "number") {
    // render segment SOTP as a narrow band centered on implied with ±10%
    methods.push({
      name: "Segment sum-of-parts",
      low: segModelImplied * 0.9,
      high: segModelImplied * 1.1,
      confidence: "medium",
    });
  }

  // Key metrics from signals / valuation blocks
  const valuation = ck?.valuation || {};
  const valMetrics = ck?.valuation_metrics || {};

  // 2026-05-15 IA redesign — `scenarioDetail` is now owned by the
  // Scenarios tab's walkthrough; this tab no longer renders the
  // ScenarioAnalysisPanel (modeling frame + per-scenario assumptions +
  // per-method prices) to avoid duplicating that content with the new
  // ScenarioCard expandable per-scenario view.
  const scenarioDetail = data?.scenario_detail || null;

  // Phase L follow-up — ThreeViewsPanel removed from the Valuation tab.
  // The Dawo / Consensus / Street upside%s + targets it surfaced were
  // already shown on the always-visible TargetStrip directly above the
  // tab content (in SymbolHero), making the rings pure duplication and
  // taking ~280px above the fold for nothing.

  // Macro-group conditional flags. Each group's divider renders only
  // when its group has at least one panel that will produce visible
  // content — avoids orphan dividers on legacy / ETF rows.
  const hasHeadline =
    typeof bullPrice === "number" ||
    typeof basePrice === "number" ||
    typeof bearPrice === "number";
  const hasNarrativeDrivers =
    Array.isArray(scenarioDetail?.narrative_sensitivity) &&
    scenarioDetail.narrative_sensitivity.length > 0;
  const hasSensitivities = hasNarrativeDrivers || !!ck?.sensitivity_analysis;
  const hasCrossCheck = methods.length >= 1;
  const hasModelingFrame = !!scenarioDetail;
  const hasAlternativeLenses = !!ck?.reverse_dcf || !!ck?.segment_model;
  const hasKeyMetrics =
    !!valuation || !!valMetrics || !!research?.price_snapshot;

  // 2026-05-15 — Methodology section restored at top of Valuation tab.
  // This carries the LA's modeling frame (business model, primary value
  // drivers, method weights, method limits, modeling rationale) that
  // was previously inside ScenarioAnalysisPanel. The retired panel left
  // a gap; mounting MethodologyFrame here re-instates the "how do we
  // value this company?" context that the Thesis tab's compact
  // MethodologySummary links to via "Full methodology →".
  const triadSource: string | null =
    ck?.canonical_targets?.source || ck?.triad_source || null;
  const approachText = approachDescription(triadSource, !!expectedPrice);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* ─── Group 0: Methodology (restored 2026-05-15) ───────── */}
      {scenarioDetail?.modeling_frame && (
        <>
          <TabSectionDivider label="Methodology" />
          <MethodologyFrame
            frame={scenarioDetail.modeling_frame}
            approachDescription={approachText}
          />
        </>
      )}

      {/* ─── Group 1: Headline target ─────────────────────────── */}
      {/* The probability-weighted bull/base/bear picture IS the
          valuation answer. Prefer the Monte Carlo density chart when
          the backend has computed one; fall back to discrete
          bull/base/bear bars on legacy / ETF / insufficient-input rows. */}
      {hasHeadline && (
        data?.price_distribution ? (
          <ScenarioDistribution
            distribution={data.price_distribution}
            currentPrice={price}
            bullPrice={bullPrice}
            basePrice={basePrice}
            bearPrice={bearPrice}
          />
        ) : (
          <ScenarioBars
            bullPrice={bullPrice}
            basePrice={basePrice}
            bearPrice={bearPrice}
            bullProb={probs?.bull ?? scenarios?.bull?.weight ?? null}
            baseProb={probs?.base ?? scenarios?.base?.weight ?? null}
            bearProb={probs?.bear ?? scenarios?.bear?.weight ?? null}
            currentPrice={price}
            expectedPrice={expectedPrice}
            bullTrigger={scenarios?.bull?.trigger}
            baseTrigger={scenarios?.base?.trigger}
            bearTrigger={scenarios?.bear?.trigger}
          />
        )
      )}

      {/* 2026-05-15 — per-scenario assumptions + method prices live
          on the Thesis tab's walkthrough; cross-link suppressed since
          Methodology + headline distribution already orient the user. */}

      {/* ─── Group 3: Sensitivities ───────────────────────────── */}
      {/* Named drivers first (digestible business language), abstract
          ±10% shocks second. Together: "what would change my view." */}
      {hasSensitivities && <TabSectionDivider label="Sensitivities" />}
      {hasNarrativeDrivers && (
        <NarrativeSensitivityChart drivers={scenarioDetail?.narrative_sensitivity} />
      )}
      {(ck?.sensitivity_analysis || hasNarrativeDrivers) && (
        <TornadoChart
          sensitivity={ck?.sensitivity_analysis}
          modelingFrame={scenarioDetail?.modeling_frame}
          hasNarrativeDrivers={hasNarrativeDrivers}
        />
      )}

      {/* ─── Group 4: Cross-method check ──────────────────────── */}
      {/* Football field with rows that add NEW information beyond the
          headline bull/bear bars. */}
      {hasCrossCheck && <TabSectionDivider label="Cross-method check" />}
      {hasCrossCheck && (
        <FootballFieldChart methods={methods} currentPrice={price} />
      )}

      {/* ─── Group 5: Alternative lenses (PROMOTED from collapsed) ─── */}
      {/* Reverse DCF (what growth does the market price imply?) +
          Segment sum-of-parts. Previously hidden under the same
          "Methodology & assumptions" expander. Visible by default
          when present so users can sanity-check the headline against
          a market-implied or segment-decomposed read. */}
      {hasAlternativeLenses && <TabSectionDivider label="Alternative lenses" />}
      {ck?.reverse_dcf && <ReverseDcfCard reverseDcf={ck.reverse_dcf} />}
      {ck?.segment_model && <SotpWaterfall segmentModel={ck.segment_model} />}

      {/* ─── Group 6: Reference metrics ───────────────────────── */}
      {hasKeyMetrics && <TabSectionDivider label="Reference metrics" />}
      <KeyMetricsGrid
        peFwd={valuation?.pe_fwd ?? valMetrics?.pe_fwd}
        evEbitda={valuation?.ev_ebitda ?? valMetrics?.ev_ebitda}
        fcfYield={valuation?.fcf_yield ?? valMetrics?.fcf_yield}
        pegRatio={valuation?.peg_ratio ?? valMetrics?.peg_ratio}
        beta={research?.price_snapshot?.beta ?? valMetrics?.beta}
        marketCap={research?.price_snapshot?.market_cap ?? valMetrics?.market_cap}
        high52={research?.price_snapshot?.["52w_high"]}
        low52={research?.price_snapshot?.["52w_low"]}
        divYield={research?.price_snapshot?.div_yield ?? valMetrics?.div_yield}
        asOf={research?.as_of ?? research?.price_snapshot?.asof_ts}
        source={research?.price_snapshot?.source || "FMP / Finnhub"}
      />

      {/* ─── Group 7: Financial quality (absorbed from FinancialsTab) ── */}
      {/* 2026-05-15 IA redesign — FinancialsTab collapsed into this tab.
          Scale + growth headline, segment composition, earnings-quality
          + capital-allocation cards, and the forensic glance now live
          here so the methodology rhythm flows headline → reasoning →
          supporting → quality without a tab swap. */}
      <FinancialQualitySection
        data={data}
        forensic={forensic}
        segments={segments}
        financialsHistory={financialsHistory}
        isMobile={isMobile}
      />

      <CoverageFooter data={data} tab="valuation" />
    </div>
  );
}

// ─── FinancialQualitySection ─────────────────────────────────────────
// Absorbed from FinancialsTab (2026-05-15 IA redesign). Kept inline here
// since the tab merge means it has only one consumer; defining it in
// this file rather than as a standalone component avoids spawning a new
// component file just for this glue.

function FinancialQualitySection({
  data,
  forensic,
  segments,
  financialsHistory,
  isMobile,
}: {
  data: any;
  forensic: any | null | undefined;
  segments: any | null | undefined;
  financialsHistory: any | null | undefined;
  isMobile: boolean;
}) {
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const valMetrics = ck?.valuation_metrics || {};
  const priceSnap = research?.price_snapshot || data?.price_snapshot || {};

  // Beat rate from guidance track record (when present)
  const trackRecord = ck?.guidance_track_record || null;
  const beats = typeof trackRecord?.n_beat === "number" ? trackRecord.n_beat : null;
  const total =
    trackRecord && typeof trackRecord.quarters_evaluated === "number"
      ? trackRecord.quarters_evaluated
      : (trackRecord?.n_beat ?? 0) + (trackRecord?.n_met ?? 0) + (trackRecord?.n_miss ?? 0);
  const beatRate = beats != null && total > 0 ? beats / total : null;

  const fcfYield: number | null =
    typeof valMetrics?.fcf_yield === "number" ? valMetrics.fcf_yield : null;

  const latest = segments?.latest || [];
  const history = segments?.history || {};

  const hasScaleGrowth =
    !!priceSnap?.market_cap ||
    !!valMetrics?.market_cap ||
    typeof fcfYield === "number" ||
    typeof forensic?.roic === "number" ||
    typeof valMetrics?.rev_cagr_3y === "number" ||
    typeof valMetrics?.fwd_eps_growth === "number" ||
    typeof forensic?.share_dilution_1y === "number";
  const hasQualityCapital = !!forensic || typeof beatRate === "number";
  const hasSegments = latest.length > 0 || Object.keys(history).length > 0;
  const annual = financialsHistory?.annual || [];
  const hasTrajectory = Array.isArray(annual) && annual.length >= 2;

  if (!hasScaleGrowth && !hasQualityCapital && !hasSegments && !hasTrajectory) return null;

  return (
    <>
      {hasScaleGrowth && <TabSectionDivider label="Scale & growth" />}
      {hasScaleGrowth && (
        <HeadlineMetrics
          marketCap={priceSnap?.market_cap ?? valMetrics?.market_cap ?? null}
          fcfYield={fcfYield}
          roic={forensic?.roic ?? null}
          revCagr3y={valMetrics?.rev_cagr_3y ?? null}
          fwdEpsGrowth={valMetrics?.fwd_eps_growth ?? null}
          shareDilution1y={forensic?.share_dilution_1y ?? null}
        />
      )}

      {/* ─── Trajectory (consolidated trends over time) ─────── */}
      {/* Phase A (2026-05-16) — consolidated trajectory layer.
          Mounts between Scale & growth (latest scalars) and Segment
          composition (mix breakdown). Reading order: where the company
          IS today → where it's been heading → which segments drove it. */}
      {hasTrajectory && <TabSectionDivider label="Trajectory" />}
      {hasTrajectory && (
        <>
          <FinancialsTrajectoryChart data={financialsHistory} />
          <MarginsTrajectoryChart data={financialsHistory} />
          <FCFTrajectoryChart data={financialsHistory} />
          <CapitalReturnChart data={financialsHistory} />
          <BalanceSheetTrajectoryChart data={financialsHistory} />
        </>
      )}

      {hasSegments && <TabSectionDivider label="Segment composition" />}
      {hasSegments && (
        <>
          <SegmentRevenueDonut segments={latest} />
          <SegmentMixTrend history={history} />
          <SegmentRevenueTrend history={history} />
          {/* Phase C — op income + margin trends. Render silently
              (return null) when no rows have operating_income populated
              (Item 7 MD&A extractor hasn't run or didn't find a table). */}
          <SegmentOperatingIncomeTrend history={history} />
          <SegmentMarginTrend history={history} />
          {/* Phase D — segment capex; same data source as Phase C. */}
          <SegmentCapexTrend history={history} />
        </>
      )}

      {hasQualityCapital && (
        <TabSectionDivider label="Quality & capital allocation" />
      )}
      {hasQualityCapital && (
        <>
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
        </>
      )}
    </>
  );
}
