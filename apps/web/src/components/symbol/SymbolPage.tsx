"use client";

/**
 * SymbolPage — the single flowing research brief (2026-06-23 redesign).
 *
 * Replaces the old hero + 4-tab structure with ONE scrollable narrative —
 * Overview → Why → How it's valued → Business quality → What's next — and a
 * sticky SectionRail that scroll-spies + jumps. Each section is a rail anchor
 * (`data-rail-section`) with an inline [Ask]/[Challenge] affordance, so the
 * brief reads as one analyst story and every part leads back to the chat.
 * ETF / IPO symbols keep their dedicated bodies.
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
import { IdeaLab } from "./lab/IdeaLab";
import { useRedesign } from "@/lib/useRedesign";
import { ExportMemoButton } from "./ExportMemoButton";
import { AnalysisProgressPanel } from "./hero/AnalysisProgressPanel";
import {
  SectionRail,
  BRIEF_RAIL_SECTIONS,
  scrollToSection,
  readSectionFromHash,
  readAreaFromHash,
} from "./SectionRail";
import { SectionActions, type ChallengeItem } from "./SectionActions";
import { LazyMount } from "./LazyMount";
import { ScenariosTab } from "./tabs/ScenariosTab";
import { ValuationTab } from "./tabs/ValuationTab";
import { QualityTab } from "./tabs/QualityTab";
import { CatalystsTab } from "./tabs/CatalystsTab";
import { SourcesIndependencePanel } from "./shared/SourcesIndependencePanel";
import { AreaNav, type SymbolArea, type AreaNavItem } from "./areas/AreaNav";
import { StreetArea } from "./areas/StreetArea";
import { CompanyArea } from "./areas/CompanyArea";
import { SourcesArea } from "./areas/SourcesArea";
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

// One flowing section: a rail anchor (data-rail-section) + a sentence-case
// header with inline Ask/Challenge, + the section body (optionally deferred).
function FlowSection({
  id,
  label,
  title,
  symbol,
  onAskDawo,
  challenges,
  lazy,
  children,
}: {
  id: string;
  label: string;
  title: string;
  symbol: string;
  onAskDawo?: (prompt: string) => void;
  challenges?: ChallengeItem[];
  lazy?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      data-rail-section={id}
      data-section-label={label}
      style={{ scrollMarginTop: 96, paddingTop: 18, marginTop: 6, borderTop: "1px solid var(--border-soft, var(--border))" }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 12 }}>
        <h2 className="rd-display" style={{ margin: 0 }}>{title}</h2>
        {onAskDawo && (
          <SectionActions sectionId={id} label={label} symbol={symbol} onAskDawo={onAskDawo} challenges={challenges} />
        )}
      </div>
      {lazy ? <LazyMount>{children}</LazyMount> : children}
    </div>
  );
}

const CHALLENGES: Record<string, ChallengeItem[]> = {
  why: [
    { label: "Argue the bear", prompt: "" },
    { label: "What would flip you to NEGATIVE?", prompt: "" },
    { label: "Where could you be wrong?", prompt: "" },
  ],
  valuation: [
    { label: "Why these method weights?", prompt: "" },
    { label: "What's priced in at today's price?", prompt: "" },
    { label: "Which assumption matters most?", prompt: "" },
  ],
  quality: [
    { label: "Is the earnings quality real?", prompt: "" },
    { label: "Any accounting red flags?", prompt: "" },
    { label: "Does management deliver?", prompt: "" },
  ],
  next: [
    { label: "What's the single biggest risk?", prompt: "" },
    { label: "What would flip you to NEGATIVE?", prompt: "" },
    { label: "Which catalyst matters most?", prompt: "" },
  ],
};
// Fill in the prompt strings from the label (keeps SectionActions' grounded form).
function challengesFor(sectionId: string, symbol: string, label: string): ChallengeItem[] {
  const base = CHALLENGES[sectionId];
  if (!base) return [];
  return base.map((c) => ({
    label: c.label,
    prompt: `On ${symbol}'s ${label}: ${c.label.replace(/\?$/, "")}? Be specific and cite the evidence.`,
  }));
}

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

  // Hero price chart needs past earnings + guidance for its event dots.
  useEffect(() => {
    lazyLoad("earnings_history");
    lazyLoad("guidance_trajectory");
  }, [lazyLoad]);

  // "Your View" — the user's repriced counter-thesis, bubbled up from the
  // Valuation section editors to the hero twin.
  const [yourView, setYourView] = useState<YourViewSummary | null>(null);

  // M1 (redesign / area-nav IA): the per-symbol page gets a top-level AREA NAV
  // — [ Dawo's Brief | Street | Company | Sources ]. The identity header is
  // persistent above the nav; each area is a focused sibling surface; the Idea
  // Lab is entered FROM the Brief's valuation read (a `labOpen` overlay), not a
  // top-level area. Flag-off: there is no nav, no areas, no Lab — the brief
  // renders exactly as today (this whole layer is dormant).
  const rd = useRedesign();
  const [activeArea, setActiveArea] = useState<SymbolArea>("brief");
  // The Idea Lab overlay (the play surface) — opened from the Brief's read-only
  // valuation "Open the Idea Lab →" entry or the hero "Adjust" CTA.
  const [labOpen, setLabOpen] = useState(false);

  // The single scroll container for the flowing brief (drives the scroll-spy).
  const tabContentRef = useRef<HTMLDivElement | null>(null);

  const isIpo = !!(data as any)?.is_ipo;
  const status = (data as any)?.status;
  // The flowing brief renders only for resolved equities (not ETF/IPO/pending).
  const ready = !loading && status !== "pending" && !isEtf && !isIpo;

  const { lastNavigate, consumeNavigate, setActiveContext } = usePanelCommand();

  // Scroll-spy → activeContext (which section is being read). Desktop-only.
  useSectionSpy(symbol, tabContentRef, ready);
  useEffect(() => () => setActiveContext(null), [setActiveContext]);

  // Hero "Adjust the assumptions" CTA / Your-View "Adjust" → open the Idea Lab
  // overlay under the redesign (the play surface); flag-off keeps the original
  // behaviour of scrolling to the brief's inline Valuation editors.
  const goCustomize = useCallback(() => {
    if (rd) {
      setLabOpen(true);
    } else {
      scrollToSection("valuation");
    }
  }, [rd]);

  // Deep-link / hash → section: on mount + hashchange, map a legacy tab hash to
  // the flowing section and scroll there (rAF so layout is ready + the bus's
  // user-scroll guard doesn't swallow it).
  //
  // M1 (rd) — the hash also drives the AREA. `#symbol/<T>/company|street|sources`
  // selects that area; a Brief-section seg (valuation/why/next/overview + the
  // legacy aliases) selects the Brief and scrolls. Flag-off keeps the original
  // section-only behaviour (byte-identical).
  useEffect(() => {
    if (!ready) return;
    const apply = () => {
      const hash = typeof window !== "undefined" ? window.location.hash : "";
      if (rd) {
        const resolved = readAreaFromHash(hash);
        if (resolved) {
          setActiveArea(resolved.area);
          // A hash-driven area change closes the Idea Lab overlay (it's entered
          // from the Brief; a deep-link to any area should land on that area).
          setLabOpen(false);
          if (resolved.area === "brief" && resolved.section && resolved.section !== "overview") {
            requestAnimationFrame(() => scrollToSection(resolved.section!));
          }
        }
        return;
      }
      const sec = readSectionFromHash(hash);
      if (sec && sec !== "overview") requestAnimationFrame(() => scrollToSection(sec));
    };
    apply();
    window.addEventListener("hashchange", apply);
    return () => window.removeEventListener("hashchange", apply);
  }, [ready, rd]);

  // M1 (rd) — chat grounding follows the active area. When the user leaves the
  // Brief, the scroll-spy's section-level activeContext no longer applies (the
  // brief isn't on screen), so publish a coarse area label so "what you're
  // reading" tracks the area. On the Brief the scroll-spy owns activeContext.
  useEffect(() => {
    if (!rd || !ready) return;
    if (activeArea === "brief") return; // scroll-spy drives the section context
    const labels: Record<Exclude<SymbolArea, "brief">, string> = {
      street: "the Street consensus",
      company: "the company financials & quality",
      sources: "the sources",
    };
    const label = labels[activeArea as Exclude<SymbolArea, "brief">];
    setActiveContext({ symbol, tab: "thesis", sectionId: activeArea, sectionLabel: label });
  }, [rd, ready, activeArea, symbol, setActiveContext]);

  // Chat → section navigation (replaces the old chat → tab switch). M1 (rd):
  // a section target implies the Brief area, so switch to it first.
  useEffect(() => {
    if (!lastNavigate || lastNavigate.screen !== "symbol") return;
    if (lastNavigate.symbol && lastNavigate.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    consumeNavigate();
    const sec = lastNavigate.tab ? readSectionFromHash(String(lastNavigate.tab)) : null;
    if (sec) {
      if (rd) { setActiveArea("brief"); setLabOpen(false); }
      scrollToSection(sec);
    }
  }, [lastNavigate]); // eslint-disable-line react-hooks/exhaustive-deps

  // Rail greeting — once per (symbol, session) when the verdict resolves.
  const { postGreeting, clearGreetingIfUnengaged, currentSessionId, messages } = useChat();
  const greetedRef = useRef<Set<string>>(new Set());
  const research = (data as any)?.research;
  useEffect(() => {
    if (loading || status === "pending" || !research) return;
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
    postGreeting(g);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol, currentSessionId, research, loading]);

  // Leaving the board: if the user never engaged, drop the stale greeting so the
  // next screen shows its own EmptyState (not a symbol-specific opener). Refs so
  // the unmount closure sees the current symbol/session without re-running.
  const greetCtxRef = useRef({ symbol, currentSessionId });
  greetCtxRef.current = { symbol, currentSessionId };
  useEffect(() => () => {
    clearGreetingIfUnengaged();
    // Forget the de-dup key so returning to this board re-posts a fresh greeting.
    greetedRef.current.delete(`${greetCtxRef.current.symbol}:${greetCtxRef.current.currentSessionId}`);
  }, [clearGreetingIfUnengaged]);

  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }
  if (status === "pending") {
    return (
      <AnalysisProgressPanel
        symbol={symbol}
        reanalysis={reanalysis}
        triggerReanalysis={triggerReanalysis}
        progress={progress}
      />
    );
  }

  // The do-now action cluster (Adjust / Export / Compare) — shared by the
  // flag-off brief and the rd Brief area. Identical markup either way.
  const actionCluster = (
    <div style={{ padding: "10px 0 4px" }}>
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
  );

  // ─── Flag-OFF / ETF / IPO: today's exact structure (byte-identical). ──────
  // The full hero (slot="full") in the overview anchor, then ETF/IPO bodies or
  // the flowing 5-section brief. The rd path below is a separate subtree.
  if (!rd || isEtf || isIpo) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
        {/* ───────────────── Overview (the call) ───────────────── */}
        <div data-rail-section="overview" data-section-label="Overview" style={{ scrollMarginTop: 96 }}>
          <SymbolHero
            symbol={symbol}
            data={data}
            priceSeries={priceSeries}
            priceSeriesError={priceSeriesError}
            holding={holding}
            onCatalystClick={() => scrollToSection("next")}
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
        </div>

        {isEtf ? (
          <div style={{ paddingTop: 12, scrollMarginTop: 96 }}>
            <EtfBody symbol={symbol} etfData={etfData} />
          </div>
        ) : isIpo ? (
          <div style={{ paddingTop: 12, scrollMarginTop: 96 }}>
            <IpoSymbolBody research={(data as any).research} onAskDawo={onAskDawo} />
          </div>
        ) : (
          <>
            {actionCluster}

            {/* ───────────────── Section rail (sticky) ───────────────── */}
            <SectionRail />

            {/* ───────────────── The flowing brief ───────────────── */}
            <div ref={tabContentRef} style={{ paddingTop: 4 }}>
              <FlowSection id="why" label="the thesis" title="Why" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("why", symbol, "the thesis")}>
                <ScenariosTab data={data} held={held} symbol={symbol} onAskDawo={onAskDawo} />
              </FlowSection>

              <FlowSection id="valuation" label="the valuation" title="How it's valued" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("valuation", symbol, "the valuation")}>
                <ValuationTab data={data} lazyLoad={lazyLoad} symbol={symbol} onAskDawo={onAskDawo} autoExpand onYourViewChange={setYourView} />
              </FlowSection>

              <FlowSection id="quality" label="the business quality" title="Business quality" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("quality", symbol, "the business quality")} lazy>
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
              </FlowSection>

              <FlowSection id="next" label="the catalysts & risks" title="What's next" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("next", symbol, "the catalysts & risks")} lazy>
                <CatalystsTab
                  data={data}
                  catalystsPlus={catalystsPlus}
                  filingRisks={filingRisks}
                  filingOpportunities={filingOpportunities}
                  lazyLoad={lazyLoad}
                  symbol={symbol}
                />
              </FlowSection>

              {/* Sources — the canonical home for the full evidence cards, moved
                  out of the Why section into its own dedicated end section (with a
                  6th rail tab) so it no longer sits expanded mid-brief. Renders
                  only when the ledger is present. No Ask/Challenge — it's the
                  evidence layer, not a discussion beat. */}
              {(data?.evidence_provenance || data?.evidence_buckets) && (
                <FlowSection id="sources" label="the sources" title="Sources" symbol={symbol}>
                  <SourcesIndependencePanel
                    ledger={data.evidence_provenance}
                    buckets={data.evidence_buckets}
                    embedded
                  />
                </FlowSection>
              )}
            </div>
          </>
        )}
      </div>
    );
  }

  // ─── Flag-ON, equity (the area-nav IA). ──────────────────────────────────
  // Persistent identity header → AreaNav → active area. The Idea Lab is a
  // full-bleed overlay inside the panel, entered from the Brief's valuation read
  // or the hero "Adjust" CTA.
  const hasEvidence = !!(data?.evidence_provenance || data?.evidence_buckets);
  const areaItems: AreaNavItem[] = [
    { id: "brief", label: "Dawo's Brief", title: "Dawo's research, read top-to-bottom", enabled: true },
    { id: "street", label: "Street", title: "The consolidated Wall-Street consensus", enabled: true },
    { id: "company", label: "Company", title: "What the company does + financials & quality", enabled: true },
    { id: "sources", label: "Sources", title: "The evidence-independence ledger", enabled: hasEvidence },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      {/* Persistent identity/price header — above the nav, on every area. */}
      <SymbolHero
        symbol={symbol}
        data={data}
        priceSeries={priceSeries}
        priceSeriesError={priceSeriesError}
        holding={holding}
        onCatalystClick={() => { setActiveArea("brief"); scrollToSection("next"); }}
        onRefresh={onRefresh}
        onClose={onClose}
        earningsHistory={earningsHistory}
        guidanceTrajectory={guidanceTrajectory}
        reanalysis={reanalysis}
        triggerReanalysis={triggerReanalysis}
        progress={progress}
        yourView={yourView}
        onAdjustYourView={goCustomize}
        slot="header"
      />

      <AreaNav
        active={activeArea}
        onChange={(a) => {
          setActiveArea(a);
          // Selecting any area tab leaves the Idea Lab overlay.
          setLabOpen(false);
          if (a === "brief") requestAnimationFrame(() => scrollToSection("overview"));
        }}
        items={areaItems}
      />

      {/* Idea Lab overlay — full-bleed inside the panel; the Brief stays mounted
          beneath. Entered from the Brief's "Open the Idea Lab →" / hero "Adjust". */}
      {labOpen ? (
        <div className="rd-motion" style={{ paddingTop: 8 }}>
          <button
            type="button"
            onClick={() => setLabOpen(false)}
            title="Back to the Brief"
            style={{
              display: "inline-flex", alignItems: "center", gap: 6,
              background: "var(--card2)", color: "var(--text)",
              border: "1px solid var(--border)", borderRadius: 8,
              padding: "6px 12px", fontSize: "0.8rem", fontWeight: 600,
              cursor: "pointer", fontFamily: "inherit", marginBottom: 4,
            }}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>
            Back to the Brief
          </button>
          <IdeaLab symbol={symbol} data={data} lazyLoad={lazyLoad} onAskDawo={onAskDawo} onYourViewChange={setYourView} />
        </div>
      ) : activeArea === "brief" ? (
        <>
          {/* Overview anchor — the hero BODY (chart … SuperinvestorLine). */}
          <div data-rail-section="overview" data-section-label="Overview" style={{ scrollMarginTop: 96, paddingTop: 8 }}>
            <SymbolHero
              symbol={symbol}
              data={data}
              priceSeries={priceSeries}
              priceSeriesError={priceSeriesError}
              holding={holding}
              onCatalystClick={() => scrollToSection("next")}
              onRefresh={onRefresh}
              onClose={onClose}
              earningsHistory={earningsHistory}
              guidanceTrajectory={guidanceTrajectory}
              reanalysis={reanalysis}
              triggerReanalysis={triggerReanalysis}
              progress={progress}
              yourView={yourView}
              onAdjustYourView={goCustomize}
              slot="body"
            />
          </div>

          {actionCluster}

          {/* Within-Brief rail (sticky) — only the Brief's own sections. */}
          <SectionRail sections={BRIEF_RAIL_SECTIONS} />

          <div ref={tabContentRef} style={{ paddingTop: 4 }}>
            <FlowSection id="why" label="the thesis" title="Why" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("why", symbol, "the thesis")}>
              <ScenariosTab data={data} held={held} symbol={symbol} onAskDawo={onAskDawo} />
            </FlowSection>

            <FlowSection id="valuation" label="the valuation" title="How it's valued" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("valuation", symbol, "the valuation")}>
              {/* Read-only in the Brief — the Idea Lab is the sole edit surface.
                  M5 — wire onYourViewChange so a SAVED model rehydrates and lights
                  the Brief hero's ThreeWayCompare "You" curve (ValuationTab's
                  savedEdits→compare→bubble runs regardless of readOnly). */}
              <ValuationTab data={data} lazyLoad={lazyLoad} symbol={symbol} onAskDawo={onAskDawo} readOnly onOpenLab={() => setLabOpen(true)} onYourViewChange={setYourView} />
            </FlowSection>

            <FlowSection id="next" label="the catalysts & risks" title="What's next" symbol={symbol} onAskDawo={onAskDawo} challenges={challengesFor("next", symbol, "the catalysts & risks")} lazy>
              <CatalystsTab
                data={data}
                catalystsPlus={catalystsPlus}
                filingRisks={filingRisks}
                filingOpportunities={filingOpportunities}
                lazyLoad={lazyLoad}
                symbol={symbol}
              />
            </FlowSection>
          </div>
        </>
      ) : activeArea === "street" ? (
        <StreetArea symbol={symbol} data={data} />
      ) : activeArea === "company" ? (
        <CompanyArea
          symbol={symbol}
          data={data}
          forensic={forensic}
          segments={segments}
          financialsHistory={financialsHistory}
          guidanceTrackRecord={guidanceTrackRecord}
          guidanceTrajectory={guidanceTrajectory}
          transcriptSignals={transcriptSignals}
          lazyLoad={lazyLoad}
        />
      ) : (
        <SourcesArea data={data} />
      )}
    </div>
  );
}
