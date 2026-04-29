"use client";

/**
 * SymbolPage — Phase 7 top-level orchestrator for the per-symbol page.
 *
 * Owns:
 *   - The hero (SymbolHero: identity + compass + verdict)
 *   - The tab bar (5 tabs; PR1 only Thesis renders content)
 *   - Per-tab content. PR1 drops the legacy SymbolCard body under Thesis
 *     unchanged. PR2+ replaces each tab with its own dedicated content.
 *
 * Kept in one file for PR1 so review is easy; expect this to thin out
 * as each tab gets its own component in subsequent PRs.
 */

import React, { useEffect, useMemo, useState } from "react";
import { LoadingState } from "@/components/shared/LoadingState";
import { normalizeHolding, type HoldingSnapshot } from "@/lib/signals";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import { useSymbolData } from "./useSymbolData";
import { SymbolHero } from "./hero/SymbolHero";
import { TabBar, useHashTab } from "./tabs/TabBar";
import { ThesisTab } from "./tabs/ThesisTab";
import { ValuationTab } from "./tabs/ValuationTab";
import { RisksTab } from "./tabs/RisksTab";
import { CatalystsTab } from "./tabs/CatalystsTab";
import { FinancialsTab } from "./tabs/FinancialsTab";

type Props = {
  symbol: string;
  holdingData?: any | null;
  context?: ResearchContext | null;
  onAskDawo?: (prompt: string) => void;
  onRefresh?: () => void;
  onClose?: () => void;
};

export function SymbolPage({
  symbol,
  holdingData,
  context,
  onAskDawo,
  onRefresh,
  onClose,
}: Props) {
  const holding: HoldingSnapshot | null = useMemo(
    () => normalizeHolding(holdingData),
    [holdingData],
  );
  const held = holding != null && holding.qty != null;

  const {
    data,
    priceSeries,
    loading,
    lazyLoad,
    filingRisks,
    filingOpportunities,
    transcriptSignals,
    guidanceTrajectory,
    guidanceTrackRecord,
    segments,
    catalystsPlus,
    forensic,
    earningsHistory,
  } = useSymbolData(symbol, held);

  // Phase J2 — the price chart in the hero needs past earnings + guidance
  // direction to render its event-dot overlay. Hero is always visible
  // (no IntersectionObserver gating), so we trigger both lazy-loads on
  // mount. lazyLoad is idempotent — calling it from ThesisTab too is fine.
  useEffect(() => {
    lazyLoad("earnings_history");
    lazyLoad("guidance_trajectory");
  }, [lazyLoad]);

  const [tab, setTab] = useHashTab("thesis");

  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }
  if ((data as any)?.status === "pending") {
    const msg =
      (data as any)?.message ||
      `Running deep analysis for ${symbol} — typically ~2 minutes. Refresh shortly.`;
    return <LoadingState message={msg} variant="card" showProgress />;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      {/* ───────────────── Hero ───────────────── */}
      <SymbolHero
        symbol={symbol}
        data={data}
        priceSeries={priceSeries}
        holding={holding}
        onCatalystClick={() => setTab("catalysts")}
        onRefresh={onRefresh}
        onClose={onClose}
        earningsHistory={earningsHistory}
        guidanceTrajectory={guidanceTrajectory}
      />

      {/* ───────────────── Tab bar (sticky) ───────────────── */}
      <TabBar active={tab} onChange={setTab} />

      {/* ───────────────── Tab content ───────────────── */}
      <div style={{ paddingTop: 12 }}>
        {tab === "thesis" && <ThesisTab data={data} held={held} symbol={symbol} />}
        {tab === "valuation" && <ValuationTab data={data} />}
        {tab === "risks" && (
          <RisksTab
            data={data}
            filingRisks={filingRisks}
            filingOpportunities={filingOpportunities}
            lazyLoad={lazyLoad}
          />
        )}
        {tab === "catalysts" && (
          <CatalystsTab
            catalystsPlus={catalystsPlus}
            guidanceTrackRecord={guidanceTrackRecord}
            guidanceTrajectory={guidanceTrajectory}
            transcriptSignals={transcriptSignals}
            lazyLoad={lazyLoad}
          />
        )}
        {tab === "financials" && (
          <FinancialsTab
            data={data}
            segments={segments}
            forensic={forensic}
            lazyLoad={lazyLoad}
          />
        )}
      </div>
    </div>
  );
}

