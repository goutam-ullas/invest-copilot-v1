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
import type { ResearchContext } from "@/lib/researchContext";
import { useChat } from "@/providers/ChatProvider";
import { useSymbolData } from "./useSymbolData";
import { useSectionSpy } from "./useSectionSpy";
import { buildBoardGreeting } from "./buildBoardGreeting";
import { SymbolHero } from "./hero/SymbolHero";
import type { YourViewSummary } from "./hero/YourViewCard";
import { IdeaLab } from "./lab/IdeaLab";
import { ConsultationPage } from "./consult/ConsultationPage";
import { useRedesign } from "@/lib/useRedesign";
import { ExportMemoButton } from "./ExportMemoButton";
import { AnalysisProgressPanel } from "./hero/AnalysisProgressPanel";
import {
  SectionRail,
  scrollToSection,
  readSectionFromHash,
  readAreaFromHash,
} from "./SectionRail";
import { SectionActions, type ChallengeItem } from "./SectionActions";
import { LazyMount } from "./LazyMount";
import { ValuationTab } from "./tabs/ValuationTab";
import { QualityTab } from "./tabs/QualityTab";
import { CatalystsTab } from "./tabs/CatalystsTab";
import { SourcesIndependencePanel } from "./shared/SourcesIndependencePanel";
import { AreaNav, type SymbolArea, type AreaNavItem } from "./areas/AreaNav";
import { StreetArea } from "./areas/StreetArea";
import { CompanyArea } from "./areas/CompanyArea";
import { SourcesArea } from "./areas/SourcesArea";
import { EtfBody } from "./EtfBody";
import { DemandComposition } from "./DemandComposition";
import { forwardDemand } from "@/lib/client";
import type { ForwardDemand } from "@/lib/types";
import type { DecisionPathIntent } from "@/lib/planDecisionIntent";
import { ArrowLeft } from "lucide-react";

type Props = {
  symbol: string;
  holdingData?: any | null;
  context?: ResearchContext | null;
  onAskDawo?: (prompt: string) => void;
  onRefresh?: () => void;
  onClose?: () => void;
  onCompare?: (symbols: string[]) => void;
  onDecisionAction?: (intent: DecisionPathIntent) => void;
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

function DecisionResearchBar({
  context,
  symbol,
  onClose,
  onAskDawo,
}: {
  context?: ResearchContext | null;
  symbol: string;
  onClose?: () => void;
  onAskDawo?: (prompt: string) => void;
}) {
  const decision = context?.decision;
  if (!decision) return null;
  const target = decision.target_weight == null ? null : `${(decision.target_weight * 100).toFixed(0)}%`;
  return (
    <div
      data-decision-research-context
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        gap: 12,
        flexWrap: "wrap",
        padding: "10px 12px",
        borderBottom: "1px solid var(--accent-border, var(--border))",
        background: "var(--accent-bg, var(--card2))",
      }}
    >
      <div style={{ display: "grid", gap: 2, minWidth: 220, flex: "1 1 420px" }}>
        <span style={{ fontSize: "0.68rem", fontWeight: 760, color: "var(--accent-text)", textTransform: "uppercase" }}>
          Evidence for your active decision
        </span>
        <span style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.45 }}>
          {decision.question}{target ? ` Current target: ${target}.` : ""}
        </span>
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        {onAskDawo && (
          <button
            type="button"
            onClick={() => onAskDawo(`For my active ${symbol} decision, answer this question using the portfolio target and this sourced read: ${decision.question}`)}
            style={decisionContextButton}
          >
            Ask about this evidence
          </button>
        )}
        {onClose && (
          <button type="button" onClick={onClose} style={decisionContextButton}>
            <ArrowLeft size={14} aria-hidden />
            Return to Decisions
          </button>
        )}
      </div>
    </div>
  );
}

const decisionContextButton: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 6,
  appearance: "none",
  border: "1px solid var(--accent-border, var(--border))",
  borderRadius: 8,
  background: "var(--card)",
  color: "var(--accent-text)",
  padding: "6px 9px",
  font: "inherit",
  fontSize: "0.75rem",
  fontWeight: 700,
  cursor: "pointer",
};

export function SymbolPage({
  symbol,
  holdingData,
  context,
  onAskDawo,
  onRefresh,
  onClose,
  onCompare,
  onDecisionAction,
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

  // Forward sector demand (real-economy depth program) — the headline industry
  // demand decomposed into named end-markets, rendered as the Brief's "What's
  // driving demand" section. soft404 → null when the symbol has no mapped
  // industry / no decomposition yet, so the section simply doesn't mount.
  const [fwd, setFwd] = useState<ForwardDemand | null>(null);
  useEffect(() => {
    let alive = true;
    setFwd(null);
    forwardDemand(symbol)
      .then((r) => { if (alive) setFwd(r); })
      .catch(() => { if (alive) setFwd(null); });
    return () => { alive = false; };
  }, [symbol]);
  const hasDemandMix = !!(
    fwd?.industry_demand_supply?.demand_composition?.components?.length ||
    fwd?.industry_demand_supply?.margin_composition?.bridge?.length
  );

  // M1 (redesign / area-nav IA): the per-symbol page gets a top-level AREA NAV
  // — [ Dawo's Brief | Your View | Street | Company | Sources ]. The identity
  // header is persistent above the nav; each area is a focused sibling surface.
  // The Idea Lab (the play surface) is its own tab, also reachable from the
  // Brief's read-only valuation "Open the Idea Lab →" entry / the hero "Adjust"
  // CTA. Flag-off: there is no nav, no areas, no Lab — the brief renders exactly
  // as today (this whole layer is dormant).
  const rd = useRedesign();
  const [activeArea, setActiveArea] = useState<SymbolArea>("brief");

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
  // tab under the redesign (the play surface); flag-off keeps the original
  // behaviour of scrolling to the brief's inline Valuation editors.
  const goCustomize = useCallback(() => {
    if (rd) {
      setActiveArea("lab");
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
      lab: "Your View (the valuation playground)",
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
      if (rd) { setActiveArea("brief"); }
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
          <DecisionResearchBar context={context} symbol={symbol} onClose={onClose} onAskDawo={onAskDawo} />
        </div>

      </div>
    );
  }

  // ─── Flag-ON, equity (the area-nav IA). ──────────────────────────────────
  // Persistent identity header → AreaNav → active area. The Idea Lab is a
  // full-bleed overlay inside the panel, entered from the Brief's valuation read
  // or the hero "Adjust" CTA.
  const hasEvidence = !!(data?.evidence_provenance || data?.evidence_buckets);
  // The Idea Lab needs a model to play with (scenario frame). Hidden otherwise
  // (legacy/thin rows) so it's never a dead tab.
  const hasModel = !!((data as any)?.scenario_detail?.modeling_frame);
  const areaItems: AreaNavItem[] = [
    { id: "brief", label: "Dawo's Brief", title: "Dawo's research, read top-to-bottom", enabled: true },
    { id: "lab", label: "Your View", title: "Play with the valuation — build your own view", enabled: hasModel },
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
        onCatalystClick={() => { setActiveArea("brief"); scrollToSection("watch"); }}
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

      <DecisionResearchBar context={context} symbol={symbol} onClose={onClose} onAskDawo={onAskDawo} />

      <AreaNav
        active={activeArea}
        onChange={(a) => {
          setActiveArea(a);
          if (a === "brief") requestAnimationFrame(() => scrollToSection("overview"));
        }}
        items={areaItems}
      />

      {activeArea === "brief" ? (
        <>
          {/* The consultation (driver-model plan, Phase 4): seven questions in
              order, every number from the driver table or the user's own
              capture. The hero HEADER above (chart, identity, position) stays;
              the hero BODY (verdict-era ledes and cards) is gone from this page.
              Depth the old sections carried -- the valuation methods, the
              catalysts, the demand composition -- lives under "Show your work". */}
          <div data-rail-section="overview" data-section-label="Overview" style={{ scrollMarginTop: 96, paddingTop: 8 }} />
          <div ref={tabContentRef} style={{ paddingTop: 4 }}>
            <ConsultationPage symbol={symbol} holding={holding} decision={context?.decision} onDecisionAction={onDecisionAction}>
              {actionCluster}
              <LazyMount>
                <div style={{ display: "grid", gap: 14, marginTop: 12 }}>
                  {fwd && <DemandComposition data={fwd} />}
                  <ValuationTab data={data} lazyLoad={lazyLoad} symbol={symbol} onAskDawo={onAskDawo} readOnly onOpenLab={() => setActiveArea("lab")} onYourViewChange={setYourView} />
                  <CatalystsTab
                  data={data}
                  catalystsPlus={catalystsPlus}
                  filingRisks={filingRisks}
                  filingOpportunities={filingOpportunities}
                  lazyLoad={lazyLoad}
                  symbol={symbol}
                  />
                </div>
              </LazyMount>
            </ConsultationPage>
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
      ) : activeArea === "lab" ? (
        <div className="rd-motion" style={{ paddingTop: 8 }}>
          <IdeaLab symbol={symbol} data={data} lazyLoad={lazyLoad} onAskDawo={onAskDawo} onYourViewChange={setYourView} />
        </div>
      ) : (
        <SourcesArea data={data} />
      )}
    </div>
  );
}
