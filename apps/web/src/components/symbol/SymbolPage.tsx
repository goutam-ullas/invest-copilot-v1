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

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { LoadingState } from "@/components/shared/LoadingState";
import { normalizeHolding, type HoldingSnapshot } from "@/lib/signals";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import { useSymbolData } from "./useSymbolData";
import { SymbolHero } from "./hero/SymbolHero";
import { ExportMemoButton } from "./ExportMemoButton";
import { AnalysisProgressPanel } from "./hero/AnalysisProgressPanel";
import { TabBar, useHashTab } from "./tabs/TabBar";
// 2026-05-15 IA redesign: 5 tabs collapsed to 3. ScenariosTab replaces
// ThesisTab (and absorbs the LA-authored downside from RisksTab);
// ValuationTab absorbs FinancialsTab content; CatalystsTab absorbs
// filing-extracted risks + opportunities.
import { ScenariosTab } from "./tabs/ScenariosTab";
import { ValuationTab } from "./tabs/ValuationTab";
import { QualityTab } from "./tabs/QualityTab";
import { CatalystsTab } from "./tabs/CatalystsTab";
import { EtfBody } from "./EtfBody";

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
    priceSeriesError,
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
    financialsHistory,
    reanalysis,
    triggerReanalysis,
    progress,
    isEtf,
    etfData,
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

  // Phase X — scroll tab content to the top when the user clicks a
  // different tab. Without this, switching from a long Thesis tab
  // (where the user might be scrolled mid-content) to Valuation
  // lands the new tab mid-view. We scroll the tab content section
  // to the TOP of the viewport (just below the sticky tab bar).
  const tabContentRef = useRef<HTMLDivElement | null>(null);
  const isInitialMountRef = useRef(true);
  const handleTabChange = useCallback(
    (next: typeof tab) => {
      setTab(next);
      // Defer the scroll a tick so the DOM has rendered the new tab
      // content before we measure / scroll to it.
      requestAnimationFrame(() => {
        const el = tabContentRef.current;
        if (!el) return;
        // `block: "start"` aligns the top of the section to the top
        // of the scroll container's visible area. The sticky tab bar
        // remains visible above.
        el.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    },
    [setTab],
  );

  // On initial mount (or hash-sync entry), don't scroll — the user
  // arrives at the top of the page and should see the hero first.
  useEffect(() => {
    isInitialMountRef.current = false;
  }, []);

  // Panel sketchboard — chat can navigate to a specific tab
  const { lastNavigate, consumeNavigate } = usePanelCommand();
  useEffect(() => {
    if (!lastNavigate || lastNavigate.screen !== "symbol") return;
    if (lastNavigate.symbol && lastNavigate.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    consumeNavigate();
    const targetTab = lastNavigate.tab;
    if (targetTab && targetTab !== tab) {
      handleTabChange(targetTab as typeof tab);
    }
  }, [lastNavigate]);

  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }
  // Phase A (2026-05-20) — replaced static "Refresh shortly" LoadingState
  // with the polling-aware AnalysisProgressPanel. useSymbolData seeds the
  // reanalysis state machine to "polling" when the initial response is
  // status:"pending", which both shows the live elapsed-time UI here and
  // makes the page auto-refresh when the verdict lands (no manual reload).
  if ((data as any)?.status === "pending") {
    return (
      <AnalysisProgressPanel
        symbol={symbol}
        reanalysis={reanalysis}
        triggerReanalysis={triggerReanalysis}
        progress={progress}
      />
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      {/* ───────────────── Hero ───────────────── */}
      <SymbolHero
        symbol={symbol}
        data={data}
        priceSeries={priceSeries}
        priceSeriesError={priceSeriesError}
        holding={holding}
        onCatalystClick={() => handleTabChange("catalysts")}
        onRefresh={onRefresh}
        onClose={onClose}
        earningsHistory={earningsHistory}
        guidanceTrajectory={guidanceTrajectory}
        reanalysis={reanalysis}
        triggerReanalysis={triggerReanalysis}
        progress={progress}
      />

      {/* For ETFs, the equity tabs (Thesis/Valuation/Risks/Catalysts/
          Financials) render mostly empty because the backing data —
          DCF, Item 1A, transcripts, segments, forensic — does not
          apply. Render an ETF-specific body instead. */}
      {isEtf ? (
        <div ref={tabContentRef} style={{ paddingTop: 12, scrollMarginTop: 96 }}>
          <EtfBody symbol={symbol} etfData={etfData} />
        </div>
      ) : (
        <>
          {/* Export the analyst verdict as a portable memo (the "save to
              your world" file bridge). Sits between hero and tabs. */}
          <div style={{ padding: "8px 0 4px" }}>
            <ExportMemoButton symbol={symbol} />
          </div>

          {/* ───────────────── Tab bar (sticky) ───────────────── */}
          <TabBar active={tab} onChange={handleTabChange} />

          {/* ───────────────── Tab content ───────────────── */}
          {/* Phase X — scrollMarginTop offsets the scrollIntoView() target
              so the first row of tab content lands BELOW the sticky tab bar
              (top: 44 back-bar + ~44 tab bar height). */}
          <div ref={tabContentRef} style={{ paddingTop: 12, scrollMarginTop: 96 }}>
            {tab === "thesis" && (
              <ScenariosTab data={data} held={held} symbol={symbol} />
            )}
            {tab === "valuation" && (
              <ValuationTab data={data} lazyLoad={lazyLoad} symbol={symbol} onAskDawo={onAskDawo} />
            )}
            {tab === "quality" && (
              <QualityTab
                data={data}
                forensic={forensic}
                segments={segments}
                financialsHistory={financialsHistory}
                guidanceTrackRecord={guidanceTrackRecord}
                guidanceTrajectory={guidanceTrajectory}
                transcriptSignals={transcriptSignals}
                lazyLoad={lazyLoad}
                symbol={symbol}
              />
            )}
            {tab === "catalysts" && (
              <CatalystsTab
                data={data}
                catalystsPlus={catalystsPlus}
                filingRisks={filingRisks}
                filingOpportunities={filingOpportunities}
                lazyLoad={lazyLoad}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}

