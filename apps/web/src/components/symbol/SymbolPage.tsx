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
import { useChat } from "@/providers/ChatProvider";
import { useSymbolData } from "./useSymbolData";
import { useSectionSpy } from "./useSectionSpy";
import { buildBoardGreeting } from "./buildBoardGreeting";
import { SymbolHero } from "./hero/SymbolHero";
import type { YourViewSummary } from "./hero/YourViewCard";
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
import { IpoSymbolBody } from "./IpoSymbolBody";

type Props = {
  symbol: string;
  holdingData?: any | null;
  context?: ResearchContext | null;
  onAskDawo?: (prompt: string) => void;
  onRefresh?: () => void;
  onClose?: () => void;
  onCompare?: (symbols: string[]) => void;
};

export function SymbolPage({
  symbol,
  holdingData,
  context,
  onAskDawo,
  onRefresh,
  onClose,
  onCompare,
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
  // Hero "Adjust the assumptions" CTA opens the Valuation tab with the
  // interactive editors auto-expanded (see goCustomize below).
  const [autoExpandValuation, setAutoExpandValuation] = useState(false);
  // "Your View" — the user's repriced counter-thesis, bubbled up from the
  // Valuation tab editors to the hero twin.
  const [yourView, setYourView] = useState<YourViewSummary | null>(null);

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

  // Hero "Adjust the assumptions" CTA → jump to the Valuation tab with the
  // interactive editors (method weights, scenario odds, assumption sliders)
  // auto-expanded, so the user lands directly on a model they can drive.
  const goCustomize = useCallback(() => {
    setAutoExpandValuation(true);
    handleTabChange("valuation");
  }, [handleTabChange]);

  // On initial mount (or hash-sync entry), don't scroll — the user
  // arrives at the top of the page and should see the hero first.
  useEffect(() => {
    isInitialMountRef.current = false;
  }, []);

  // Panel sketchboard — chat can navigate to a specific tab
  const { lastNavigate, consumeNavigate, setActiveContext } = usePanelCommand();

  // Unified analyst workspace — tell the chat rail which section the user is
  // reading (scroll-spy, desktop-only). Clear it when leaving the board so the
  // rail doesn't stay pinned to a stale symbol/section.
  useSectionSpy(symbol, tab, tabContentRef);
  useEffect(() => () => setActiveContext(null), [setActiveContext]);

  // Rail greeting — when a board opens and its verdict resolves, the analyst
  // posts a templated opener (call + what the Street misses + suggested moves)
  // so research starts mid-conversation. Fire once per (symbol, session); skip
  // if the user has already messaged about this symbol in the session.
  const { postGreeting, currentSessionId, messages } = useChat();
  const greetedRef = useRef<Set<string>>(new Set());
  const research = (data as any)?.research;
  useEffect(() => {
    if (loading || (data as any)?.status === "pending" || !research) return;
    const key = `${symbol}:${currentSessionId}`;
    if (greetedRef.current.has(key)) return;
    const alreadyDiscussed = messages.some(
      (m: any) => m?.type === "user" && typeof m.content === "string" &&
        m.content.toUpperCase().includes(symbol.toUpperCase()),
    );
    if (alreadyDiscussed) { greetedRef.current.add(key); return; }
    const g = buildBoardGreeting(symbol, research, context);
    if (!g) return;
    greetedRef.current.add(key);
    postGreeting(g.text, g.chips);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol, currentSessionId, research, loading]);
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

  // A freshly-listed IPO (the read path returns is_ipo + ipo_research): the
  // standard equity tabs have no consensus/forensic/segment data to show, so
  // render the IPO-specific body instead (mirrors the ETF branch).
  const isIpo = !!(data as any)?.is_ipo;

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
        yourView={yourView}
        onAdjustYourView={goCustomize}
      />

      {/* For ETFs, the equity tabs (Thesis/Valuation/Risks/Catalysts/
          Financials) render mostly empty because the backing data —
          DCF, Item 1A, transcripts, segments, forensic — does not
          apply. Render an ETF-specific body instead. */}
      {isEtf ? (
        <div ref={tabContentRef} style={{ paddingTop: 12, scrollMarginTop: 96 }}>
          <EtfBody symbol={symbol} etfData={etfData} />
        </div>
      ) : isIpo ? (
        <div ref={tabContentRef} style={{ paddingTop: 12, scrollMarginTop: 96 }}>
          <IpoSymbolBody research={(data as any).research} onAskDawo={onAskDawo} />
        </div>
      ) : (
        <>
          {/* "Make it yours" — the analysis is a model the user can drive, not
              a fixed report. This accent CTA (+ the signpost line) is the
              first-screen invitation that the discoverability audit found
              missing; it jumps to the Valuation tab with the editors open.
              The export-memo button (the "save to your world" file bridge)
              sits beside it. */}
          <div style={{ padding: "8px 0 4px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                onClick={goCustomize}
                title="Change the assumptions and watch the fair value recalculate live"
                style={{
                  display: "inline-flex", alignItems: "center", gap: 6,
                  background: "var(--accent)", color: "#fff",
                  border: "1px solid var(--accent)", borderRadius: 8,
                  padding: "7px 14px", fontSize: "0.82rem", fontWeight: 600,
                  cursor: "pointer", fontFamily: "inherit",
                }}
              >
                Adjust the assumptions
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
              </button>
              <ExportMemoButton symbol={symbol} />
              {onCompare && (
                <button
                  type="button"
                  onClick={() => onCompare([symbol])}
                  title={`Compare ${symbol} head-to-head with a peer`}
                  style={{
                    display: "inline-flex", alignItems: "center", gap: 6,
                    background: "var(--card2)", color: "var(--text)",
                    border: "1px solid var(--border)", borderRadius: 8,
                    padding: "7px 14px", fontSize: "0.82rem", fontWeight: 600,
                    cursor: "pointer", fontFamily: "inherit",
                  }}
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><line x1="3" y1="6" x2="13" y2="6"/><line x1="3" y1="12" x2="17" y2="12"/><line x1="3" y1="18" x2="10" y2="18"/></svg>
                  Compare
                </button>
              )}
            </div>
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 7, lineHeight: 1.5 }}>
              These are Dawo&apos;s assumptions, not a fixed report — change any of them and the fair value recalculates live.
            </div>
          </div>

          {/* ───────────────── Tab bar (sticky) ───────────────── */}
          <TabBar active={tab} onChange={handleTabChange} />

          {/* ───────────────── Tab content ───────────────── */}
          {/* Phase X — scrollMarginTop offsets the scrollIntoView() target
              so the first row of tab content lands BELOW the sticky tab bar
              (top: 44 back-bar + ~44 tab bar height). */}
          <div ref={tabContentRef} style={{ paddingTop: 12, scrollMarginTop: 96 }}>
            {tab === "thesis" && (
              <ScenariosTab data={data} held={held} symbol={symbol} onAskDawo={onAskDawo} />
            )}
            {tab === "valuation" && (
              <ValuationTab data={data} lazyLoad={lazyLoad} symbol={symbol} onAskDawo={onAskDawo} autoExpand={autoExpandValuation} onYourViewChange={setYourView} />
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

