"use client";

import { useState, useCallback, useEffect } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopNav } from "./TopNav";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
import { AnalysisTerminal } from "@/components/screens/AnalysisTerminal";
import { ResearchScreen } from "@/components/screens/ResearchScreen";
import { SlideOver } from "@/components/shared/SlideOver";
import { StockResearchCard } from "@/components/artifacts/StockResearchCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";
import { GoalFormPanel } from "@/components/strategy/GoalFormPanel";
import { HoldingDetail } from "@/components/portfolio/HoldingDetail";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { portfolioImportCsv, portfolioReview, portfolioPositions, portfolioXray } from "@/lib/client";
import { ActionsPanel } from "@/components/actions/ActionsPanel";

export type Screen = "portfolio" | "strategy" | "research";
export type SlideOverContent =
  | { type: "research"; symbol: string }
  | { type: "holding_detail"; symbol: string; holdingData?: any }
  | { type: "broker_connect" }
  | { type: "csv_import" }
  | { type: "goal_form"; onSave?: () => void }
  | null;

function screenFromHash(): Screen {
  if (typeof window === "undefined") return "portfolio";
  const h = window.location.hash.replace("#", "");
  if (h === "strategy" || h === "research") return h;
  return "portfolio";
}

export function AppLayout() {
  const [screen, setScreen] = useState<Screen>(screenFromHash);
  const [slideOver, setSlideOver] = useState<SlideOverContent>(null);
  const { chatDrawerOpen, toggleChatDrawer } = useChat();
  const [copilotOpen, setCopilotOpen] = useState(true);
  const [showAllConvos, setShowAllConvos] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [showCsvModal, setShowCsvModal] = useState(false);
  const [analysisData, setAnalysisData] = useState<{ positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }>({
    positions: [], totalValue: 0, attentionItems: [], missingSectors: [],
  });
  const [actionsDataLoaded, setActionsDataLoaded] = useState(false);
  const [copilotWidth, setCopilotWidth] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_copilot_width");
      return saved ? parseInt(saved) : 400;
    }
    return 400;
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

  // Fetch portfolio data on mount for ActionsPanel (so it has data on all tabs)
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [reviewResp, posResp, xrayResp] = await Promise.allSettled([
          portfolioReview().catch(() => null),
          portfolioPositions().catch(() => null),
          portfolioXray().catch(() => null),
        ]);
        if (cancelled) return;
        const items = reviewResp.status === "fulfilled" ? (reviewResp.value?.review?.attention_items || []) : [];
        const positions = posResp.status === "fulfilled" ? (posResp.value?.positions || []) : [];
        const xrayRaw: any = xrayResp.status === "fulfilled" ? (xrayResp.value?.xray || xrayResp.value || null) : null;
        const totalValue = positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0);
        const missingSectors: string[] = xrayRaw?.missing_sectors || [];
        setAnalysisData((prev) => ({
          positions: positions.length > 0 ? positions : prev.positions,
          totalValue: totalValue > 0 ? totalValue : prev.totalValue,
          attentionItems: items.length > 0 ? items : prev.attentionItems,
          missingSectors: missingSectors.length > 0 ? missingSectors : prev.missingSectors,
        }));
      } catch {
        // Non-critical — ActionsPanel will derive items client-side
      } finally {
        if (!cancelled) setActionsDataLoaded(true);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Sync hash → state on popstate (browser back/forward)
  useEffect(() => {
    const onHash = () => setScreen(screenFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const openResearch = useCallback((symbol: string) => {
    setSlideOver({ type: "research", symbol });
  }, []);

  const openHoldingDetail = useCallback((symbol: string, holdingData?: any) => {
    setSlideOver({ type: "holding_detail", symbol, holdingData });
  }, []);

  const navigate = useCallback((s: Screen) => {
    setScreen(s);
    setSlideOver(null);
    window.location.hash = s === "portfolio" ? "" : s;
  }, []);

  return (
    <div className="appLayout">
      <TopNav
        screen={screen}
        onNavigate={navigate}
        copilotOpen={copilotOpen}
        onToggleCopilot={() => setCopilotOpen((p) => !p)}
        onImportCsv={() => setShowCsvModal(true)}
        onConnectBroker={() => setSlideOver({ type: "broker_connect" })}
        onSetGoal={() => setSlideOver({ type: "goal_form" })}
      />

      <div className="appLayoutBody">
        {/* Ask Dawo Panel — LEFT side on all tabs */}
        {copilotOpen ? (
          <>
            <aside className="copilotZone" style={{ width: copilotWidth }}>
              <CopilotPanel
                screen={screen}
                onOpenResearch={openResearch}
                onNavigate={navigate}
                onClose={() => { setCopilotOpen(false); setShowAllConvos(false); }}
                initialShowSessions={showAllConvos}
              />
            </aside>
            <div className="resizeHandle" onMouseDown={handleResizeStart} />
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
        <main className="contentZone">
          {screen === "portfolio" && (
            <PortfolioScreen
              onOpenResearch={openResearch}
              onOpenHoldingDetail={openHoldingDetail}
              onUploadCSV={() => setSlideOver({ type: "broker_connect" })}
            />
          )}
          {screen === "strategy" && (
            <AnalysisTerminal
              onOpenResearch={openResearch}
              onDataReady={(data: any) => { setAnalysisData(data); setActionsDataLoaded(true); }}
            />
          )}
          {screen === "research" && (
            <ResearchScreen onOpenResearch={openResearch} />
          )}
        </main>

        {/* Actions Panel — RIGHT side, all tabs (collapsed by default) */}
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

      {/* Slide-over for Research / HoldingDetail / Broker */}
      {slideOver && (
        <SlideOver onClose={() => setSlideOver(null)}>
          {slideOver.type === "research" && (
            <StockResearchCard symbol={slideOver.symbol} />
          )}
          {slideOver.type === "holding_detail" && (
            <HoldingDetail
              symbol={slideOver.symbol}
              onOpenResearch={openResearch}
              holdingData={slideOver.holdingData}
            />
          )}
          {slideOver.type === "broker_connect" && <BrokerConnectCard />}
          {/* csv_import now uses top-level modal instead of SlideOver */}
          {slideOver.type === "goal_form" && (
            <GoalFormPanel onClose={() => { setSlideOver(null); slideOver.onSave?.(); }} />
          )}
        </SlideOver>
      )}

      {/* CSV Upload Modal — rendered at top level, not inside SlideOver */}
      {showCsvModal && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null) => {
            await portfolioImportCsv(file, accountId ?? undefined, mode);
            setShowCsvModal(false);
            window.location.reload();
          }}
          onClose={() => setShowCsvModal(false)}
          hasExistingData={analysisData.positions.length > 0}
        />
      )}

      {/* Mobile: Chat FAB */}
      <button
        className="mobileChatFab"
        onClick={toggleChatDrawer}
        aria-label="Ask Dawo"
      >
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      </button>

      {/* Mobile: Bottom Tab Bar */}
      <nav className="mobileBottomBar">
        {(["portfolio", "strategy", "research"] as Screen[]).map((s) => (
          <button
            key={s}
            className={`mobileTab ${screen === s ? "mobileTabActive" : ""}`}
            onClick={() => navigate(s)}
          >
            {s === "portfolio" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
            )}
            {s === "strategy" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>
            )}
            {s === "research" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
            )}
            <span>{s === "strategy" ? "Analysis" : s.charAt(0).toUpperCase() + s.slice(1)}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
