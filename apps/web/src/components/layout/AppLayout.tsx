"use client";

import { useState, useCallback, useEffect } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopNav } from "./TopNav";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
import { StrategyScreen } from "@/components/screens/StrategyScreen";
import { ResearchScreen } from "@/components/screens/ResearchScreen";
import { SlideOver } from "@/components/shared/SlideOver";
import { StockResearchCard } from "@/components/artifacts/StockResearchCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";
import { GoalFormPanel } from "@/components/strategy/GoalFormPanel";
import { HoldingDetail } from "@/components/portfolio/HoldingDetail";
import { CsvImportPanel } from "@/components/portfolio/CsvImportPanel";

export type Screen = "portfolio" | "strategy" | "research";
export type SlideOverContent =
  | { type: "research"; symbol: string }
  | { type: "holding_detail"; symbol: string }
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

  // Sync hash → state on popstate (browser back/forward)
  useEffect(() => {
    const onHash = () => setScreen(screenFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const openResearch = useCallback((symbol: string) => {
    setSlideOver({ type: "research", symbol });
  }, []);

  const openHoldingDetail = useCallback((symbol: string) => {
    setSlideOver({ type: "holding_detail", symbol });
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
        onImportCsv={() => setSlideOver({ type: "csv_import" })}
        onConnectBroker={() => setSlideOver({ type: "broker_connect" })}
      />

      <div className="appLayoutBody">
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
            <StrategyScreen
              onOpenResearch={openResearch}
              onOpenHoldingDetail={openHoldingDetail}
              onOpenGoalForm={(onSave) => setSlideOver({ type: "goal_form", onSave })}
            />
          )}
          {screen === "research" && (
            <ResearchScreen onOpenResearch={openResearch} />
          )}
        </main>

        {/* Ask Dawo Panel (toggleable) */}
        {copilotOpen && (
          <aside className="copilotZone">
            <CopilotPanel
              screen={screen}
              onOpenResearch={openResearch}
              onNavigate={navigate}
              onClose={() => setCopilotOpen(false)}
            />
          </aside>
        )}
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
            />
          )}
          {slideOver.type === "broker_connect" && <BrokerConnectCard />}
          {slideOver.type === "csv_import" && (
            <CsvImportPanel onDone={() => { setSlideOver(null); window.location.reload(); }} />
          )}
          {slideOver.type === "goal_form" && (
            <GoalFormPanel onClose={() => { setSlideOver(null); slideOver.onSave?.(); }} />
          )}
        </SlideOver>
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
            <span>{s.charAt(0).toUpperCase() + s.slice(1)}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
