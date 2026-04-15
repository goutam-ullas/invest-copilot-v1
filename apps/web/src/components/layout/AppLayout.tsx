"use client";

import { useState, useCallback, useEffect } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopNav } from "./TopNav";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
import { AnalysisTerminal } from "@/components/screens/AnalysisTerminal";
import { ResearchScreen } from "@/components/screens/ResearchScreen";
import { SlideOver } from "@/components/shared/SlideOver";
import { StockResearchCardV2 } from "@/components/research/StockResearchCardV2";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";
import { GoalFormPanel } from "@/components/strategy/GoalFormPanel";
import { HoldingDetailV2 } from "@/components/portfolio/HoldingDetailV2";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { portfolioImportCsv, portfolioReview, portfolioPositions, portfolioXray, portfolioEnrichedHoldings, portfolioAccounts, snaptradeConnectUrl, clearApiCache } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import { ActionsPanel } from "@/components/actions/ActionsPanel";
import { FeedbackButton } from "@/components/feedback/FeedbackButton";
// BetaWelcomeModal retired — Pro trial now auto-activated during onboarding

export type Screen = "portfolio" | "analysis" | "research";
export type SlideOverContent =
  | { type: "research"; symbol: string; context?: ResearchContext }
  | { type: "holding_detail"; symbol: string; holdingData?: any; context?: ResearchContext }
  | { type: "csv_import" }
  | { type: "goal_form"; onSave?: () => void }
  | null;

function screenFromHash(): Screen {
  if (typeof window === "undefined") return "portfolio";
  const h = window.location.hash.replace("#", "");
  if (h === "analysis" || h === "research") return h as Screen;
  if (h === "strategy") return "analysis"; // backward compat
  return "portfolio";
}

export function AppLayout() {
  const [screen, setScreen] = useState<Screen>(screenFromHash);
  const [slideOver, setSlideOver] = useState<SlideOverContent>(null);
  const { chatDrawerOpen, toggleChatDrawer, sendMessage } = useChat();
  const { planTier, isDemoSession, endDemoSession } = useAuth();
  const [userAccounts, setUserAccounts] = useState<string[]>([]);
  const [copilotOpen, setCopilotOpen] = useState(true);
  const [showAllConvos, setShowAllConvos] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [copilotExpanded, setCopilotExpanded] = useState(false);
  const [showCsvModal, setShowCsvModal] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [headerCollapsed, setHeaderCollapsed] = useState(false);
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false);
  const [mobileActionsOpen, setMobileActionsOpen] = useState(false);
  const [analysisData, setAnalysisData] = useState<{ positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }>({
    positions: [], totalValue: 0, attentionItems: [], missingSectors: [],
  });
  const [actionsDataLoaded, setActionsDataLoaded] = useState(false);
  const handleAnalysisDataReady = useCallback((data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => {
    setAnalysisData(data);
    setActionsDataLoaded(true);
  }, []);
  const [refreshKey, setRefreshKey] = useState(0);

  // Listen for portfolio-imported events to refresh screens + AppLayout data
  useEffect(() => {
    const handler = () => {
      setRefreshKey((k) => k + 1);
      refetchAppData();
    };
    window.addEventListener("portfolio-imported", handler);
    return () => window.removeEventListener("portfolio-imported", handler);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Escape key exits demo mode
  useEffect(() => {
    if (!isDemoSession) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        endDemoSession();
        window.location.href = "/";
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [isDemoSession, endDemoSession]);
  const [enrichedHoldings, setEnrichedHoldings] = useState<any[]>([]);
  const [headerLoading, setHeaderLoading] = useState(true);
  const [copilotWidth, setCopilotWidth] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_copilot_width");
      return saved ? parseInt(saved) : 400;
    }
    return 400;
  });
  const [actionsWidth, setActionsWidth] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_actions_width");
      return saved ? parseInt(saved) : 320;
    }
    return 320;
  });

  const handleResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = copilotWidth;
    const onMove = (ev: MouseEvent) => {
      const newW = Math.max(280, Math.min(700, startW + (ev.clientX - startX)));
      setCopilotWidth(newW);
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      localStorage.setItem("dawo_copilot_width", String(copilotWidth));
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [copilotWidth]);

  const handleActionsResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = actionsWidth;
    const onMove = (ev: MouseEvent) => {
      const newW = Math.max(240, Math.min(500, startW - (ev.clientX - startX)));
      setActionsWidth(newW);
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      localStorage.setItem("dawo_actions_width", String(actionsWidth));
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [actionsWidth]);

  // Fetch portfolio data for header metrics + ActionsPanel
  const refetchAppData = useCallback(async () => {
    try {
      const [reviewResp, posResp, xrayResp, enrichedResp, acctsResp] = await Promise.allSettled([
        portfolioReview().catch(() => null),
        portfolioPositions().catch(() => null),
        portfolioXray().catch(() => null),
        portfolioEnrichedHoldings().catch(() => null),
        portfolioAccounts().catch(() => null),
      ]);
      const items = reviewResp.status === "fulfilled" ? (reviewResp.value?.review?.attention_items || []) : [];
      const positions = posResp.status === "fulfilled" ? (posResp.value?.positions || []) : [];
      const xrayRaw: any = xrayResp.status === "fulfilled" ? (xrayResp.value?.xray || xrayResp.value || null) : null;
      const totalValue = positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0);
      const missingSectors: string[] = xrayRaw?.missing_sectors || [];
      const holdings = enrichedResp.status === "fulfilled" ? (enrichedResp.value?.holdings || enrichedResp.value || []) : [];
      if (Array.isArray(holdings) && holdings.length > 0) setEnrichedHoldings(holdings);
      setHeaderLoading(false);
      const rawAccts = acctsResp.status === "fulfilled" ? (acctsResp.value?.accounts || []) : [];
      const accts: string[] = rawAccts.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean);
      if (accts.length > 0) setUserAccounts(accts);
      setAnalysisData((prev) => ({
        positions: positions.length > 0 ? positions : prev.positions,
        totalValue: totalValue > 0 ? totalValue : prev.totalValue,
        attentionItems: items.length > 0 ? items : prev.attentionItems,
        missingSectors: missingSectors.length > 0 ? missingSectors : prev.missingSectors,
      }));
    } catch {
      // Non-critical — ActionsPanel will derive items client-side
    } finally {
      setActionsDataLoaded(true);
    }
  }, []);

  // Fetch on mount
  useEffect(() => {
    refetchAppData();
  }, [refetchAppData]);

  // Sync hash → state on popstate (browser back/forward)
  useEffect(() => {
    const onHash = () => setScreen(screenFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const openResearch = useCallback((symbol: string, context?: ResearchContext) => {
    setSlideOver({ type: "research", symbol, context });
  }, []);

  const openHoldingDetail = useCallback((symbol: string, holdingData?: any) => {
    setSlideOver({ type: "holding_detail", symbol, holdingData });
  }, []);

  const navigate = useCallback((s: Screen) => {
    setScreen(s);
    setSlideOver(null);
    if (s === "portfolio") {
      history.replaceState(null, "", window.location.pathname);
    } else {
      window.location.hash = s;
    }
  }, []);

  const handleConnectBroker = useCallback(async () => {
    setConnectError(null);
    try {
      const res = await snaptradeConnectUrl();
      if (res?.redirect_url) {
        window.location.href = res.redirect_url;
      } else {
        setConnectError("No redirect URL received. Please try again.");
      }
    } catch (e: any) {
      const msg = e?.message || "Failed to connect brokerage. Please sign out and sign in again.";
      setConnectError(msg);
    }
  }, []);

  return (
    <div className="appLayout">
      <TopNav
        screen={screen}
        onNavigate={navigate}
        copilotOpen={copilotOpen}
        onToggleCopilot={() => setCopilotOpen((p) => !p)}
        onImportCsv={() => setShowCsvModal(true)}
        onConnectBroker={handleConnectBroker}
        onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
      />

      {connectError && (
        <div style={{
          position: "fixed", top: 60, left: "50%", transform: "translateX(-50%)", zIndex: 9999,
          background: "rgba(239,68,68,0.95)", color: "#fff", padding: "10px 20px", borderRadius: 10,
          fontSize: "0.84rem", fontWeight: 500, maxWidth: 500, textAlign: "center",
          boxShadow: "0 4px 20px rgba(0,0,0,0.3)",
        }}>
          {connectError}
          <button onClick={() => setConnectError(null)} style={{
            marginLeft: 12, background: "rgba(255,255,255,0.2)", border: "none", color: "#fff",
            borderRadius: 4, padding: "2px 8px", cursor: "pointer", fontSize: "0.78rem",
          }}>✕</button>
        </div>
      )}

      {isDemoSession && (
        <div className="demoBanner">
          <span className="demoBannerText">You&apos;re exploring a sample portfolio&ensp;·&ensp;Sign up free to analyse your own holdings</span>
          <a href="/login" onClick={() => endDemoSession()} className="demoBannerBtn">Create account</a>
          <a href="/login?plan=pro" onClick={() => endDemoSession()} className="demoBannerBtnPro">Start Pro trial</a>
          <button onClick={() => { endDemoSession(); window.location.href = "/"; }} className="demoBannerExit">✕ Exit demo</button>
        </div>
      )}

      <div className="appLayoutBody">
        {/* Ask Dawo Panel — LEFT side on all tabs */}
        {copilotOpen ? (
          <>
            <aside className="copilotZone" style={copilotExpanded ? { flex: 1 } : { width: copilotWidth }}>
              <CopilotPanel
                screen={screen}
                onOpenResearch={openResearch}
                onNavigate={navigate}
                onClose={() => { setCopilotOpen(false); setShowAllConvos(false); setCopilotExpanded(false); }}
                initialShowSessions={showAllConvos}
                expanded={copilotExpanded}
                onToggleExpand={() => setCopilotExpanded((p) => !p)}
                onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                onImportCsv={() => setShowCsvModal(true)}
              />
            </aside>
            {!copilotExpanded && <div className="resizeHandle" onMouseDown={handleResizeStart} />}
          </>
        ) : (
          <div className="copilotCollapsed">
            <button className="copilotCollapsedBtn" onClick={() => { setShowAllConvos(false); setCopilotOpen(true); }} title="Open Ask Dawo">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 18 15 12 9 6" /></svg>
            </button>
            <button className="copilotCollapsedBtn" onClick={() => { setShowAllConvos(true); setCopilotOpen(true); }} title="All conversations">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><line x1="9" y1="10" x2="15" y2="10"/></svg>
            </button>
            <button className="copilotCollapsedBtn" onClick={() => { setCopilotOpen(true); }} title="New conversation">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
            </button>
          </div>
        )}

        {/* Content Zone */}
        <main className="contentZone" style={copilotExpanded ? { display: "none" } : undefined}>
          {/* Persistent header metrics — inside content zone only */}
          {(() => {
            const tv = analysisData.totalValue || enrichedHoldings.reduce((s: number, h: any) => s + (h.mkt_value || 0), 0);
            const dp = enrichedHoldings.reduce((s: number, h: any) => {
              const price = h.price || h.mkt_price || 0;
              const pct = h.day_change_pct || 0;
              const prev = pct !== 0 ? price / (1 + pct / 100) : price;
              return s + (price - prev) * (h.qty || 0);
            }, 0);
            const dpPct = tv > 0 ? (dp / (tv - dp)) * 100 : 0;
            const pnl = enrichedHoldings.reduce((s: number, h: any) => s + (h.unrealized_pnl || 0), 0);
            const pnlPct = tv > Math.abs(pnl) ? (pnl / (tv - pnl)) * 100 : 0;
            const cnt = enrichedHoldings.length || analysisData.positions.length || 0;
            return (
              <div className={`persistentHeader ${headerCollapsed ? "persistentHeaderCollapsed" : ""}`}>
                {headerCollapsed ? (
                  <div className="headerCollapsedRow">
                    <span className="headerCollapsedValue">{headerLoading ? "—" : tv > 0 ? `$${tv.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}</span>
                    <span className={dp >= 0 ? "positive" : "negative"} style={{ fontSize: "0.82rem" }}>
                      {headerLoading ? "" : <>{dp >= 0 ? "+" : ""}{dp.toLocaleString(undefined, { maximumFractionDigits: 0 })} ({dpPct >= 0 ? "+" : ""}{dpPct.toFixed(1)}%)</>}
                    </span>
                  </div>
                ) : (
                  <div className="holdingsMetrics">
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Total Value</span>
                      <span className="holdingsMetricValue">{headerLoading ? "—" : tv > 0 ? `$${tv.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}</span>
                    </div>
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Day Change</span>
                      <span className={`holdingsMetricValue ${dp >= 0 ? "positive" : "negative"}`}>
                        {headerLoading ? "—" : <>{dp >= 0 ? "+" : ""}{dp.toLocaleString(undefined, { maximumFractionDigits: 0 })} ({dpPct >= 0 ? "+" : ""}{dpPct.toFixed(1)}%)</>}
                      </span>
                    </div>
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Unrealized P&L</span>
                      <span className={`holdingsMetricValue ${pnl >= 0 ? "positive" : "negative"}`}>
                        {headerLoading ? "—" : <>{pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })} ({pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%)</>}
                      </span>
                    </div>
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Positions</span>
                      <span className="holdingsMetricValue">{headerLoading ? "—" : cnt || "—"}</span>
                    </div>
                  </div>
                )}
                <button className="headerCollapseBtn" onClick={() => setHeaderCollapsed(p => !p)} title={headerCollapsed ? "Expand metrics" : "Collapse metrics"}>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    {headerCollapsed ? <polyline points="6 9 12 15 18 9" /> : <polyline points="18 15 12 9 6 15" />}
                  </svg>
                </button>
              </div>
            );
          })()}
          {screen === "portfolio" && (
            <PortfolioScreen
              key={refreshKey}
              onOpenResearch={openResearch}
              onOpenHoldingDetail={openHoldingDetail}
              onUploadCSV={() => setShowCsvModal(true)}
            />
          )}
          {screen === "analysis" && (
            <AnalysisTerminal
              key={refreshKey}
              onOpenResearch={openResearch}
              onDataReady={handleAnalysisDataReady}
            />
          )}
          {screen === "research" && (
            <ResearchScreen key={refreshKey} onOpenResearch={openResearch} />
          )}
        </main>

        {/* Actions Panel — RIGHT side, all tabs (collapsed by default) */}
        {!copilotExpanded && (
          <>
            {actionsOpen && <div className="resizeHandle" onMouseDown={handleActionsResizeStart} />}
            <div style={actionsOpen ? { width: actionsWidth, flexShrink: 0 } : undefined}>
              <ActionsPanel
                positions={analysisData.positions}
                totalValue={analysisData.totalValue}
                attentionItems={analysisData.attentionItems}
                missingSectors={analysisData.missingSectors}
                collapsed={!actionsOpen}
                onToggle={() => setActionsOpen((p) => !p)}
                dataLoaded={actionsDataLoaded}
              />
            </div>
          </>
        )}
      </div>

      {/* Slide-over for Research / HoldingDetail / Broker */}
      {slideOver && (
        <SlideOver onClose={() => setSlideOver(null)}>
          {slideOver.type === "research" && (
            <ErrorBoundary label={`slideover-research-${slideOver.symbol}`}>
              <StockResearchCardV2
                symbol={slideOver.symbol}
                context={slideOver.context}
                onAskDawo={(prompt) => { sendMessage(prompt); if (!copilotOpen) setCopilotOpen(true); }}
              />
            </ErrorBoundary>
          )}
          {slideOver.type === "holding_detail" && (
            <ErrorBoundary label={`slideover-holding-${slideOver.symbol}`}>
              <HoldingDetailV2
                symbol={slideOver.symbol}
                holdingData={slideOver.holdingData}
                onClose={() => setSlideOver(null)}
                onRefresh={() => window.dispatchEvent(new Event("portfolio-imported"))}
                onAskDawo={(prompt) => { sendMessage(prompt); if (!copilotOpen) setCopilotOpen(true); }}
                opportunityContext={slideOver.context}
              />
            </ErrorBoundary>
          )}
          {/* csv_import and broker_connect now handled directly (no SlideOver) */}
          {slideOver.type === "goal_form" && (
            <GoalFormPanel onClose={() => { setSlideOver(null); slideOver.onSave?.(); }} />
          )}
        </SlideOver>
      )}

      {/* CSV Upload Modal — rendered at top level, not inside SlideOver */}
      {showCsvModal && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null, accountType?: string | null) => {
            await portfolioImportCsv(file, accountId ?? undefined, mode, accountType ?? undefined);
            setShowCsvModal(false);
            clearApiCache();
            window.dispatchEvent(new Event("portfolio-imported"));
          }}
          onClose={() => setShowCsvModal(false)}
          planTier={planTier || undefined}
          accounts={userAccounts}
          isDemoSession={isDemoSession}
        />
      )}

      {/* BetaWelcomeModal retired — Pro trial now auto-activated during onboarding */}

      {/* Feedback Button (bottom-right) */}
      <FeedbackButton />

      {/* Mobile: Chat FAB */}
      <button
        className={`mobileChatFab ${chatDrawerOpen ? "mobileChatFabActive" : ""}`}
        onClick={() => { toggleChatDrawer(); setMobileActionsOpen(false); setMobileMoreOpen(false); }}
        aria-label={chatDrawerOpen ? "Close chat" : "Ask Dawo"}
      >
        {chatDrawerOpen ? (
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
          </svg>
        ) : (
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </svg>
        )}
      </button>

      {/* Mobile: Chat Drawer Overlay */}
      {chatDrawerOpen && (
        <div className="mobileChatOverlay" onClick={(e) => { if (e.target === e.currentTarget) toggleChatDrawer(); }}>
          <div className="mobileChatDrawer">
            <CopilotPanel
              screen={screen}
              onOpenResearch={openResearch}
              onNavigate={(s) => { navigate(s); toggleChatDrawer(); }}
              onClose={toggleChatDrawer}
            />
          </div>
        </div>
      )}

      {/* Mobile: Actions Drawer Overlay */}
      {mobileActionsOpen && (
        <div className="mobileActionsOverlay" onClick={(e) => { if (e.target === e.currentTarget) setMobileActionsOpen(false); }}>
          <div className="mobileActionsDrawer">
            <ActionsPanel
              positions={analysisData.positions}
              totalValue={analysisData.totalValue}
              attentionItems={analysisData.attentionItems}
              missingSectors={analysisData.missingSectors}
              collapsed={false}
              onToggle={() => setMobileActionsOpen(false)}
              dataLoaded={actionsDataLoaded}
            />
          </div>
        </div>
      )}

      {/* Mobile: Bottom Tab Bar */}
      <nav className="mobileBottomBar">
        {(["portfolio", "analysis", "research"] as Screen[]).map((s) => (
          <button
            key={s}
            className={`mobileTab ${screen === s ? "mobileTabActive" : ""}`}
            onClick={() => navigate(s)}
          >
            {s === "portfolio" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
            )}
            {s === "analysis" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>
            )}
            {s === "research" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
            )}
            <span>{s === "analysis" ? "Analysis" : s.charAt(0).toUpperCase() + s.slice(1)}</span>
          </button>
        ))}
        <button
          className={`mobileTab ${mobileActionsOpen ? "mobileTabActive" : ""}`}
          onClick={() => { setMobileActionsOpen((p) => !p); toggleChatDrawer && chatDrawerOpen && toggleChatDrawer(); setMobileMoreOpen(false); }}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
          <span>Actions</span>
        </button>
        <button className="mobileTab" onClick={() => { setMobileMoreOpen(!mobileMoreOpen); setMobileActionsOpen(false); }}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/></svg>
          <span>More</span>
        </button>
        {mobileMoreOpen && (
          <div className="mobileMoreSheet" onClick={() => setMobileMoreOpen(false)}>
            <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) }); }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>
              Set Goal
            </button>
            <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); setShowCsvModal(true); }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
              Import CSV
            </button>
            <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); handleConnectBroker(); }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/></svg>
              Connect Broker
            </button>
          </div>
        )}
      </nav>
    </div>
  );
}
