"use client";

import { useState, useCallback } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopNav } from "./TopNav";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { TodayFeed } from "@/components/screens/TodayFeed";
import { StrategyView } from "@/components/screens/StrategyView";
import { HoldingsView } from "@/components/screens/HoldingsView";
import { SlideOver } from "@/components/shared/SlideOver";
import { StockResearchCard } from "@/components/artifacts/StockResearchCard";
import ContributionCard from "@/components/artifacts/ContributionCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";

export type Screen = "today" | "strategy" | "holdings";
export type SlideOverContent =
  | { type: "research"; symbol: string }
  | { type: "contribution" }
  | { type: "broker_connect" }
  | null;

export function AppLayout() {
  const [screen, setScreen] = useState<Screen>("today");
  const [slideOver, setSlideOver] = useState<SlideOverContent>(null);
  const { chatDrawerOpen, toggleChatDrawer } = useChat();
  const [copilotOpen, setCopilotOpen] = useState(true);

  const openResearch = useCallback((symbol: string) => {
    setSlideOver({ type: "research", symbol });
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
            <TodayFeed
              onOpenResearch={openResearch}
              onNavigate={navigate}
            />
          )}
          {screen === "strategy" && (
            <StrategyView
              onOpenResearch={openResearch}
            />
          )}
          {screen === "holdings" && (
            <HoldingsView
              onOpenResearch={openResearch}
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
          {slideOver.type === "contribution" && <ContributionCard />}
          {slideOver.type === "broker_connect" && <BrokerConnectCard />}
        </SlideOver>
      )}

      {/* Mobile: Chat FAB */}
      <button
        className="mobileChatFab"
        onClick={toggleChatDrawer}
        aria-label="Chat with Dawo"
      >
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      </button>

      {/* Mobile: Bottom Tab Bar */}
      <nav className="mobileBottomBar">
        {(["today", "strategy", "holdings"] as Screen[]).map((s) => (
          <button
            key={s}
            className={`mobileTab ${screen === s ? "mobileTabActive" : ""}`}
            onClick={() => navigate(s)}
          >
            {s === "today" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>
            )}
            {s === "strategy" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
            )}
            {s === "holdings" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 7V5a4 4 0 0 0-8 0v2"/></svg>
            )}
            <span>{s.charAt(0).toUpperCase() + s.slice(1)}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
