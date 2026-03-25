"use client";

import { useState, useCallback } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopNav } from "./TopNav";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { TodayScreen } from "@/components/screens/TodayScreen";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
import { SlideOver } from "@/components/shared/SlideOver";
import { StockResearchCard } from "@/components/artifacts/StockResearchCard";
import ContributionCard from "@/components/artifacts/ContributionCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";
import { HoldingDetail } from "@/components/portfolio/HoldingDetail";

export type Screen = "today" | "portfolio";
export type SlideOverContent =
  | { type: "research"; symbol: string }
  | { type: "holding_detail"; symbol: string }
  | { type: "contribution" }
  | { type: "broker_connect" }
  | null;

export function AppLayout() {
  const [screen, setScreen] = useState<Screen>("today");
  const [slideOver, setSlideOver] = useState<SlideOverContent>(null);
  const { chatDrawerOpen, toggleChatDrawer } = useChat();
  const [copilotOpen, setCopilotOpen] = useState(false);

  const openResearch = useCallback((symbol: string) => {
    setSlideOver({ type: "research", symbol });
  }, []);

  const openHoldingDetail = useCallback((symbol: string) => {
    setSlideOver({ type: "holding_detail", symbol });
  }, []);

  const openContribution = useCallback(() => {
    setSlideOver({ type: "contribution" });
  }, []);

  const navigate = useCallback((s: Screen) => {
    setScreen(s);
    setSlideOver(null);
  }, []);

  return (
    <div className="appLayout">
      <TopNav
        screen={screen}
        onNavigate={navigate}
        copilotOpen={copilotOpen}
        onToggleCopilot={() => setCopilotOpen((p) => !p)}
      />

      <div className="appLayoutBody">
        {/* Content Zone */}
        <main className="contentZone">
          {screen === "today" && (
            <TodayScreen
              onOpenResearch={openResearch}
              onNavigate={navigate}
              onOpenContribution={openContribution}
              onToggleCopilot={() => setCopilotOpen(true)}
            />
          )}
          {screen === "portfolio" && (
            <PortfolioScreen
              onOpenResearch={openResearch}
              onOpenHoldingDetail={openHoldingDetail}
              onOpenContribution={openContribution}
            />
          )}
        </main>

        {/* Copilot Panel (desktop) */}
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

      {/* Slide-over for Research / Contribution / Broker */}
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
          {slideOver.type === "contribution" && <ContributionCard />}
          {slideOver.type === "broker_connect" && <BrokerConnectCard />}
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
        {(["today", "portfolio"] as Screen[]).map((s) => (
          <button
            key={s}
            className={`mobileTab ${screen === s ? "mobileTabActive" : ""}`}
            onClick={() => navigate(s)}
          >
            {s === "today" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>
            )}
            {s === "portfolio" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
            )}
            <span>{s.charAt(0).toUpperCase() + s.slice(1)}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
