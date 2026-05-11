"use client";

/**
 * ValuationTab — Phase 7 PR2 dedicated valuation surface.
 *
 * Composes: ScenarioBars · FootballFieldChart · ReverseDcfCard ·
 *           SotpWaterfall · TornadoChart · KeyMetricsGrid
 */

import React from "react";
import { ScenarioBars } from "../valuation/ScenarioBars";
import { ScenarioDistribution } from "../valuation/ScenarioDistribution";
import { ReverseDcfCard } from "../valuation/ReverseDcfCard";
import { TornadoChart } from "../valuation/TornadoChart";
import { NarrativeSensitivityChart } from "../valuation/NarrativeSensitivityChart";
import { SotpWaterfall } from "../valuation/SotpWaterfall";
import { FootballFieldChart, type FootballFieldMethod } from "../valuation/FootballFieldChart";
import { KeyMetricsGrid } from "../valuation/KeyMetricsGrid";
import { ScenarioAnalysisPanel } from "../valuation/ScenarioAnalysisPanel";
import { CoverageFooter } from "../shared/CoverageFooter";
import { TabSectionDivider } from "./TabSectionDivider";
import { ResearchSection } from "@/components/research/ResearchSection";

export type ValuationTabProps = {
  data: any;
};

export function ValuationTab({ data }: ValuationTabProps) {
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

  // Phase 7.7c — surfaces modeling_frame + per_scenario_assumptions/method
  // prices/blended prices + reconciliation_insights from the Phase 7.5+7.6
  // pipeline. Renders nothing for pre-7.5 rows + ETFs (graceful absence).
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
  const hasMethodology = !!scenarioDetail || !!ck?.reverse_dcf || !!ck?.segment_model;
  const hasKeyMetrics =
    !!valuation || !!valMetrics || !!research?.price_snapshot;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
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

      {/* ─── Group 2: Sensitivities (promoted from "Drill-downs") ─── */}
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

      {/* ─── Group 3: Cross-method check ──────────────────────── */}
      {/* Football field, but only with rows that add NEW information
          beyond the headline bull/bear bars. "Dawo target range" was
          removed — it duplicated the bull/bear row by construction. */}
      {hasCrossCheck && <TabSectionDivider label="Cross-method check" />}
      {hasCrossCheck && (
        <FootballFieldChart methods={methods} currentPrice={price} />
      )}

      {/* ─── Group 4: Methodology + detail (collapsed by default) ─── */}
      {/* The per-scenario assumptions table + Reverse DCF + SOTP
          waterfall are deep-dive panels. Hide behind an expander so the
          tab's top-of-fold stays focused on the headline + sensitivities.
          Sophisticated users open it once; everyone else skips. */}
      {hasMethodology && (
        <ResearchSection
          id="valuation_methodology"
          title="Methodology & assumptions"
          defaultCollapsed
        >
          <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
            {scenarioDetail && (
              <ScenarioAnalysisPanel
                scenarioDetail={scenarioDetail}
                consensusGrowthNtm={ck?.reverse_dcf?.consensus_growth_ntm ?? null}
              />
            )}
            {ck?.reverse_dcf && <ReverseDcfCard reverseDcf={ck.reverse_dcf} />}
            {ck?.segment_model && <SotpWaterfall segmentModel={ck.segment_model} />}
          </div>
        </ResearchSection>
      )}

      {/* ─── Group 5: Reference metrics ───────────────────────── */}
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

      <CoverageFooter data={data} tab="valuation" />
    </div>
  );
}
