"use client";

/**
 * OpportunitiesScreen — canonical Research surface.
 *
 * Users arrive here with a company, theme, listing, or candidate set they want
 * to examine. Candidate filters are evidence triage, not recommendations.
 * 2026-05-23: enriched to carry:
 *   - the hybrid search bar (ticker lookup → research; NL phrase → candidate filter
 *     with inline results) — same as Research;
 *   - the richer filter set (channel + sort + sector + deep-only) and
 *     compare mode that previously only lived in Research's "Explore Next".
 */

import { useEffect, useState, useMemo, useCallback } from "react";
import {
  opportunities,
  watchlistGet,
  getMarketRead,
  portfolioEnrichedHoldings,
  portfolioPositions,
  portfolioRiskAnalytics,
  portfolioXray,
  getConvictionCoverage,
  ideasDiscover,
  promoteIdea,
  recordIdeaFeedback,
  getDecisionRecord,
  updateDecisionRecordStatus,
} from "@/lib/client";
import type { Decision, MarketRead } from "@/lib/client";
import { MarketReadCard } from "@/components/screens/MarketReadCard";
import type { UnifiedOpportunity, OpportunitiesResponse, WatchlistItem, EnrichedHolding, IdeaCandidate, IdeaCandidateReason, ConvictionCoverage } from "@/lib/types";
import { IpoPanel } from "@/components/opportunities/IpoPanel";
import { OpportunityCard, type ResearchContext } from "@/components/opportunities/OpportunityCard";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { useChat } from "@/providers/ChatProvider";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { OpportunityFilters, filterAndSortOpportunities } from "@/components/opportunities/OpportunityFilters";
import { ResearchSearchBar, type NlScreenResult } from "@/components/screens/ResearchSearchBar";
import { SectionNav } from "@/components/nav/SectionNav";
import { VIEW_TITLES } from "@/components/views/viewTitles";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { CompareTable } from "@/components/shared/CompareTable";
import { MacroResearchPanel } from "@/components/research/MacroResearchPanel";
import { SectorScorecard } from "@/components/sectors/SectorScorecard";
import { SectorDetailPage } from "@/components/sectors/SectorDetailPage";
import { ThemesSection } from "@/components/themes/ThemesSection";
import { fmtFilterChip, SCREEN_PRESETS } from "@/lib/screenerFilters";
import { buildWorkspaceOrganization, researchReasonForSymbol, type WorkspaceDecisionCandidate, type WorkspaceRead } from "@/lib/workspaceOrganizer";
import { applyDecisionPreferences, applyResearchPreferences, useWorkspacePreferences } from "@/lib/useWorkspacePreferences";
import { trackEvent } from "@/providers/PostHogProvider";
import { makeRankedInsight } from "@/lib/insightPolicy";
import { InsightFeedback } from "@/components/insights/InsightFeedback";
import {
  buildDecisionWatchNotifications,
  decisionRecordSummary,
  primaryDecisionNotification,
  type DecisionWatchNotification,
} from "@/lib/decisionWatch";
import { rememberDecisionWorkspace, type DecisionWorkspaceAction } from "@/lib/decisionWorkspace";
import { fmtCurrencyCompact } from "@/lib/format";
import { useAuth } from "@/providers/AuthProvider";

export type OppView = "ideas" | "themes" | "saved" | "sectors" | "macro" | "ipo";

const RESEARCH_HASH_FOR_VIEW: Record<OppView, string> = {
  ideas: "#research/stocks",
  themes: "#research/themes",
  saved: "#research/saved",
  sectors: "#research/sectors",
  macro: "#research/macro",
  ipo: "#research/ipo",
};

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  // Deep-link landing (legacy #research/watchlist → saved, #research/macro → macro).
  initialView?: OppView;
  // Mobile: each segment is its own drawer menu item, so the in-view segment
  // tab row is hidden and the active segment is driven by `initialView`.
  hideTabs?: boolean;
};

export function OpportunitiesScreen({ onOpenResearch, initialView = "ideas", hideTabs = false }: Props) {
  const { sendMessage: _chatSend, toggleChatDrawer } = useChat();
  const { isHighlighted: panelHighlighted, pinnedResult, lastNavigate, consumeNavigate } = usePanelCommand();
  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    _chatSend(prompt, { screen: "opportunities" });
  }, [_chatSend, toggleChatDrawer]);

  // Panel sketchboard: chat can navigate to a specific view (e.g., sectors)
  useEffect(() => {
    if (!lastNavigate || lastNavigate.screen !== "opportunities") return;
    consumeNavigate();
    const section = (lastNavigate as any).section;
    if (section === "sectors") setView("sectors");
    else if (section === "themes") setView("themes");
    else if (section === "saved") setView("saved");
    else if (section === "macro") setView("macro");
    else if (section === "ipo") setView("ipo");
    else if (section === "ideas") setView("ideas");
  }, [lastNavigate, consumeNavigate]);
  const [opps, setOpps] = useState<UnifiedOpportunity[]>([]);
  const [meta, setMeta] = useState<OpportunitiesResponse["meta"]>({});
  // C1.4 — the server trims the feed + sets `gated` for Starter; surface it as
  // an inline upgrade nudge (show-don't-hide) instead of silently ignoring it.
  const [feedGated, setFeedGated] = useState(false);
  const [loading, setLoading] = useState(true);

  // Ideas · Saved · Market backdrop — one segmented view. Saved + Market
  // backdrop were absorbed from the retired Research tab.
  const [view, setView] = useState<OppView>(initialView);
  // Re-sync the active segment when the parent changes initialView — mobile
  // navigates between Ideas / Saved / IPOs / Sectors / Market backdrop via the
  // drawer (one persisted screen, no in-view tabs). On desktop initialView is
  // constant, so this is a no-op and never overrides a manual tab click.
  useEffect(() => { setView(initialView); }, [initialView]);
  const [wlItems, setWlItems] = useState<WatchlistItem[]>([]);
  const [wlLoading, setWlLoading] = useState(false);
  const [decisionItems, setDecisionItems] = useState<Decision[]>([]);
  const [decisionsLoading, setDecisionsLoading] = useState(false);
  const [decisionCoverage, setDecisionCoverage] = useState<ConvictionCoverage | null>(null);
  const [marketRead, setMarketRead] = useState<MarketRead | null>(null);
  const [screenedCandidateCount, setScreenedCandidateCount] = useState(0);
  const [discoveryOpen, setDiscoveryOpen] = useState(false);

  // NL screener (search bar) state
  const [screenResult, setScreenResult] = useState<NlScreenResult | null>(null);
  const [screenLoading, setScreenLoading] = useState(false);

  // Panel sketchboard: when chat runs a screen tool, show results here
  useEffect(() => {
    if (pinnedResult?.tool === "natural_language_screen" && pinnedResult.result) {
      setScreenResult(pinnedResult.result);
    }
  }, [pinnedResult]);

  // Candidate filters and sort controls. This is research triage, not a ranked
  // instruction list.
  const [oppChannel, setOppChannel] = useState<string>("all");
  const [oppSort, setOppSort] = useState<string>("upside");
  const [oppSector, setOppSector] = useState<string>("all");

  // Sector detail drill-down
  const [selectedSector, setSelectedSector] = useState<string | null>(null);

  // Compare mode
  const [compareSet, setCompareSet] = useState<Set<string>>(new Set());
  const [showCompare, setShowCompare] = useState(false);
  const { isWatched, toggle: toggleWatch, watched } = useWatchlist();

  const selectView = useCallback((next: OppView) => {
    setView(next);
    if (typeof window === "undefined") return;
    const target = RESEARCH_HASH_FOR_VIEW[next];
    if (target && window.location.hash !== target) {
      history.replaceState(null, "", target);
    }
  }, []);

  const toggleCompare = useCallback((symbol: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setCompareSet((prev) => {
      const next = new Set(prev);
      if (next.has(symbol)) next.delete(symbol);
      else if (next.size < 4) next.add(symbol);
      return next;
    });
  }, []);

  const filteredOpps = useMemo(
    () => filterAndSortOpportunities(opps, oppChannel as any, oppSort as any, oppSector),
    [opps, oppChannel, oppSort, oppSector]
  );

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r) => {
        if (cancelled) return;
        setOpps((r?.opportunities || []) as UnifiedOpportunity[]);
        setMeta(r?.meta || {});
        setFeedGated(!!r?.gated);
      })
      .catch(() => { if (!cancelled) setOpps([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  // B2 — the Top-Down Orchestrator's market read, shown atop the Market
  // backdrop tab. Loads only when that tab is active. Ships dark (the endpoint
  // returns ok:false until the agent has run), so the card just doesn't render.
  useEffect(() => {
    if (view !== "macro") return;
    let cancelled = false;
    getMarketRead()
      .then((r) => { if (!cancelled && r?.ok && r.read) setMarketRead(r.read); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [view]);

  const updateDecisionLifecycle = useCallback(async (
    decision: Decision,
    status: "quiet" | "revisited" | "resolved",
    outcome?: "retired" | null,
  ) => {
    if (decision.plan_id == null) throw new Error("This saved view does not have a Decision Record yet.");
    const result = await updateDecisionRecordStatus(decision.plan_id, {
      status,
      outcome: outcome ?? null,
      decision_id: decision.record_id ?? null,
      decision_key: decision.decision_key ?? null,
      note: status === "quiet"
        ? "Reviewed in Decisions; the decision still holds."
        : status === "revisited"
          ? "Reopened from Decisions for revision."
          : "Retired from Decisions.",
    });
    const current = result.current;
    setDecisionItems((items) => items.map((item) => item.id === decision.id ? {
      ...item,
      state: status === "resolved" ? "resolved" : "open",
      record_status: current.status ?? status,
      revisited_at: current.revisited_at ?? item.revisited_at ?? null,
      resolved_outcome: current.resolved_outcome ?? null,
      resolved_at: current.resolved_at ?? null,
      resolution_note: current.resolution_note ?? null,
    } : item));
    trackEvent("decision_record_status_changed", {
      plan_id: decision.plan_id,
      symbol: decision.symbol,
      status,
      outcome: outcome ?? null,
    });
  }, []);

  // Enriched watchlist (price · day-change · verdict) — loaded only when the
  // Saved view is open; re-fetches when the shared watched set changes.
  useEffect(() => {
    if (view !== "saved") return;
    let cancelled = false;
    setWlLoading(true);
    watchlistGet()
      .then((r) => { if (!cancelled) setWlItems(r?.items || []); })
      .catch(() => { if (!cancelled) setWlItems([]); })
      .finally(() => { if (!cancelled) setWlLoading(false); });
    return () => { cancelled = true; };
  }, [view, watched]);

  useEffect(() => {
    if (view !== "saved") return;
    let cancelled = false;
    setDecisionsLoading(true);
    Promise.allSettled([getDecisionRecord(), getConvictionCoverage()])
      .then(([recordResult, coverageResult]) => {
        if (cancelled) return;
        setDecisionItems(recordResult.status === "fulfilled" ? recordResult.value?.decisions ?? [] : []);
        setDecisionCoverage(coverageResult.status === "fulfilled" ? coverageResult.value : null);
      })
      .finally(() => { if (!cancelled) setDecisionsLoading(false); });
    return () => { cancelled = true; };
  }, [view]);

  useEffect(() => {
    if (view === "saved") trackEvent("decision_watch_opened", { source: hideTabs ? "main_navigation" : "research_navigation" });
  }, [hideTabs, view]);

  return (
    /* Left-aligned with the shared inset, like the other three. It had no
       horizontal padding at all AND `margin: 0 auto`, so its header started at
       the container edge on a narrow screen and drifted further right as the
       window grew — the only one of the four that moved with viewport width. */
    <div
      className="opportunitiesScreenRoot"
      /* Horizontal gutter comes from `.opportunitiesScreenRoot`, which reads
         `--view-inset` — an inline value here would beat the class and silently
         undo the responsive tightening. */
      style={{ paddingBottom: 48, maxWidth: 1280 }}
    >
      {/* The sections sit ABOVE the search box now, and use the same contextual
          toolbar Portfolio and Decisions use.
          They were a row of pills underneath, which made this the one tab whose
          navigation looked like nothing else in the product.

          Nothing here is gated: these are alternatives you pick between, not
          steps you work through, so every one is always reachable. */}
      {!hideTabs && (
        <div className="tabStickyHeader">
          <SectionNav
            title={VIEW_TITLES.ideas}
            active={view}
            onSelect={(v) => selectView(v as OppView)}
            items={[
              { key: "ideas" as OppView, label: "Stocks", hint: "A company you arrived with" },
            ]}
          />
          <details style={{ marginLeft: "auto", alignSelf: "center", position: "relative" }}>
            <summary style={{ cursor: "pointer", listStyle: "none", color: "var(--text-2)", fontSize: "0.78rem", fontWeight: 700, padding: "7px 2px" }}>More research</summary>
            <div style={{ position: "absolute", right: 0, top: "calc(100% + 6px)", zIndex: 20, minWidth: 210, padding: 6, border: "1px solid var(--border)", borderRadius: 8, background: "var(--card)", boxShadow: "0 12px 30px rgba(0,0,0,0.12)", display: "grid", gap: 2 }}>
              {([
                ["themes", "Themes"],
                ["ipo", "IPOs"],
                ["macro", "Market backdrop"],
              ] as const).map(([key, label]) => (
                <button key={key} type="button" onClick={() => selectView(key)} style={{ border: 0, borderRadius: 6, background: view === key ? "var(--card2)" : "transparent", color: "var(--text)", padding: "8px 9px", textAlign: "left", font: "inherit", fontSize: "0.78rem", fontWeight: view === key ? 750 : 600, cursor: "pointer" }}>{label}</button>
              ))}
            </div>
          </details>
        </div>
      )}

      {view === "ideas" && (
        <PortfolioResearchStarter onOpenResearch={onOpenResearch} />
      )}

      {/* Search/research a ticker OR describe a candidate filter — always close by, but no longer ahead of held-name priorities. */}
      {view !== "saved" && <div style={{ position: "relative", marginTop: 12, marginBottom: 4 }}>
        <ResearchSearchBar
          onSelectSymbol={(ticker) => onOpenResearch(ticker, { source: "search", portfolio_tags: ["explicit-lookup"] })}
          onScreenResults={setScreenResult}
          onScreenLoading={setScreenLoading}
          presets={SCREEN_PRESETS}
        />
      </div>}

      {/* ── Inline candidate-filter results ──────────────────────── */}
      {view !== "saved" && (screenLoading || screenResult) && (
        <div style={{ marginTop: 12, marginBottom: 12 }}>
          {screenLoading ? (
            <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
              Filtering candidates…
            </div>
          ) : screenResult && !screenResult.ok ? (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: "0.82rem", color: "var(--tone-bad, #f87171)" }}>
                {screenResult.error || "Filter failed. Try rephrasing your criteria."}
              </span>
              <button onClick={() => setScreenResult(null)} style={clearBtn}>Clear</button>
            </div>
          ) : screenResult ? (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between",
                gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span className="rd-num" style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
                    {(screenResult.total_matches ?? screenResult.results?.length ?? 0)} matches
                  </span>
                  {(screenResult.filters_applied || []).map((f, i) => (
                    <span key={i} style={{ fontSize: "0.66rem", color: "var(--muted)",
                      background: "var(--bg-inset)", borderRadius: 6, padding: "2px 7px", whiteSpace: "nowrap" }}>
                      {fmtFilterChip(f)}
                    </span>
                  ))}
                </div>
                <button onClick={() => setScreenResult(null)} style={clearBtn}>Clear</button>
              </div>
              {Array.isArray(screenResult.results) && screenResult.results.length > 0 ? (
                <ScreenerResultsTable
                  results={screenResult.results as any}
                  totalMatches={screenResult.total_matches}
                  onOpenResearch={(sym) => onOpenResearch(sym)}
                />
              ) : (
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "8px 0" }}>
                  No matches. Try broadening the criteria.
                </div>
              )}
            </>
          ) : null}
        </div>
      )}


      {/* ── Saved (watchlist) ────────────────────────────────────── */}
      {view === "saved" && (
        <WatchSurface
          decisions={decisionItems}
          coverage={decisionCoverage}
          savedReads={wlItems}
          loading={decisionsLoading || wlLoading}
          standalone={hideTabs}
          onOpenResearch={onOpenResearch}
          onRemoveRead={toggleWatch}
          onUpdateDecision={updateDecisionLifecycle}
        />
      )}

      {/* ── Sectors (sector research scorecard or detail page) ──── */}
      {view === "sectors" && (
        <div style={{ marginTop: 12 }}>
          {selectedSector ? (
            <SectorDetailPage
              sector={selectedSector}
              onBack={() => setSelectedSector(null)}
              onOpenResearch={onOpenResearch}
            />
          ) : (
            <SectorScorecard onSelectSector={(s) => setSelectedSector(s)} />
          )}
        </div>
      )}

      {/* ── Themes (comprehension discovery — research-not-advice) ── */}
      {view === "themes" && <ThemesSection onOpenResearch={onOpenResearch} />}

      {/* ── Market backdrop (macro) ──────────────────────────────── */}
      {view === "macro" && (
        <div style={{ marginTop: 12 }}>
          {marketRead
            ? <MarketReadCard read={marketRead} onAskDawo={askDawo} onOpenSymbol={onOpenResearch} />
            : <MarketLiveFallback />}
          <MacroResearchPanel />
        </div>
      )}

      {/* ── IPOs ────────────────────────────────────────────────── */}
      {view === "ipo" && (
        <div style={{ marginTop: 12 }}>
          <IpoPanel onOpenResearch={(sym) => onOpenResearch(sym)} onAskDawo={askDawo} />
        </div>
      )}

      {/* ── Research candidates (portfolio-name starters + filters + compare + grid) ── */}
      {view === "ideas" && (
        <>
          <section style={{ marginTop: 22, paddingTop: 16, borderTop: "1px solid var(--border)", display: "grid", gap: 8 }}>
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
              <div style={{ display: "grid", gap: 4, maxWidth: "64ch" }}>
                <h2 style={{ margin: 0, color: "var(--text)", fontSize: "0.92rem", letterSpacing: 0 }}>Explore beyond this decision</h2>
                <p style={{ margin: 0, color: "var(--text-2)", fontSize: "0.78rem", lineHeight: 1.55 }}>
                  Look for a destination for capital, or investigate a separate idea after the portfolio questions above.
                </p>
              </div>
              <button type="button" onClick={() => setDiscoveryOpen((open) => !open)} aria-expanded={discoveryOpen} style={{ ...clearBtn, color: "var(--accent-text)", fontWeight: 700 }}>
                {discoveryOpen ? "Hide discovery" : "Explore candidates"}
              </button>
            </div>
          </section>
          {discoveryOpen && <>
            <ScreenedCandidatesSection
              onOpenResearch={onOpenResearch}
              onCountChange={setScreenedCandidateCount}
              isWatched={isWatched}
              onToggleWatch={toggleWatch}
            />
            {opps.length > 0 ? (
            <section style={{ marginTop: 12 }}>
              {feedGated && (
                <div style={{
                  marginBottom: 10, padding: "9px 13px", borderRadius: 8,
                  background: "var(--accent-bg)", border: "1px solid var(--accent-border)",
                  fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.5,
                  display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap",
                }}>
                  <span>You&apos;re seeing a preview of Dawo&apos;s research candidates. Pro unlocks the full research set with unlimited depth.</span>
                  <a href="#settings/billing" style={{ fontWeight: 600, color: "var(--accent-text, var(--accent))", whiteSpace: "nowrap" }}>
                    See Pro →
                  </a>
                </div>
              )}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <h2 className="rd-display" style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", margin: 0 }}>
                  Research candidates <span className="rd-num" style={{ color: "var(--muted)", fontWeight: 500 }}>({filteredOpps.length})</span>
                </h2>
                {compareSet.size >= 2 && (
                  <button onClick={() => setShowCompare((v) => !v)} style={{
                    fontSize: "0.72rem", fontWeight: 600, color: "var(--accent, #1A8FD4)",
                    background: "rgba(51,136,204,0.1)", border: "1px solid rgba(51,136,204,0.25)",
                    borderRadius: 8, padding: "5px 12px", cursor: "pointer",
                  }}>
                    {showCompare ? "Hide comparison" : `Compare (${compareSet.size})`}
                  </button>
                )}
              </div>
              <OpportunityFilters
                opportunities={opps}
                activeChannel={oppChannel as any}
                onChannelChange={(ch) => setOppChannel(ch)}
                sortField={oppSort as any}
                onSortChange={(s) => setOppSort(s)}
                activeSector={oppSector}
                onSectorChange={(s) => setOppSector(s)}
              />
              {showCompare && compareSet.size >= 2 && (
                <CompareTable
                  symbols={Array.from(compareSet)}
                  onClose={() => { setShowCompare(false); setCompareSet(new Set()); }}
                  onOpenResearch={onOpenResearch}
                />
              )}
              <div className="researchCardGrid">
                {filteredOpps.map((o) => (
                  <OpportunityCard
                    key={o.symbol}
                    opportunity={o}
                    onOpenResearch={onOpenResearch}
                    compareSelected={compareSet.has(o.symbol)}
                    onToggleCompare={toggleCompare}
                    isWatched={isWatched(o.symbol)}
                    onToggleWatchlist={(sym, e) => { e.stopPropagation(); toggleWatch(sym); }}
                    onAskDawo={askDawo}
                    highlighted={panelHighlighted("opportunity_card", o.symbol)}
                  />
                ))}
              </div>
            </section>
            ) : (
              screenedCandidateCount > 0 && !loading ? null : (
                <div style={{ padding: "18px 0 32px", fontSize: "0.85rem", color: "var(--muted)", textAlign: "center" }}>
                  {loading
                    ? "Loading research candidates…"
                    : meta?.deep_analyzed_count
                      ? "Full research-candidate set is empty right now; candidate filters above are ready to examine."
                      : "No research candidates yet. Use the search above to research a ticker or test a candidate filter."}
                </div>
              )
            )}
          </>}
        </>
      )}
    </div>
  );
}

function PortfolioResearchStarter({ onOpenResearch }: {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
}) {
  const { displayCurrency, locale } = useAuth();
  const {
    preferences,
    pinResearchSymbol,
    unpinResearchSymbol,
    hideResearchSymbol,
    showAllResearchSymbols,
    selectDecisionCandidate,
  } = useWorkspacePreferences();
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [workspaceContext, setWorkspaceContext] = useState<{ xray: any; risk: any; coverage: any }>({
    xray: null,
    risk: null,
    coverage: null,
  });
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let settled = 0;
    let failures = 0;
    let loadedAny = false;
    let enriched: EnrichedHolding[] = [];
    let fallback: EnrichedHolding[] = [];

    const publish = () => {
      if (cancelled) return;
      const merged = mergePositionOverlay(enriched, fallback);
      const next = merged.length > 0 ? merged : fallback;
      if (next.length === 0) return;
      loadedAny = true;
      setHoldings(next);
      setLoading(false);
    };

    const markDone = (ok: boolean) => {
      settled += 1;
      if (!ok) failures += 1;
      if (settled === 2 && !cancelled) {
        setLoading(false);
        setFailed(failures === 2 && !loadedAny);
      }
    };

    setLoading(true);
    setFailed(false);

    portfolioPositions()
      .then((res) => {
        fallback = holdingsFromPositions(portfolioPositionItems(res));
        publish();
        markDone(true);
      })
      .catch(() => markDone(false));

    portfolioEnrichedHoldings()
      .then((res) => {
        enriched = res?.holdings || [];
        publish();
        markDone(true);
      })
      .catch(() => markDone(false));

    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([
      portfolioXray().catch(() => null),
      portfolioRiskAnalytics().catch(() => null),
      getConvictionCoverage().catch(() => null),
    ]).then(([xray, risk, coverage]) => {
      if (cancelled) return;
      setWorkspaceContext({
        xray: xray.status === "fulfilled" ? xray.value : null,
        risk: risk.status === "fulfilled" ? risk.value : null,
        coverage: coverage.status === "fulfilled" ? coverage.value : null,
      });
    }).catch(() => {
      if (!cancelled) setWorkspaceContext({ xray: null, risk: null, coverage: null });
    });
    return () => { cancelled = true; };
  }, []);

  const totalValue = useMemo(
    () => holdings.reduce((sum, h) => sum + safeNumber(h.mkt_value), 0),
    [holdings],
  );
  const workspace = useMemo(() => buildWorkspaceOrganization({
    holdings,
    totalValue,
    currency: displayCurrency,
    locale,
    xray: workspaceContext.xray,
    risk: workspaceContext.risk,
    coverage: workspaceContext.coverage,
  }), [displayCurrency, holdings, locale, totalValue, workspaceContext.coverage, workspaceContext.risk, workspaceContext.xray]);
  const personalizedCandidates = useMemo(
    () => applyResearchPreferences(workspace.research.candidates, preferences),
    [preferences, workspace.research.candidates],
  );
  const decisionCandidates = useMemo(
    () => applyDecisionPreferences(workspace.decisions.candidates, preferences),
    [preferences, workspace.decisions.candidates],
  );
  const activeDecisionCandidate = useMemo(
    () => decisionCandidates.find((candidate) => candidate.id === preferences.activeDecisionCandidateId) ?? decisionCandidates[0] ?? null,
    [decisionCandidates, preferences.activeDecisionCandidateId],
  );
  const orderedHoldings = useMemo(() => {
    const rank = new Map(personalizedCandidates.map((candidate, index) => [candidate.symbol, index]));
    const hidden = new Set(preferences.hiddenResearchSymbols);
    return [...holdings]
      .filter((holding) => !hidden.has((holding.symbol || "").toUpperCase()))
      .sort((a, b) => {
        const ar = rank.get((a.symbol || "").toUpperCase()) ?? 999;
        const br = rank.get((b.symbol || "").toUpperCase()) ?? 999;
        if (ar !== br) return ar - br;
        return holdingWeightPct(b, totalValue) - holdingWeightPct(a, totalValue);
      })
      .slice(0, 12);
  }, [holdings, personalizedCandidates, preferences.hiddenResearchSymbols, totalValue]);
  const leadReason = personalizedCandidates[0]?.reason ?? workspace.research.leadReason;
  const hiddenCount = useMemo(() => {
    const holdingSymbols = new Set(holdings.map((holding) => (holding.symbol || "").toUpperCase()).filter(Boolean));
    return preferences.hiddenResearchSymbols.filter((symbol) => holdingSymbols.has(symbol)).length;
  }, [holdings, preferences.hiddenResearchSymbols]);

  if (loading && holdings.length === 0) {
    return (
      <section className="portfolioResearchStarter" aria-label="Portfolio names">
        <PortfolioResearchHeader count={null} leadReason={null} />
        <div className="portfolioResearchCardGrid" aria-hidden="true">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div key={idx} className="portfolioSymbolCard portfolioSymbolCardSkeleton" />
          ))}
        </div>
      </section>
    );
  }

  if (holdings.length === 0) {
    return (
      <section className="portfolioResearchStarter" aria-label="Portfolio names">
        <PortfolioResearchHeader count={0} leadReason={null} />
        <div className="portfolioResearchEmpty">
          {failed
            ? "Portfolio names did not load. Search a ticker above while Dawo reconnects."
            : "No portfolio names yet. Import or connect a portfolio, or search a ticker above."}
        </div>
      </section>
    );
  }

  return (
    <section className="portfolioResearchStarter" aria-label="Portfolio names">
      <PortfolioResearchHeader
        count={orderedHoldings.length}
        leadReason={leadReason}
        read={workspace.read}
        hiddenCount={hiddenCount}
        onShowAll={showAllResearchSymbols}
      />
      {activeDecisionCandidate && (
        <ActiveResearchDecisionPanel
          candidate={activeDecisionCandidate}
          selected={activeDecisionCandidate.id === preferences.activeDecisionCandidateId}
          onOpenResearch={onOpenResearch}
          onOpenPlan={() => {
            selectDecisionCandidate(activeDecisionCandidate.id);
            if (typeof window !== "undefined") window.location.hash = "strategy";
          }}
        />
      )}
      {orderedHoldings.length > 0 ? (
        <details className="portfolioResearchNamesDisclosure">
          <summary>Browse portfolio names ({orderedHoldings.length})</summary>
          <div className="portfolioResearchCardGrid">
            {orderedHoldings.map((holding) => (
              <PortfolioSymbolCard
                key={holding.symbol}
                holding={holding}
                totalValue={totalValue}
                currency={displayCurrency}
                locale={locale}
                workspaceReason={researchReasonForSymbol(personalizedCandidates, holding.symbol)}
                activeDecisionCue={activeDecisionReadCue(activeDecisionCandidate, holding.symbol)}
                pinned={preferences.pinnedResearchSymbols.includes((holding.symbol || "").toUpperCase())}
                onPin={() => pinResearchSymbol(holding.symbol)}
                onUnpin={() => unpinResearchSymbol(holding.symbol)}
                onHide={() => hideResearchSymbol(holding.symbol)}
                onOpenResearch={onOpenResearch}
              />
            ))}
          </div>
        </details>
      ) : (
        <div className="portfolioResearchEmpty">
          All current holdings are set aside for now. Restore them when you want Dawo to reconsider the research order.
        </div>
      )}
    </section>
  );
}

function PortfolioResearchHeader({
  count,
  leadReason,
  read,
  hiddenCount = 0,
  onShowAll,
}: {
  count: number | null;
  leadReason: string | null;
  read?: WorkspaceRead;
  hiddenCount?: number;
  onShowAll?: () => void;
}) {
  return (
    <div className="portfolioResearchHeader">
      <div>
        <h2 className="portfolioResearchTitle">Research candidates from this portfolio</h2>
        <p className="portfolioResearchCopy">
          {leadReason
            ? `Dawo is starting here because ${leadReason}`
            : "Start with the holdings in this portfolio, then open the read that shows what the price assumes."}
          {read?.question ? (
            <span style={{ display: "block", marginTop: 4, color: "var(--muted)" }}>
              Sorting these names to answer: {read.question}
            </span>
          ) : null}
        </p>
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", justifyContent: "flex-end" }}>
        {hiddenCount > 0 && onShowAll && (
          <button type="button" style={candidateControlBtn} onClick={onShowAll}>
            Restore {hiddenCount}
          </button>
        )}
        <span className="portfolioResearchCount">
          {count == null ? "loading" : `${count} ${count === 1 ? "name" : "names"}`}
        </span>
      </div>
    </div>
  );
}

function activeResearchCopy(candidate: WorkspaceDecisionCandidate, selected: boolean): {
  kicker: string;
  title: string;
  body: string;
  next: string;
} {
  const symbol = candidate.symbol ?? candidate.symbols[0] ?? "this holding";
  const prefix = selected ? "Selected decision" : "Dawo's starting point";
  if (candidate.type === "single_name") {
    return {
      kicker: prefix,
      title: `Research ${symbol} before deciding the size.`,
      body: `The Decisions workspace is testing how much ${symbol} should be owned on purpose. The read should answer what has to be true for that size to deserve its place.`,
      next: "Open the read, check the driver bar and evidence, then return to Decisions with a clearer target.",
    };
  }
  if (candidate.type === "research_gap") {
    return {
      kicker: prefix,
      title: `${symbol} needs a current view before the plan is trusted.`,
      body: "The portfolio decision can look precise while the reason is stale. Start with the read before writing a target or watch rule.",
      next: "Refresh the view, then decide whether the position size is still intentional.",
    };
  }
  if (candidate.type === "theme_cluster") {
    return {
      kicker: prefix,
      title: "Read the names inside this exposure together.",
      body: "This decision may be about related exposure, not one ticker. Research should compare the names that sit in the same theme or correlation cluster.",
      next: "Open the most important names, then decide whether the target should reduce the cluster, rotate within it, or keep it.",
    };
  }
  if (candidate.type === "risk_driver") {
    return {
      kicker: prefix,
      title: "Find what is driving the portfolio behavior.",
      body: "The question is whether the risk profile is intentional. Research should start with the names most tied to the risk signal, then connect that back to the target mix.",
      next: "Inspect the driver names, then use Decisions to decide whether the route should solve risk, concentration, or both.",
    };
  }
  return {
    kicker: prefix,
    title: "Use research to shape the whole portfolio target.",
    body: "When the decision is the mix, the reads should help decide what deserves capital inside the target, not just which ticker looks interesting.",
    next: "Open the most important held names, then use the mix lab to test the portfolio shape and historical behavior.",
  };
}

function ActiveResearchDecisionPanel({
  candidate,
  selected,
  onOpenResearch,
  onOpenPlan,
}: {
  candidate: WorkspaceDecisionCandidate;
  selected: boolean;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onOpenPlan: () => void;
}) {
  const copy = activeResearchCopy(candidate, selected);
  const symbols = candidate.symbols.slice(0, 5);
  const primarySymbol = candidate.symbol ?? symbols[0] ?? null;
  const openSymbol = (symbol: string) => {
    onOpenResearch(symbol, {
      source: "holding",
      channel: "research_active_decision",
      channel_reason: candidate.reason,
      portfolio_tags: ["active-decision", candidate.type],
      why_now: `${candidate.title}: ${candidate.reason}`,
    });
  };

  return (
    <div className="activeResearchDecision">
      <div className="activeResearchDecisionMain">
        <div className="activeResearchDecisionKicker">{copy.kicker}</div>
        <h3 className="activeResearchDecisionTitle">{copy.title}</h3>
        <p className="activeResearchDecisionBody">{copy.body}</p>
        <p className="activeResearchDecisionNext">{copy.next}</p>
      </div>
      <div className="activeResearchDecisionSide">
        <div className="activeResearchEvidence">
          {candidate.evidence.slice(0, 3).map((item) => (
            <span
              key={`${candidate.id}-research-${item.label}`}
              className={`activeResearchEvidenceChip activeResearchEvidenceChip-${item.tone}`}
              title={item.detail}
            >
              {item.label}: <b>{item.value}</b>
            </span>
          ))}
        </div>
        {symbols.length > 0 && (
          <div className="activeResearchNames" aria-label="Names in selected decision">
            {symbols.map((symbol) => (
              <button key={symbol} type="button" className="activeResearchNameBtn" onClick={() => openSymbol(symbol)}>
                {symbol}
              </button>
            ))}
          </div>
        )}
        <div className="activeResearchActions">
          {primarySymbol && candidate.type !== "whole_mix" && (
            <button type="button" className="activeResearchPrimary" onClick={() => openSymbol(primarySymbol)}>
              Open {primarySymbol} read
            </button>
          )}
          <button
            type="button"
            className={primarySymbol && candidate.type !== "whole_mix" ? "activeResearchSecondary" : "activeResearchPrimary"}
            onClick={onOpenPlan}
          >
            Open in Decisions
          </button>
        </div>
      </div>
    </div>
  );
}

type ActiveDecisionReadCue = {
  label: string;
  body: string;
  channelReason: string;
  type: WorkspaceDecisionCandidate["type"];
};

function activeDecisionReadCue(
  candidate: WorkspaceDecisionCandidate | null,
  symbolInput: string,
): ActiveDecisionReadCue | null {
  if (!candidate) return null;
  const symbol = (symbolInput || "").toUpperCase();
  if (!symbol) return null;
  const symbols = new Set(candidate.symbols.map((item) => item.toUpperCase()));
  const directlyIncluded = symbols.has(symbol);

  if (candidate.type !== "whole_mix" && !directlyIncluded) return null;
  if (candidate.type === "single_name") {
    return {
      label: "Active size decision",
      body: `Use this read to decide how much ${symbol} should still be owned on purpose.`,
      channelReason: `${candidate.title}: ${candidate.reason}`,
      type: candidate.type,
    };
  }
  if (candidate.type === "research_gap") {
    return {
      label: "Read needed first",
      body: `This position needs a current view before Dawo can trust the target, route, or watch rule.`,
      channelReason: `${candidate.title}: ${candidate.reason}`,
      type: candidate.type,
    };
  }
  if (candidate.type === "theme_cluster") {
    return {
      label: "Part of selected cluster",
      body: `Compare this name with the others in the cluster before deciding what exposure is intentional.`,
      channelReason: `${candidate.title}: ${candidate.reason}`,
      type: candidate.type,
    };
  }
  if (candidate.type === "risk_driver") {
    return {
      label: "Risk driver read",
      body: `Use this read to decide whether the portfolio behavior is intentional or needs a route.`,
      channelReason: `${candidate.title}: ${candidate.reason}`,
      type: candidate.type,
    };
  }
  return {
    label: directlyIncluded ? "In selected mix" : "Mix context",
    body: `This read can inform what deserves capital inside the target portfolio mix.`,
    channelReason: `${candidate.title}: ${candidate.reason}`,
    type: candidate.type,
  };
}

function PortfolioSymbolCard({ holding, totalValue, currency, locale, workspaceReason, activeDecisionCue, pinned, onPin, onUnpin, onHide, onOpenResearch }: {
  holding: EnrichedHolding;
  totalValue: number;
  currency: string;
  locale: string;
  workspaceReason?: string | null;
  activeDecisionCue?: ActiveDecisionReadCue | null;
  pinned?: boolean;
  onPin?: () => void;
  onUnpin?: () => void;
  onHide?: () => void;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
}) {
  const symbol = (holding.symbol || "").toUpperCase();
  const weight = holdingWeightPct(holding, totalValue);
  const price = safeNumber(holding.price ?? holding.mkt_price);
  const day = numberOrNull(holding.day_change_pct);
  const value = safeNumber(holding.mkt_value);
  const view = normalizeView(holding.analyst_view_raw ?? holding.analyst_action);
  const hasCoverage = Boolean(holding.covered || holding.coverage_tier === "active_coverage");
  const coverage = hasCoverage
    ? "Covered"
    : holding.coverage_tier === "watching"
      ? "Watching"
      : "Needs read";
  const thesis = cleanSentence(holding.why_now || holding.thesis);
  const reason = workspaceReason || thesis || `${symbol} is ${formatPct(weight, 1)} of the portfolio, so the read starts with real exposure.`;

  const open = () => {
    if (!symbol) return;
    onOpenResearch(symbol, {
      source: "holding",
      channel: activeDecisionCue ? "research_active_decision_card" : undefined,
      channel_reason: activeDecisionCue?.channelReason,
      portfolio_tags: activeDecisionCue
        ? ["portfolio-name", "research-tab", "active-decision", activeDecisionCue.type]
        : ["portfolio-name", "research-tab"],
      qty: finiteOrUndefined(holding.qty),
      avg_cost: finiteOrUndefined(holding.avg_cost),
      mkt_value: finiteOrUndefined(holding.mkt_value),
      unrealized_pnl: finiteOrUndefined(holding.unrealized_pnl),
      weight_pct: Number.isFinite(weight) ? weight : undefined,
      why_now: activeDecisionCue?.body ?? reason,
    });
  };

  return (
    <article
      className="portfolioSymbolCard"
      role="button"
      tabIndex={0}
      onClick={open}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      }}
      aria-label={`Open ${symbol} research read`}
    >
      <div className="portfolioSymbolTop">
        <div className="portfolioSymbolIdentity">
          <span className="portfolioSymbolTicker">{symbol}</span>
          <span className="portfolioSymbolSector">{holding.sector || holding.industry || "Portfolio holding"}</span>
        </div>
        <div className="portfolioSymbolWeight">
          <span className="portfolioSymbolWeightValue rd-num">{formatPct(weight, 1)}</span>
          <span className="portfolioSymbolWeightLabel">weight</span>
        </div>
      </div>

      {activeDecisionCue && (
        <div className="portfolioSymbolDecisionCue">
          <span>{activeDecisionCue.label}</span>
          <p>{activeDecisionCue.body}</p>
        </div>
      )}

      <p className="portfolioSymbolReason">{reason}</p>

      <div className="portfolioSymbolStats">
        <Metric label="Price" value={price > 0 ? formatMoney(price, 2) : "—"} />
        <Metric
          label="Move"
          value={day == null ? "—" : signedPct(day, 2)}
          tone={day == null ? "neutral" : day >= 0 ? "good" : "bad"}
        />
        <Metric label="Value" value={value > 0 ? fmtCurrencyCompact(value, currency, locale) : "—"} />
      </div>

      <div className="portfolioSymbolFooter">
        <span className={`portfolioSymbolView ${view.className}`}>{view.label}</span>
        <span className="portfolioSymbolCoverage">{coverage}</span>
        <button
          type="button"
          style={{ ...candidateControlBtn, color: pinned ? "var(--accent-text)" : "var(--text-2)" }}
          onClick={(event) => {
            event.stopPropagation();
            if (pinned) onUnpin?.();
            else onPin?.();
          }}
        >
          {pinned ? "Priority" : "Prioritize"}
        </button>
        <button
          type="button"
          style={candidateControlBtn}
          onClick={(event) => {
            event.stopPropagation();
            onHide?.();
          }}
        >
          Not now
        </button>
        <span className="portfolioSymbolAction">Open read →</span>
      </div>
    </article>
  );
}

function ScreenedCandidatesSection({ onOpenResearch, onCountChange, isWatched, onToggleWatch }: {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onCountChange?: (count: number) => void;
  isWatched: (symbol: string) => boolean;
  onToggleWatch: (symbol: string, notes?: string | null) => Promise<void>;
}) {
  const [candidates, setCandidates] = useState<IdeaCandidate[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailed(false);
    ideasDiscover(18)
      .then((res) => {
        if (cancelled) return;
        setCandidates((res?.ideas || []).filter((idea) => !!idea?.symbol));
        setRunId(res?.run_id || null);
      })
      .catch(() => {
        if (!cancelled) {
          setCandidates([]);
          setFailed(true);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    onCountChange?.(loading ? 0 : candidates.length);
  }, [candidates.length, loading, onCountChange]);

  const dismiss = useCallback((idea: IdeaCandidate) => {
    const symbol = (idea.symbol || "").toUpperCase();
    if (!symbol) return;
    setCandidates((prev) => prev.filter((c) => (c.symbol || "").toUpperCase() !== symbol));
    recordIdeaFeedback({
      symbol,
      action: "dismissed",
      channel: idea.channel,
      run_id: runId,
      context: { source: "research_screened_candidates" },
    }).catch(() => {});
  }, [runId]);

  if (loading && candidates.length === 0) {
    return (
      <section className="ideaCandidateStarter" aria-label="Research candidates">
        <IdeaCandidatesHeader count={null} />
        <div className="ideaCandidateGrid" aria-hidden="true">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div key={idx} className="ideaCandidateCard ideaCandidateCardSkeleton" />
          ))}
        </div>
      </section>
    );
  }

  if (failed || candidates.length === 0) return null;

  return (
    <section className="ideaCandidateStarter" aria-label="Research candidates">
      <IdeaCandidatesHeader count={candidates.length} />
      <div className="ideaCandidateGrid">
        {candidates.map((idea) => (
          <IdeaCandidateCard
            key={idea.symbol}
            idea={idea}
            runId={runId}
            onOpenResearch={onOpenResearch}
            onDismiss={dismiss}
            isWatched={isWatched(symbolForIdea(idea))}
            onToggleWatch={onToggleWatch}
          />
        ))}
      </div>
    </section>
  );
}

function IdeaCandidatesHeader({ count }: { count: number | null }) {
  return (
    <div className="ideaCandidateHeader">
      <div>
        <h2 className="ideaCandidateTitle">Research candidates</h2>
        <p className="ideaCandidateCopy">
          Candidate filters surface names to examine. They are not recommendations.
        </p>
      </div>
      <span className="ideaCandidateCount">
        {count == null ? "loading" : `${count} ${count === 1 ? "candidate" : "candidates"}`}
      </span>
    </div>
  );
}

function IdeaCandidateCard({ idea, runId, onOpenResearch, onDismiss, isWatched, onToggleWatch }: {
  idea: IdeaCandidate;
  runId: string | null;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onDismiss: (idea: IdeaCandidate) => void;
  isWatched: boolean;
  onToggleWatch: (symbol: string, notes?: string | null) => Promise<void>;
}) {
  const symbol = symbolForIdea(idea);
  const evidenceSignals = ideaCandidateSignals(idea);
  const reasons = evidenceSignals.slice(0, 3);
  const rawScore = numberOrNull(idea.idea_score);
  const score = rawScore == null ? null : Math.round(rawScore);
  const topReason = ideaCandidateHeadline(symbol, idea, evidenceSignals);
  const caveat = ideaCandidateCaveat(idea) || cleanSentence(idea.caveat);
  const channel = idea.channel_label || idea.channel || "Candidate";
  const facts = ideaCandidateFacts(idea);

  const open = () => {
    if (!symbol) return;
    promoteIdea(symbol, { run_id: runId }).catch(() => {});
    onOpenResearch(symbol, {
      source: "idea_candidate",
      channel: idea.channel,
      channel_reason: topReason,
      opportunity_score: score == null ? undefined : score,
      portfolio_tags: ["screened-candidate", channel].filter(Boolean),
      why_now: topReason,
    });
  };

  const toggleSaved = () => {
    if (!symbol) return;
    const notes = makeIdeaWatchNote(idea, {
      reason: topReason,
      caveat,
      score,
      runId,
      channel,
    });
    onToggleWatch(symbol, notes).catch(() => {});
    if (!isWatched) {
      recordIdeaFeedback({
        symbol,
        action: "saved",
        channel: idea.channel,
        run_id: runId,
        context: { source: "research_screened_candidates" },
      }).catch(() => {});
    }
  };

  return (
    <article className="ideaCandidateCard">
      <div className="ideaCandidateTop">
        <div className="ideaCandidateIdentity">
          <span className="ideaCandidateTicker">{symbol}</span>
          <span className="ideaCandidateName">{idea.name || idea.sector || "Research candidate"}</span>
        </div>
        <div className="ideaCandidateScore">
          <span className="ideaCandidateScoreValue rd-num">{score == null ? "—" : score}</span>
          <span className="ideaCandidateScoreLabel">score</span>
        </div>
      </div>

      <div className="ideaCandidateBadges">
        <span className="ideaCandidateBadge">{channel}</span>
        {idea.has_full_read
          ? <span className="ideaCandidateBadge isReady">Full read available</span>
          : <span className="ideaCandidateBadge">Research candidate</span>}
        {idea.held && <span className="ideaCandidateBadge isHeld">Owned</span>}
      </div>

      <p className="ideaCandidateReason">{topReason}</p>
      {caveat && <p className="ideaCandidateCaveat">{caveat}</p>}

      {facts.length > 0 && (
        <div className="ideaCandidateFacts" aria-label={`${symbol} quick facts`}>
          {facts.map((fact) => (
            <span key={`${symbol}-${fact.label}`} className="ideaCandidateFact">
              <span className="ideaCandidateFactLabel">{fact.label}</span>
              <span className="ideaCandidateFactValue rd-num">{fact.value}</span>
            </span>
          ))}
        </div>
      )}

      <div className="ideaCandidateSignals">
        {reasons.map((reason) => (
          <span key={`${symbol}-${reason.code}`} className="ideaCandidateSignal">
            {reason.label}
          </span>
        ))}
      </div>

      <div className="ideaCandidateFooter">
        <span className="ideaCandidateFreshness">{ideaFreshnessLabel(idea)}</span>
        <div className="ideaCandidateActions">
          <button
            type="button"
            className={`ideaCandidateSave ${isWatched ? "isSaved" : ""}`}
            onClick={toggleSaved}
            aria-pressed={isWatched}
          >
            {isWatched ? "★ Saved" : "☆ Save"}
          </button>
          <button
            type="button"
            className="ideaCandidateDismiss"
            onClick={() => onDismiss(idea)}
          >
            Dismiss
          </button>
          <button
            type="button"
            className="ideaCandidateOpen"
            onClick={open}
          >
            Deep dive →
          </button>
        </div>
      </div>
    </article>
  );
}

function symbolForIdea(idea: IdeaCandidate): string {
  return (idea.symbol || "").toUpperCase();
}

function ideaCandidateFacts(idea: IdeaCandidate): { label: string; value: string }[] {
  const f = idea.feature_snapshot || {};
  const facts: { label: string; value: string }[] = [];
  const mcap = numberOrNull(f.market_cap);
  const pe = numberOrNull(f.pe_fwd);
  const eps = numberOrNull(f.eps_growth);
  const div = numberOrNull(f.div_yield);
  const quality = numberOrNull(f.score_quality);
  if (mcap != null && mcap > 0) facts.push({ label: "Mkt cap", value: compactLargeMoney(mcap) });
  if (pe != null && pe > 0) facts.push({ label: "Fwd P/E", value: `${pe.toFixed(pe >= 100 ? 0 : 1)}x` });
  if (eps != null) facts.push({ label: "EPS growth", value: formatGrowthPct(eps) });
  if (facts.length < 3 && div != null && div > 0) facts.push({ label: "Yield", value: formatYieldPct(div) });
  if (facts.length < 3 && quality != null) facts.push({ label: "Quality", value: `${Math.round(quality)}` });
  return facts.slice(0, 3);
}

function ideaCandidateSignals(idea: IdeaCandidate): IdeaCandidateReason[] {
  const f = idea.feature_snapshot || {};
  const breakdown = idea.score_breakdown || {};
  const eps = numberOrNull(f.eps_growth);
  const negativeGrowth = eps != null && eps < 0;
  const signals: IdeaCandidateReason[] = [];
  const used = new Set<string>();

  const add = (code: string, label: string | null | undefined, score?: number | null) => {
    const cleaned = cleanSentence(label);
    if (!cleaned || used.has(code)) return;
    signals.push({ code, label: cleaned, score: score == null ? undefined : score });
    used.add(code);
  };

  const portfolioFit = (idea.reason_codes || []).find((r) => {
    const label = String(r?.label || "");
    return r?.code === "portfolio_fit" || /\b(missing|underweight|already owned|concentration|exposure)\b/i.test(label);
  });
  add("portfolio_fit", portfolioFit?.label, numberOrNull(portfolioFit?.score));

  const scored: Array<{ code: string; score: number; label: string | null }> = [
    {
      code: "quality",
      score: scoreBreakdownPct(breakdown.quality),
      label: withRank("Quality", breakdown.quality),
    },
    {
      code: "valuation",
      score: scoreBreakdownPct(breakdown.valuation),
      label: valuationSignalLabel(idea),
    },
    {
      code: "growth",
      score: negativeGrowth ? -1 : scoreBreakdownPct(breakdown.growth),
      label: negativeGrowth ? null : growthSignalLabel(idea),
    },
    {
      code: "momentum",
      score: scoreBreakdownPct(breakdown.momentum),
      label: withRank("Momentum", breakdown.momentum),
    },
    {
      code: "risk_control",
      score: scoreBreakdownPct(breakdown.risk_control),
      label: riskSignalLabel(idea),
    },
  ].filter((item) => item.label);

  scored
    .sort((a, b) => b.score - a.score)
    .slice(0, 4)
    .forEach((item) => add(item.code, item.label, item.score));

  if (negativeGrowth) {
    add("growth_blocked", `EPS growth ${formatGrowthPct(eps)}; do not treat this as growth evidence`, 0);
  }

  if (signals.length < 3) {
    (idea.reason_codes || [])
      .filter((r) => r?.code !== "channel")
      .forEach((r) => {
        if (r?.code === "growth" && negativeGrowth) return;
        add(r?.code || `reason_${signals.length}`, r?.label, numberOrNull(r?.score));
      });
  }

  return signals.slice(0, 4);
}

function ideaCandidateHeadline(symbol: string, idea: IdeaCandidate, signals: IdeaCandidateReason[]): string {
  const primary = signals
    .filter((s) => s.code !== "growth_blocked")
    .map((s) => s.label)
    .filter(Boolean)
    .slice(0, 2);
  if (primary.length > 0) {
    return `${symbol} meets the filter on ${primary.map(lowerFirst).join(primary.length === 2 ? " and " : "")}.`;
  }
  return cleanSentence(idea.why_surfaced) || `${symbol} has enough evidence to examine.`;
}

function ideaCandidateCaveat(idea: IdeaCandidate): string {
  const eps = numberOrNull(idea.feature_snapshot?.eps_growth);
  if (eps != null && eps < 0) {
    return `EPS growth is ${formatGrowthPct(eps)}; require the full read to prove a turn before calling this a growth idea.`;
  }
  return "";
}

function withRank(label: string, value: unknown): string | null {
  const rank = scoreRankLabel(value);
  return rank ? `${label.toLowerCase()} rank ${rank}` : null;
}

function valuationSignalLabel(idea: IdeaCandidate): string | null {
  const pe = numberOrNull(idea.feature_snapshot?.pe_fwd);
  const rank = scoreRankLabel(idea.score_breakdown?.valuation);
  if (pe != null && pe > 0 && rank) return `forward P/E ${pe.toFixed(pe >= 100 ? 0 : 1)}x; value rank ${rank}`;
  if (pe != null && pe > 0) return `forward P/E ${pe.toFixed(pe >= 100 ? 0 : 1)}x`;
  return rank ? `value rank ${rank}` : null;
}

function growthSignalLabel(idea: IdeaCandidate): string | null {
  const eps = numberOrNull(idea.feature_snapshot?.eps_growth);
  const rank = scoreRankLabel(idea.score_breakdown?.growth);
  if (eps != null && rank) return `EPS growth ${formatGrowthPct(eps)}; growth rank ${rank}`;
  if (eps != null) return `EPS growth ${formatGrowthPct(eps)}`;
  return rank ? `growth rank ${rank}` : null;
}

function riskSignalLabel(idea: IdeaCandidate): string | null {
  const beta = numberOrNull(idea.feature_snapshot?.beta);
  const vol = numberOrNull(idea.feature_snapshot?.vol_1y);
  const rank = scoreRankLabel(idea.score_breakdown?.risk_control);
  if (beta != null && beta > 0 && rank) return `beta ${beta.toFixed(2)}; risk-control rank ${rank}`;
  if (vol != null && vol > 0 && rank) return `1Y vol ${formatYieldPct(vol)}; risk-control rank ${rank}`;
  return rank ? `risk-control rank ${rank}` : null;
}

function scoreRankLabel(value: unknown): string | null {
  const pct = scoreBreakdownPct(value);
  if (pct < 0) return null;
  return `${Math.round(pct)}/100`;
}

function scoreBreakdownPct(value: unknown): number {
  const n = numberOrNull(value);
  if (n == null) return -1;
  const pct = Math.abs(n) <= 1 ? n * 100 : n;
  return Math.max(0, Math.min(100, pct));
}

function lowerFirst(s: string): string {
  return s ? s.charAt(0).toLowerCase() + s.slice(1) : s;
}

function ideaFreshnessLabel(idea: IdeaCandidate): string {
  const age = numberOrNull(idea.freshness?.age_days);
  if (age == null) return "freshness unknown";
  if (age < 1) return "updated today";
  const days = Math.round(age);
  return `updated ${days} ${days === 1 ? "day" : "days"} ago`;
}

function Metric({ label, value, tone = "neutral" }: { label: string; value: string; tone?: "neutral" | "good" | "bad" }) {
  return (
    <span className={`portfolioSymbolMetric portfolioSymbolMetric_${tone}`}>
      <span className="portfolioSymbolMetricLabel">{label}</span>
      <span className="portfolioSymbolMetricValue rd-num">{value}</span>
    </span>
  );
}

function formatWatchDate(raw: string | null | undefined): string {
  if (!raw) return "Not scheduled";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function nextWatchDate(decisions: Decision[]): string {
  const dates = decisions
    .map((decision) => decision.revisit_by)
    .filter((value): value is string => Boolean(value))
    .map((value) => new Date(value))
    .filter((date) => !Number.isNaN(date.getTime()))
    .sort((a, b) => a.getTime() - b.getTime());
  return dates[0] ? formatWatchDate(dates[0].toISOString()) : "Set on each record";
}

function WatchStat({ label, value, detail, tone = "neutral" }: {
  label: string;
  value: string;
  detail: string;
  tone?: "neutral" | "good" | "warn";
}) {
  return (
    <div className={`watchStat watchStat_${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
      <p>{detail}</p>
    </div>
  );
}

export function DecisionRecordsSurface({ onOpenResearch }: {
  onOpenResearch: (symbol: string) => void;
}) {
  const { watched, toggle: toggleWatch } = useWatchlist();
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [coverage, setCoverage] = useState<ConvictionCoverage | null>(null);
  const [savedReads, setSavedReads] = useState<WatchlistItem[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    const [recordResult, coverageResult, readsResult] = await Promise.allSettled([
      getDecisionRecord(),
      getConvictionCoverage(),
      watchlistGet(),
    ]);
    setDecisions(recordResult.status === "fulfilled" ? recordResult.value?.decisions ?? [] : []);
    setCoverage(coverageResult.status === "fulfilled" ? coverageResult.value : null);
    setSavedReads(readsResult.status === "fulfilled" ? readsResult.value?.items ?? [] : []);
    setLoading(false);
  }, []);

  useEffect(() => { void load(); }, [load, watched]);

  const updateDecision = useCallback(async (
    decision: Decision,
    status: "quiet" | "revisited" | "resolved",
    outcome?: "retired" | null,
  ) => {
    if (decision.plan_id == null) throw new Error("This saved view does not have a Decision Record yet.");
    await updateDecisionRecordStatus(decision.plan_id, {
      status,
      outcome: outcome ?? null,
      decision_id: decision.record_id ?? null,
      decision_key: decision.decision_key ?? null,
      note: status === "quiet"
        ? "Reviewed in Decisions; the decision still holds."
        : status === "revisited"
          ? "Reopened from Decisions for revision."
          : "Retired from Decisions.",
    });
    await load();
    trackEvent("decision_record_status_changed", {
      plan_id: decision.plan_id,
      decision_id: decision.record_id ?? null,
      decision_key: decision.decision_key ?? null,
      status,
      outcome: outcome ?? null,
    });
  }, [load]);

  return (
    <WatchSurface
      decisions={decisions}
      coverage={coverage}
      savedReads={savedReads}
      loading={loading}
      standalone
      decisionOnly
      onOpenResearch={onOpenResearch}
      onRemoveRead={toggleWatch}
      onUpdateDecision={updateDecision}
    />
  );
}

function WatchSurface({
  decisions,
  coverage,
  savedReads,
  loading,
  standalone,
  decisionOnly = false,
  onOpenResearch,
  onRemoveRead,
  onUpdateDecision,
}: {
  decisions: Decision[];
  coverage: ConvictionCoverage | null;
  savedReads: WatchlistItem[];
  loading: boolean;
  standalone: boolean;
  decisionOnly?: boolean;
  onOpenResearch: (symbol: string) => void;
  onRemoveRead: (symbol: string) => void;
  onUpdateDecision: (decision: Decision, status: "quiet" | "revisited" | "resolved", outcome?: "retired" | null) => Promise<void>;
}) {
  const userDecisions = decisions.filter((decision) => decision.decision_kind === "portfolio_policy");
  const companyViews = decisions.filter((decision) => decision.decision_kind !== "portfolio_policy");
  const notificationsFor = (decision: Decision) => buildDecisionWatchNotifications(decision, coverage);
  const needsAttention = (decision: Decision) => decision.state === "due" || (
    decision.state !== "resolved" && notificationsFor(decision).some((item) => item.status === "attention")
  );
  const visibleDecisions = decisionOnly ? userDecisions : decisions;
  const due = visibleDecisions.filter(needsAttention);
  const quietUserDecisions = userDecisions.filter((decision) => decision.state === "open" && !needsAttention(decision));
  const resolvedUserDecisions = userDecisions.filter((decision) => decision.state === "resolved");
  const quietCompanyViews = companyViews.filter((decision) => !needsAttention(decision));
  const hasAnything = decisionOnly ? userDecisions.length > 0 : decisions.length > 0 || savedReads.length > 0;
  const openDecisionCount = userDecisions.filter((decision) => decision.state === "open").length;
  const hasUserDecisions = userDecisions.length > 0;
  const watchCoverage = decisionOnly
    ? `${openDecisionCount} active decision${openDecisionCount === 1 ? "" : "s"}`
    : [
      userDecisions.length > 0 ? `${userDecisions.length} decision${userDecisions.length === 1 ? "" : "s"}` : null,
      companyViews.length > 0 ? `${companyViews.length} company view${companyViews.length === 1 ? "" : "s"}` : null,
      savedReads.length > 0 ? `${savedReads.length} supporting read${savedReads.length === 1 ? "" : "s"}` : null,
    ].filter(Boolean).join(", ");
  const scheduledCompanyViews = [...quietCompanyViews]
    .filter((decision) => Boolean(decision.revisit_by))
    .sort((a, b) => new Date(a.revisit_by!).getTime() - new Date(b.revisit_by!).getTime());
  const nextScheduled = [...visibleDecisions]
    .filter((decision) => Boolean(decision.revisit_by))
    .sort((a, b) => new Date(a.revisit_by!).getTime() - new Date(b.revisit_by!).getTime())[0] ?? null;
  const priorityCompanyViews = scheduledCompanyViews.slice(0, 3);
  const priorityIds = new Set(priorityCompanyViews.map((decision) => String(decision.id)));
  const remainingCompanyViews = quietCompanyViews.filter((decision) => !priorityIds.has(String(decision.id)));
  const firstAlert = due[0] ? primaryDecisionNotification(notificationsFor(due[0])) : null;
  const watchInsight = due.length > 0
    ? makeRankedInsight({
      id: `watch:due:${due[0]?.id ?? "record"}:${firstAlert?.id ?? "scheduled"}`,
      headline: firstAlert?.title ?? `${due[0]?.symbol === "PORTFOLIO" ? "A portfolio decision" : due[0]?.symbol ?? "A saved decision"} crossed a condition and needs review.`,
      whyItMatters: firstAlert
        ? `${firstAlert.whyItMatters} ${firstAlert.action}`
        : due[0]?.revisit_conditions?.[0] ?? due[0]?.revisit_condition ?? "The saved reason or target may no longer fit the latest evidence.",
      dimensions: { novelty: 0.96, materiality: 0.9, decisionLeverage: 1, confidence: 0.92, obviousness: 0 },
    })
    : !hasUserDecisions
      ? makeRankedInsight({
        id: "watch:no-portfolio-decision",
        headline: "No portfolio decision is being monitored yet.",
        whyItMatters: decisionOnly
          ? "Start from a portfolio priority, choose a target and route, then save the conditions that should bring the decision back."
          : `${companyViews.length} saved company view${companyViews.length === 1 ? " is" : "s are"} supporting research, not an authored target with conditions. Start from a portfolio priority when you are ready to create a decision record.`,
        dimensions: { novelty: 0.82, materiality: 0.78, decisionLeverage: 0.92, confidence: 0.98, obviousness: 0.02 },
      })
    : nextScheduled
      ? makeRankedInsight({
        id: `watch:next:${nextScheduled.id}`,
        headline: `No saved record condition crossed. ${nextScheduled.symbol === "PORTFOLIO" ? "The portfolio decision" : nextScheduled.symbol} is the next scheduled review on ${formatWatchDate(nextScheduled.revisit_by!)}.`,
        whyItMatters: nextScheduled.revisit_conditions?.[0] ?? nextScheduled.revisit_condition ?? "The record remains valid until that review or an observable condition changes.",
        dimensions: { novelty: 0.72, materiality: 0.68, decisionLeverage: 0.78, confidence: 0.94, obviousness: 0.08 },
      })
      : makeRankedInsight({
        id: "watch:no-scheduled-review",
        headline: `No saved decision condition crossed, but none of the ${openDecisionCount} open decision records has a scheduled review date.`,
        whyItMatters: "The monitors can catch observable conditions, but time-based decisions may remain quiet indefinitely unless a review date is recorded.",
        dimensions: { novelty: 0.78, materiality: 0.7, decisionLeverage: 0.86, confidence: 0.96, obviousness: 0.04 },
      });

  const watchPriority = due[0] ?? nextScheduled ?? userDecisions[0] ?? (decisionOnly ? null : companyViews[0]) ?? null;
  const openWatchPriority = () => {
    if (due.length === 0 && (!nextScheduled || !hasUserDecisions)) {
      window.location.hash = "strategy";
      return;
    }
    if (!watchPriority || watchPriority.symbol === "PORTFOLIO" || watchPriority.decision_kind === "portfolio_policy") {
      window.location.hash = "strategy";
      return;
    }
    onOpenResearch(watchPriority.symbol);
  };
  const watchActionLabel = due.length > 0
    ? "Review due record"
    : !hasUserDecisions
      ? "Start a decision"
    : nextScheduled
      ? "Open next record"
      : "Set review dates";

  if (loading && !hasAnything) {
    return <div style={{ padding: "28px 4px", color: "var(--muted)", fontSize: "0.85rem" }}>{decisionOnly ? "Loading decision records…" : "Loading what Dawo is watching…"}</div>;
  }

  return (
    <div className="watchSurface" style={{ marginTop: standalone ? 24 : 14 }}>
      <header className="watchSurfaceHeader">
        <div className="watchSurfaceHeaderCopy">
          <div className="watchSurfaceKicker">{standalone ? "Monitor" : "Decision monitor"}</div>
          <h1>{hasAnything ? watchInsight.headline : "Turn a decision into something Dawo can watch."}</h1>
          <p>
            {hasAnything
              ? watchInsight.whyItMatters
              : "Saved decisions keep the reason, target, accepted route, and conditions that should bring the decision back."}
          </p>
          {hasAnything && !decisionOnly && <InsightFeedback insightId={watchInsight.id} surface="watch" score={watchInsight.score} />}
        </div>
        {hasAnything && (
          <button type="button" className="watchSurfacePrimaryAction" onClick={openWatchPriority}>
            {watchActionLabel}
          </button>
        )}
      </header>

      {!hasAnything ? (
        <div style={{ borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)", padding: "22px 0", display: "grid", gap: 10, maxWidth: 680 }}>
          <strong style={{ color: "var(--text)", fontSize: "0.92rem" }}>Nothing is being monitored yet.</strong>
          <span style={{ color: "var(--text-2)", fontSize: "0.8rem", lineHeight: 1.55 }}>Complete a decision and write what would change it. The record will appear here immediately.</span>
          <a href="#strategy" style={{ color: "var(--accent-text)", fontSize: "0.8rem", fontWeight: 700, justifySelf: "start" }}>Start a decision →</a>
        </div>
      ) : (
        <>
          <section className="watchSummaryGrid" aria-label="Watch summary">
            <WatchStat
              label="Check result"
              value={due.length > 0 ? `${due.length} due` : hasUserDecisions ? "Decision checks quiet" : "No decision records"}
              detail={due.length > 0
                ? "At least one saved record has crossed a revisit condition."
                : hasUserDecisions
                  ? `No saved decision condition crossed across ${openDecisionCount} open decision${openDecisionCount === 1 ? "" : "s"}.`
                  : `${companyViews.length} company view${companyViews.length === 1 ? " is" : "s are"} saved as supporting research.`}
              tone={due.length > 0 ? "warn" : "good"}
            />
            <WatchStat
              label="Next decision review"
              value={hasUserDecisions ? nextWatchDate(userDecisions) : "Not scheduled"}
              detail={hasUserDecisions ? "Based on saved decision review dates when available." : "A review date is added when a decision is recorded."}
            />
            <WatchStat
              label={decisionOnly ? "Active decisions" : "Monitored context"}
              value={watchCoverage || (decisionOnly ? "None" : "Research only")}
              detail={decisionOnly
                ? "Only conditions attached to recorded portfolio decisions are evaluated here."
                : "Only conditions attached to decisions are evaluated here; supporting reads keep their own research monitors."}
            />
          </section>

          {due.length > 0 && <DecisionWatchGroup title="Needs review" items={due} coverage={coverage} onOpenResearch={onOpenResearch} onUpdateDecision={onUpdateDecision} />}
          {quietUserDecisions.length > 0 && <DecisionWatchGroup title="Watching" items={quietUserDecisions} coverage={coverage} onOpenResearch={onOpenResearch} onUpdateDecision={onUpdateDecision} />}
          {resolvedUserDecisions.length > 0 && <DecisionWatchGroup title="Resolved" items={resolvedUserDecisions} coverage={coverage} onOpenResearch={onOpenResearch} onUpdateDecision={onUpdateDecision} />}

          {!decisionOnly && priorityCompanyViews.length > 0 && (
            <DecisionWatchGroup title="Next company checks" items={priorityCompanyViews} coverage={coverage} onOpenResearch={onOpenResearch} onUpdateDecision={onUpdateDecision} />
          )}

          {!decisionOnly && remainingCompanyViews.length > 0 && (
            <details style={{ borderTop: "1px solid var(--border)", paddingTop: 10 }}>
              <summary style={{ cursor: "pointer", color: "var(--text-2)", fontSize: "0.8rem", fontWeight: 700 }}>
                Watched company views ({remainingCompanyViews.length})
              </summary>
              <div style={{ display: "grid", gap: 8, marginTop: 10 }}>
                {remainingCompanyViews.map((decision) => (
                  <DecisionWatchRow key={String(decision.id)} decision={decision} coverage={coverage} onOpenResearch={onOpenResearch} onUpdateDecision={onUpdateDecision} />
                ))}
              </div>
            </details>
          )}

          {!decisionOnly && <details style={{ borderTop: "1px solid var(--border)", paddingTop: 10 }}>
            <summary style={{ cursor: "pointer", color: "var(--text-2)", fontSize: "0.8rem", fontWeight: 700 }}>
              Supporting saved research ({savedReads.length})
            </summary>
            <section style={{ display: "grid", gap: 9, marginTop: 12 }} aria-label="Saved research reads">
              {savedReads.length > 0 ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                  {savedReads.map((item) => <SavedRow key={item.symbol} it={item} onOpen={onOpenResearch} onRemove={onRemoveRead} />)}
                </div>
              ) : (
                <p style={{ margin: 0, color: "var(--muted)", fontSize: "0.78rem", lineHeight: 1.5 }}>No supporting reads saved. Star a company read when it belongs with a decision you are monitoring.</p>
              )}
            </section>
          </details>}
        </>
      )}
    </div>
  );
}

function DecisionWatchGroup({ title, items, coverage, onOpenResearch, onUpdateDecision }: {
  title: string;
  items: Decision[];
  coverage: ConvictionCoverage | null;
  onOpenResearch: (symbol: string) => void;
  onUpdateDecision: (decision: Decision, status: "quiet" | "revisited" | "resolved", outcome?: "retired" | null) => Promise<void>;
}) {
  return (
    <section style={{ display: "grid", gap: 8 }} aria-label={title}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, borderBottom: "1px solid var(--border)", paddingBottom: 7 }}>
        <h2 style={{ margin: 0, color: "var(--text)", fontSize: "0.85rem", letterSpacing: 0 }}>{title}</h2>
        <span style={{ color: "var(--muted)", fontSize: "0.7rem" }}>{items.length}</span>
      </div>
      <div style={{ display: "grid", gap: 8 }}>
        {items.map((decision) => <DecisionWatchRow key={String(decision.id)} decision={decision} coverage={coverage} onOpenResearch={onOpenResearch} onUpdateDecision={onUpdateDecision} />)}
      </div>
    </section>
  );
}

function DecisionWatchRow({ decision, coverage, onOpenResearch, onUpdateDecision }: {
  decision: Decision;
  coverage: ConvictionCoverage | null;
  onOpenResearch: (symbol: string) => void;
  onUpdateDecision: (decision: Decision, status: "quiet" | "revisited" | "resolved", outcome?: "retired" | null) => Promise<void>;
}) {
  const isPolicy = decision.decision_kind === "portfolio_policy";
  const [reviewOpen, setReviewOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const notifications = isPolicy ? buildDecisionWatchNotifications(decision, coverage) : [];
  const primaryNotification = primaryDecisionNotification(notifications);
  const recordSummary = decisionRecordSummary(decision);
  const liveAttention = notifications.some((item) => item.status === "attention");
  const stateTone = decision.state === "due" || liveAttention ? "var(--tone-warn)" : decision.state === "resolved" ? "var(--tone-good)" : "var(--accent-text)";
  const statusLabel = decision.state === "due" || liveAttention
    ? "Needs review"
    : decision.state === "resolved"
      ? "Resolved"
      : decision.record_status === "revisited"
        ? "Revisited"
        : "Quiet";
  const conditions = decision.revisit_conditions?.length
    ? decision.revisit_conditions
    : decision.revisit_condition
      ? [decision.revisit_condition]
      : [];
  const open = () => {
    if (isPolicy) {
      const evidence = decision.evidence && typeof decision.evidence === "object" ? decision.evidence : {};
      const scope = evidence.decision_scope && typeof evidence.decision_scope === "object"
        ? evidence.decision_scope as Record<string, any>
        : {};
      const impact = evidence.live_decision_impact && typeof evidence.live_decision_impact === "object"
        ? evidence.live_decision_impact as Record<string, any>
        : {};
      const acceptedRoute = evidence.accepted_route && typeof evidence.accepted_route === "object"
        ? evidence.accepted_route as Record<string, any>
        : {};
      const symbol = decision.symbol && decision.symbol !== "PORTFOLIO"
        ? decision.symbol.toUpperCase()
        : typeof impact.symbol === "string"
          ? impact.symbol.toUpperCase()
          : null;
      const symbols = Array.isArray(scope.symbols)
        ? scope.symbols.map((item: unknown) => String(item).toUpperCase()).filter(Boolean)
        : symbol
          ? [symbol]
          : [];
      const candidateType = typeof scope.candidate_type === "string"
        ? scope.candidate_type
        : symbol
          ? "single_name"
          : "whole_mix";
      const candidateId = typeof scope.candidate_id === "string" && scope.candidate_id
        ? scope.candidate_id
        : symbol
          ? `single:${symbol}`
          : "mix:whole";
      const rawAction = String(decision.action || "").toLowerCase();
      const action: DecisionWorkspaceAction = rawAction === "trim" || rawAction === "reduce"
        ? "reduce"
        : rawAction === "add" || rawAction === "increase"
          ? "increase"
          : rawAction === "hold" || rawAction === "keep"
            ? "hold"
            : candidateType === "whole_mix" || candidateType === "theme_cluster" || candidateType === "risk_driver"
              ? "reshape"
              : null;
      rememberDecisionWorkspace({
        candidateId,
        candidateType,
        targetKind: scope.target_kind === "cluster" || scope.target_kind === "portfolio_mix" || scope.target_kind === "research"
          ? scope.target_kind
          : symbol
            ? "position"
            : "portfolio_mix",
        title: typeof scope.title === "string" && scope.title
          ? scope.title
          : recordSummary?.statement || (symbol ? `${symbol} decision` : "Portfolio decision"),
        question: decision.reason || recordSummary?.statement || "Review the saved decision against the latest portfolio and evidence.",
        symbols,
        symbol,
        stage: "tracking",
        action,
        currentWeight: numberOrNull(scope.current_weight) ?? numberOrNull(impact.current_weight),
        targetWeight: numberOrNull(scope.target_weight) ?? numberOrNull(impact.target_weight) ?? (symbol ? numberOrNull(decision.target?.position_targets?.[symbol]) : null),
        replacementMode: typeof impact.replacement_mode === "string" ? impact.replacement_mode : null,
        routeYears: numberOrNull(acceptedRoute.years),
        hasRecord: true,
      });
      window.location.hash = "plan";
      return;
    }
    if (decision.symbol && decision.symbol !== "PORTFOLIO") onOpenResearch(decision.symbol);
  };
  const target = decision.target?.position_targets?.[decision.symbol];
  const update = async (status: "quiet" | "revisited" | "resolved", outcome?: "retired" | null, openPlan = false) => {
    setBusy(true);
    setActionError(null);
    try {
      await onUpdateDecision(decision, status, outcome);
      setReviewOpen(false);
      if (openPlan) window.location.hash = "plan";
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not update this record.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "flex-start", padding: "12px 0", borderBottom: "1px solid var(--border-soft)" }}>
      <div style={{ display: "grid", gap: 3, flex: "0 0 110px" }}>
        <strong style={{ color: "var(--text)", fontSize: "0.86rem" }}>{decision.symbol === "PORTFOLIO" ? "Portfolio decision" : decision.symbol}</strong>
        <span style={{ color: "var(--muted)", fontSize: "0.64rem" }}>{isPolicy ? "Your decision" : "Saved company view"}</span>
        <span style={{ color: stateTone, fontSize: "0.68rem", fontWeight: 750 }}>{statusLabel}</span>
        {decision.decided_on ? <span style={{ color: "var(--muted)", fontSize: "0.66rem" }}>{decision.decided_on}</span> : null}
      </div>
      <div style={{ display: "grid", gap: 5, minWidth: 0, flex: "1 1 260px" }}>
        <div style={{ color: "var(--text)", fontSize: "0.8rem", lineHeight: 1.5 }}>
          {recordSummary?.statement ? (
            <strong>{recordSummary.statement}</strong>
          ) : (
            <>
              <strong style={{ textTransform: "capitalize" }}>{decision.action || "recorded"}</strong>
              {target != null ? ` to ${(target * 100).toFixed(1)}%` : ""}
              {decision.reason ? ` · ${decision.reason}` : ""}
            </>
          )}
        </div>
        <div style={{ color: conditions.length ? "var(--text-2)" : "var(--muted)", fontSize: "0.74rem", lineHeight: 1.5 }}>
          <span style={{ fontWeight: 700 }}>Next check: </span>{conditions[0] || "No revisit condition recorded."}
        </div>
        {isPolicy && primaryNotification && (
          <DecisionConditionAlert notification={primaryNotification} count={notifications.length} />
        )}
        {isPolicy && (decision.events?.length ?? 0) > 0 && (
          <details className="decisionRecordTimeline">
            <summary>History · {decision.events?.length}</summary>
            <ol>
              {decision.events?.slice(0, 6).map((event, index) => (
                <li key={`${event.at ?? "event"}-${index}`}>
                  <span>{event.type === "reviewed" ? "Reviewed" : event.type === "reopened" ? "Reopened" : event.type === "resolved" ? "Resolved" : event.type === "revised" ? "New version" : "Recorded"}</span>
                  <strong>{event.note || event.status || "Decision updated"}</strong>
                  {event.at && <time dateTime={event.at}>{formatWatchDate(event.at)}</time>}
                </li>
              ))}
            </ol>
          </details>
        )}
      </div>
      <div style={{ display: "grid", gap: 7, justifyItems: "end", marginLeft: "auto" }}>
        <button type="button" onClick={open} style={{ font: "inherit", fontSize: "0.72rem", fontWeight: 700, color: "var(--accent-text)", background: "transparent", border: 0, padding: "3px 0", cursor: "pointer", whiteSpace: "nowrap" }}>
          {isPolicy ? "Open decision" : "Open read"} →
        </button>
        {isPolicy && (
          <button type="button" onClick={() => setReviewOpen((value) => !value)} aria-expanded={reviewOpen} style={{ ...clearBtn, padding: "3px 8px" }}>
            {decision.state === "resolved" ? "Reopen" : "Review"}
          </button>
        )}
      </div>
      {isPolicy && reviewOpen && (
        <div style={{ flex: "1 0 100%", display: "flex", gap: 7, justifyContent: "flex-end", alignItems: "center", flexWrap: "wrap", paddingTop: 2 }}>
          {decision.state === "resolved" ? (
            <button type="button" disabled={busy} onClick={() => void update("revisited", null, true)} style={clearBtn}>Reopen and revise</button>
          ) : (
            <>
              <button type="button" disabled={busy} onClick={() => void update("quiet")} style={clearBtn}>Still holds</button>
              <button type="button" disabled={busy} onClick={() => void update("revisited", null, true)} style={clearBtn}>Revise decision</button>
              <button type="button" disabled={busy} onClick={() => void update("resolved", "retired")} style={clearBtn}>Retire record</button>
            </>
          )}
          {busy && <span style={{ color: "var(--muted)", fontSize: "0.7rem" }}>Updating…</span>}
          {actionError && <span style={{ color: "var(--tone-bad)", fontSize: "0.7rem" }}>{actionError}</span>}
        </div>
      )}
    </article>
  );
}

function DecisionConditionAlert({ notification, count }: { notification: DecisionWatchNotification; count: number }) {
  const tone = notification.status === "attention"
    ? "var(--tone-warn)"
    : notification.status === "changed"
      ? "var(--accent-text)"
      : notification.status === "unavailable"
        ? "var(--tone-bad)"
        : "var(--tone-good)";
  const status = notification.status === "attention"
    ? "Action warranted"
    : notification.status === "changed"
      ? "Changed"
      : notification.status === "manual"
        ? "Manual check"
        : notification.status === "unavailable"
          ? "Data unavailable"
          : "Quiet";
  return (
    <div
      data-decision-watch-alert
      data-status={notification.status}
      style={{ display: "grid", gap: 7, marginTop: 4, borderLeft: `3px solid ${tone}`, padding: "9px 10px", background: "var(--card2)", borderRadius: 6 }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
        <strong style={{ color: "var(--text)", fontSize: "0.78rem" }}>{notification.title}</strong>
        <span style={{ color: tone, fontSize: "0.64rem", fontWeight: 750 }}>{status} · {count} condition{count === 1 ? "" : "s"}</span>
      </div>
      <div style={{ display: "grid", gap: 4, color: "var(--text-2)", fontSize: "0.72rem", lineHeight: 1.5 }}>
        <span><b style={{ color: "var(--text)" }}>What changed:</b> {notification.whatChanged}</span>
        <span><b style={{ color: "var(--text)" }}>Why it matters:</b> {notification.whyItMatters}</span>
        <span><b style={{ color: "var(--text)" }}>Action now:</b> {notification.action}</span>
      </div>
    </div>
  );
}

function SavedRow({ it, onOpen, onRemove }: {
  it: WatchlistItem;
  onOpen: (sym: string) => void;
  onRemove: (sym: string) => void;
}) {
  const dc = it.day_change_pct;
  const dcColor = dc == null ? "var(--muted)" : dc >= 0 ? "var(--tone-good, #34d399)" : "var(--tone-bad, #f87171)";
  const fmtPct = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`);
  const notes = parseSavedIdeaNotes(it.notes);
  return (
    <div
      onClick={() => onOpen(it.symbol)}
      className="savedResearchRow"
    >
      <button
        onClick={(e) => { e.stopPropagation(); onRemove(it.symbol); }}
        title="Remove from saved" aria-label="Remove from saved"
        className="savedResearchStar"
      >★</button>
      <div className="savedResearchBody">
        <div className="savedResearchTop">
          <span className="savedResearchSymbol rd-display">{it.symbol}</span>
          {notes?.sourceLabel && <span className="savedResearchSource">{notes.sourceLabel}</span>}
          {it.analyst_view && (
            <span className={`savedResearchView savedResearchView_${it.analyst_view.toLowerCase()}`}>
              {it.analyst_view === "POSITIVE" ? "Undervalued"
                : it.analyst_view === "NEGATIVE" ? "Overvalued" : "Fair value"}
            </span>
          )}
          <span className="savedResearchSpacer" />
          <span className="savedResearchPrice rd-num">
            {it.price == null ? "—" : `$${it.price.toFixed(2)}`}
          </span>
          <span className="savedResearchMove rd-num" style={{ color: dcColor }}>
            {fmtPct(dc)}
          </span>
        </div>
        <p className="savedResearchReason">
          {notes?.reason || "Saved for a full read or follow-up check."}
        </p>
        <div className="savedResearchNext">
          <span>Next check</span>
          <b>{notes?.nextCheck || "Open the read and decide what would change your view."}</b>
        </div>
      </div>
    </div>
  );
}

function MarketLiveFallback() {
  return (
    <div className="marketLiveFallback">
      <div>
        <span className="marketLiveFallbackEyebrow">Market read</span>
        <h2>Live backdrop while the synthesized read refreshes</h2>
        <p>
          Use the live macro panels below for rates, credit, cycle, news, and sector pressure. Dawo will replace this with the synthesized regime read once the daily orchestration finishes.
        </p>
      </div>
      <div className="marketLiveFallbackGrid">
        <span><b>Rates</b> live indicators</span>
        <span><b>Credit</b> stress checks</span>
        <span><b>Sectors</b> portfolio pressure</span>
      </div>
    </div>
  );
}

type SavedIdeaNotes = {
  reason?: string;
  nextCheck?: string;
  sourceLabel?: string;
};

function makeIdeaWatchNote(idea: IdeaCandidate, ctx: {
  reason: string;
  caveat: string;
  score: number | null;
  runId: string | null;
  channel: string;
}): string {
  return JSON.stringify({
    source: "research_candidate",
    source_label: ctx.channel,
    reason: ctx.reason,
    next_check: ctx.caveat || "Open the full read to test the driver math, valuation bridge, and evidence behind the filter.",
    score: ctx.score,
    run_id: ctx.runId,
    channel: idea.channel,
    has_full_read: !!idea.has_full_read,
    saved_at: new Date().toISOString(),
  });
}

function parseSavedIdeaNotes(raw: string | null | undefined): SavedIdeaNotes | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return null;
    return {
      reason: typeof parsed.reason === "string" ? parsed.reason : undefined,
      nextCheck: typeof parsed.next_check === "string" ? parsed.next_check : undefined,
      sourceLabel: typeof parsed.source_label === "string" ? parsed.source_label : undefined,
    };
  } catch {
    return { reason: raw };
  }
}

const clearBtn: React.CSSProperties = {
  fontSize: "0.72rem", color: "var(--muted)", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 8, padding: "4px 10px", cursor: "pointer",
};

const candidateControlBtn: React.CSSProperties = {
  appearance: "none",
  border: "1px solid var(--border-soft)",
  background: "transparent",
  color: "var(--text-2)",
  borderRadius: 999,
  padding: "2px 7px",
  fontSize: "0.68rem",
  fontWeight: 650,
  cursor: "pointer",
};

function portfolioPositionItems(value: any): any[] {
  return Array.isArray(value?.items) ? value.items : Array.isArray(value?.positions) ? value.positions : [];
}

function holdingsFromPositions(items: any[]): EnrichedHolding[] {
  const total = items.reduce((sum, p) => sum + safeNumber(p?.mkt_value), 0);
  return items
    .filter((p) => p?.symbol)
    .map((p) => {
      const mktValue = numberOrNull(p?.mkt_value);
      return {
        symbol: String(p.symbol).toUpperCase(),
        qty: p.qty ?? null,
        avg_cost: p.avg_cost ?? null,
        mkt_price: p.mkt_price ?? p.price ?? null,
        price: p.price ?? p.mkt_price ?? null,
        mkt_value: mktValue,
        current_weight: p.current_weight ?? (total > 0 && mktValue != null ? (mktValue / total) * 100 : null),
        day_change_pct: p.day_change_pct ?? null,
        sector: p.sector ?? null,
        industry: p.industry ?? null,
        asset_class: p.asset_class ?? "Equities",
        covered: false,
      };
    });
}

function mergePositionOverlay(enriched: EnrichedHolding[], fallback: EnrichedHolding[]): EnrichedHolding[] {
  if (!enriched.length) return fallback;
  if (!fallback.length) return enriched;
  const overlay = new Map(fallback.map((h) => [h.symbol.toUpperCase(), h]));
  return enriched.map((h) => {
    const position = overlay.get((h.symbol || "").toUpperCase());
    if (!position) return h;
    return {
      ...h,
      price: h.price ?? position.price ?? position.mkt_price ?? null,
      mkt_price: h.mkt_price ?? position.mkt_price ?? position.price ?? null,
      mkt_value: h.mkt_value ?? position.mkt_value ?? null,
      avg_cost: h.avg_cost ?? position.avg_cost ?? null,
      qty: h.qty ?? position.qty ?? null,
      day_change_pct: h.day_change_pct ?? position.day_change_pct ?? null,
      current_weight: h.current_weight ?? position.current_weight ?? null,
      sector: h.sector ?? position.sector ?? null,
      industry: h.industry ?? position.industry ?? null,
    };
  });
}

function holdingWeightPct(h: EnrichedHolding | undefined, totalValue: number): number {
  if (!h) return 0;
  const value = safeNumber(h.mkt_value);
  if (totalValue > 0 && value > 0) return (value / totalValue) * 100;
  const direct = numberOrNull(h.current_weight);
  return direct == null ? 0 : direct;
}

function safeNumber(v: unknown): number {
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
}

function numberOrNull(v: unknown): number | null {
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function finiteOrUndefined(v: unknown): number | undefined {
  const n = Number(v);
  return Number.isFinite(n) ? n : undefined;
}

function formatPct(v: number, digits = 1): string {
  return Number.isFinite(v) ? `${v.toFixed(digits)}%` : "—";
}

function signedPct(v: number, digits = 1): string {
  if (!Number.isFinite(v)) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

function formatGrowthPct(v: number): string {
  if (!Number.isFinite(v)) return "—";
  const pct = Math.abs(v) <= 2 ? v * 100 : v;
  return signedPct(pct, Math.abs(pct) >= 100 ? 0 : 1);
}

function formatYieldPct(v: number): string {
  if (!Number.isFinite(v)) return "—";
  const pct = Math.abs(v) <= 1 ? v * 100 : v;
  return `${pct.toFixed(pct >= 10 ? 0 : 1)}%`;
}

function formatMoney(v: number, digits = 0): string {
  if (!Number.isFinite(v) || v <= 0) return "—";
  return `$${v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

function compactMoney(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (!Number.isFinite(n) || n <= 0) return "$0";
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`;
  if (n >= 1_000) return `$${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1)}k`;
  return `$${n.toFixed(0)}`;
}

function compactLargeMoney(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (!Number.isFinite(n) || n <= 0) return "$0";
  if (n >= 1_000_000_000_000) return `$${(n / 1_000_000_000_000).toFixed(n >= 10_000_000_000_000 ? 0 : 1)}T`;
  if (n >= 1_000_000_000) return `$${(n / 1_000_000_000).toFixed(n >= 100_000_000_000 ? 0 : 1)}B`;
  return compactMoney(n);
}

function cleanSentence(v: string | null | undefined): string {
  const s = String(v || "").replace(/\s+/g, " ").trim();
  if (!s) return "";
  return s.length > 150 ? `${s.slice(0, 147).trimEnd()}…` : s;
}

function normalizeView(view: string | null | undefined): { label: string; className: string } {
  const raw = String(view || "").toUpperCase();
  if (["BUY", "ADD", "POSITIVE", "OVERWEIGHT"].includes(raw)) return { label: "Positive", className: "isPositive" };
  if (["SELL", "TRIM", "EXIT", "NEGATIVE", "UNDERWEIGHT"].includes(raw)) return { label: "Negative", className: "isNegative" };
  if (["HOLD", "NEUTRAL", "FAIR_VALUE"].includes(raw)) return { label: "Neutral", className: "isNeutral" };
  return { label: "Dawo view pending", className: "isPending" };
}
