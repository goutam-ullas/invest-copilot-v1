"use client";

/**
 * QualityTab — Phase E (2026-05-16). New 4th tab consolidating all
 * "is this a good business?" content. Promotes a separate tab from
 * Valuation (where the financial-statement narrative was previously
 * folded) and pulls the management-execution signals up from the
 * Catalysts tab. Catalysts becomes purely event/disclosure-driven.
 *
 * Reading rhythm (outside-in build of a quality picture):
 *   1. Scale & growth          — how big is this?
 *   2. Trajectory              — is it growing? compounding?
 *   3. Segment composition     — where do profits come from?
 *   4. Earnings quality        — are the numbers real?
 *   5. Capital allocation      — where's the cash going?
 *   6. Management execution    — does management deliver?
 *
 * All sections lazy-load on mount via the existing infrastructure;
 * no new LazySection types needed.
 */

import React, { useEffect } from "react";
import type { LazySection } from "../useSymbolData";
import { HeadlineMetrics } from "../financials/HeadlineMetrics";
import { FinancialsTrajectoryChart } from "../financials/FinancialsTrajectoryChart";
import { MarginsTrajectoryChart } from "../financials/MarginsTrajectoryChart";
import { FCFTrajectoryChart } from "../financials/FCFTrajectoryChart";
import { CapitalReturnChart } from "../financials/CapitalReturnChart";
import { BalanceSheetTrajectoryChart } from "../financials/BalanceSheetTrajectoryChart";
import { SegmentRevenueDonut } from "../financials/SegmentRevenueDonut";
import { SegmentMixTrend } from "../financials/SegmentMixTrend";
import { SegmentRevenueTrend } from "../financials/SegmentRevenueTrend";
import { SegmentOperatingIncomeTrend } from "../financials/SegmentOperatingIncomeTrend";
import { SegmentMarginTrend } from "../financials/SegmentMarginTrend";
import { SegmentCapexTrend } from "../financials/SegmentCapexTrend";
import { InformationalDisclosurePanel } from "../financials/InformationalDisclosurePanel";
import { EarningsQualityCard } from "../financials/EarningsQualityCard";
import { CapitalAllocationCard } from "../financials/CapitalAllocationCard";
import { ForensicsGrid } from "../financials/ForensicsGrid";
import { ManagementContextBand } from "../catalysts/ManagementContextBand";
import { ManagementCredibility } from "../catalysts/ManagementCredibility";
import { GuidanceTrajectoryChart } from "../catalysts/GuidanceTrajectoryChart";
import { TranscriptSignalsPanel } from "../catalysts/TranscriptSignalsPanel";
import { QualityNarrative } from "../quality/QualityNarrative";
import { TechnicalMomentumCard } from "../quality/TechnicalMomentumCard";
import { SupplyChainCard } from "../quality/SupplyChainCard";
import { TabSectionDivider } from "./TabSectionDivider";
import { Section } from "../system/Section";
import { SectionClaim, firstSentence } from "../SectionClaim";
import { useIsMobile } from "@/lib/useIsMobile";
import { useRedesign } from "@/lib/useRedesign";

export type QualityTabProps = {
  data: any;
  forensic?: any | null;
  segments?: any | null;
  financialsHistory?: any | null;
  guidanceTrackRecord?: any | null;
  guidanceTrajectory?: any | null;
  transcriptSignals?: any | null;
  lazyLoad?: (section: LazySection) => void;
  /** 2026-05-16 (Phase I3) — passed through to QualityNarrative for
   *  the `quality_narrative_viewed` PostHog event. Optional; null is
   *  safe (event simply doesn't fire). */
  symbol?: string | null;
};

export function QualityTab({
  data,
  forensic,
  segments,
  financialsHistory,
  guidanceTrackRecord,
  guidanceTrajectory,
  transcriptSignals,
  lazyLoad,
  symbol,
}: QualityTabProps) {
  const isMobile = useIsMobile();
  const rd = useRedesign();

  useEffect(() => {
    if (!lazyLoad) return;
    lazyLoad("segments");
    lazyLoad("forensic");
    lazyLoad("financials_history");
    lazyLoad("guidance_track_record");
    lazyLoad("guidance_trajectory");
    lazyLoad("transcript_signals");
  }, [lazyLoad]);

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const valMetrics = ck?.valuation_metrics || {};
  const priceSnap = research?.price_snapshot || data?.price_snapshot || {};

  // Beat rate from guidance track record (when present)
  const trackRecord = ck?.guidance_track_record || guidanceTrackRecord?.record || null;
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
  const informational = segments?.informational || [];
  const informationalAxis = segments?.informational_axis || null;
  const annual = financialsHistory?.annual || [];

  // Section-presence flags
  const hasScaleGrowth =
    !!priceSnap?.market_cap ||
    !!valMetrics?.market_cap ||
    typeof fcfYield === "number" ||
    typeof forensic?.roic === "number" ||
    typeof valMetrics?.rev_cagr_3y === "number" ||
    typeof valMetrics?.fwd_eps_growth === "number" ||
    typeof forensic?.share_dilution_1y === "number";
  const hasTrajectory = Array.isArray(annual) && annual.length >= 2;
  const hasSegments = latest.length > 0 || Object.keys(history).length > 0;
  const hasInformationalSegments = informational.length > 0;
  const hasEarningsQuality =
    typeof forensic?.accruals_ratio === "number" ||
    typeof forensic?.cash_conversion_ratio === "number" ||
    typeof forensic?.fcf_conversion === "number" ||
    typeof beatRate === "number" ||
    typeof forensic?.earnings_sustainability === "number" ||
    typeof forensic?.receivables_vs_revenue_growth === "number" ||
    !!forensic;
  const hasCapitalAllocation =
    typeof (priceSnap?.div_yield ?? valMetrics?.div_yield) === "number" ||
    typeof forensic?.buyback_yield === "number" ||
    typeof forensic?.capex_intensity === "number" ||
    typeof forensic?.rd_intensity === "number" ||
    typeof forensic?.effective_tax_rate === "number" ||
    !!forensic;
  const hasManagement =
    !!guidanceTrackRecord?.record ||
    !!guidanceTrajectory?.trajectory ||
    !!transcriptSignals?.signals;

  // LA-authored quality narrative. Renders silently absent when missing
  // (old verdict rows before this field shipped, or symbols where LA
  // hasn't re-run yet). When present, sits ABOVE the section dividers
  // as the lede — investors read "what the data shows" first, then
  // scroll into the charts to verify.
  const qualityNarrative = ck?.quality_narrative;
  const runTs = research?.run_ts;

  // Redesign: lead with a one-line plain-English claim (the analyst's own first
  // sentence — faithful, derived from the quality narrative), evidence next,
  // and the full prose demoted to an expandable "the detail" at the end.
  const qualityClaim = rd ? firstSentence(qualityNarrative) : "";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* ─── 0. Verdict-first lede ───────────────────────────── */}
      {rd ? (
        qualityClaim && <SectionClaim text={qualityClaim} />
      ) : (
        <QualityNarrative text={qualityNarrative} runTs={runTs} symbol={symbol} />
      )}

      {/* ─── 1. Scale & growth ──────────────────────────────── */}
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

      {/* ─── 2. Trajectory (consolidated trends over time) ──── */}
      {/* Curated (flowing-brief redesign): growth + quality-of-growth lead;
          the rest (FCF / capital returns / balance sheet) collapse so the
          section reads as a story, not an 11-chart wall. */}
      {hasTrajectory && <TabSectionDivider label="Trajectory" />}
      {hasTrajectory && (
        <>
          <FinancialsTrajectoryChart data={financialsHistory} />
          <MarginsTrajectoryChart data={financialsHistory} />
          <Section
            title="More financial detail"
            subtitle="Free cash flow, capital returns, balance sheet over time"
            collapsible
            gap={18}
          >
            <FCFTrajectoryChart data={financialsHistory} />
            <CapitalReturnChart data={financialsHistory} />
            <BalanceSheetTrajectoryChart data={financialsHistory} />
          </Section>
        </>
      )}

      {/* ─── 3. Segment composition ─────────────────────────── */}
      {/* The donut answers "where do profits come from?" at a glance; the
          five per-segment trend charts collapse behind "Segment detail". */}
      {hasSegments && <TabSectionDivider label="Segment composition" />}
      {hasSegments && (
        <>
          <SegmentRevenueDonut segments={latest} />
          <Section
            title="Segment detail"
            subtitle="Mix, revenue, operating income, margins and capex by segment"
            collapsible
            gap={18}
          >
            <SegmentMixTrend history={history} />
            <SegmentRevenueTrend history={history} />
            <SegmentOperatingIncomeTrend history={history} />
            <SegmentMarginTrend history={history} />
            <SegmentCapexTrend history={history} />
          </Section>
        </>
      )}

      {/* ─── 3b. Additional disclosure (informational axis) ──── */}
      {/* Renders ONLY when the company discloses an alternate-axis
          revenue cut in MD&A that isn't a reportable segment under
          ASC 280 — TSM technology nodes, BABA platform mix, etc.
          Sits below reportable segments as a complement, never a
          replacement. */}
      {hasInformationalSegments && <TabSectionDivider label="Additional disclosure" />}
      {hasInformationalSegments && (
        <InformationalDisclosurePanel rows={informational} axis={informationalAxis} />
      )}

      {/* ─── 4. Earnings quality (forensic + accruals) ──────── */}
      {hasEarningsQuality && <TabSectionDivider label="Earnings quality" />}
      {hasEarningsQuality && (
        <>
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
          <ForensicsGrid forensic={forensic} />
        </>
      )}

      {/* ─── 4b. Price momentum signals ─────────────────────── */}
      {data?.advanced_technicals && (
        <>
          <TabSectionDivider label="Price momentum signals" />
          <TechnicalMomentumCard
            technicals={data?.advanced_technicals}
            gated={data?.gated}
          />
        </>
      )}

      {/* ─── 4c. Supply-chain concentration ─────────────────── */}
      {data?.supply_chain?.concentration_risk && (
        <>
          <TabSectionDivider label="Supply-chain concentration" />
          <SupplyChainCard
            supplyChain={data?.supply_chain}
            symbol={symbol || data?.symbol || ""}
            gated={data?.gated}
          />
        </>
      )}

      {/* ─── 5. Capital allocation ──────────────────────────── */}
      {hasCapitalAllocation && <TabSectionDivider label="Capital allocation" />}
      {hasCapitalAllocation && (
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
      )}

      {/* ─── 6. Management execution ────────────────────────── */}
      {/* Pulled up from the Catalysts tab. Guidance track record +
          trajectory + latest call signals all answer "does management
          deliver?" — naturally pairs with forensics + capital allocation
          above as the unified quality story. */}
      {hasManagement && <TabSectionDivider label="Management execution" />}
      {hasManagement && (
        <>
          <ManagementContextBand
            record={guidanceTrackRecord?.record}
            trajectory={guidanceTrajectory?.trajectory}
          />
          <ManagementCredibility record={guidanceTrackRecord?.record} />
          <GuidanceTrajectoryChart
            trajectory={guidanceTrajectory?.trajectory}
            latestTranscript={transcriptSignals?.signals}
          />
          <TranscriptSignalsPanel signals={transcriptSignals?.signals} />
        </>
      )}

      {/* ─── The detail (redesign) — full analyst quality read, collapsed ─── */}
      {/* The claim above leads; the charts are the evidence; the analyst's full
          prose sits here on demand so the default read stays tight. */}
      {rd && qualityNarrative && (
        <Section title="The detail — analyst's quality read" collapsible defaultCollapsed>
          <QualityNarrative text={qualityNarrative} runTs={runTs} symbol={symbol} />
        </Section>
      )}
    </div>
  );
}
