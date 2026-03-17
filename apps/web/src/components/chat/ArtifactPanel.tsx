"use client";

import { useChat } from "@/providers/ChatProvider";
import { StockResearchCard } from "@/components/artifacts/StockResearchCard";
import { PortfolioSummaryCard } from "@/components/artifacts/PortfolioSummaryCard";
import { DailyBriefCard } from "@/components/artifacts/DailyBriefCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";

function artifactTitle(type: string, symbol?: string): string {
  switch (type) {
    case "stock_research": return symbol ? `${symbol} Research` : "Stock Research";
    case "portfolio_summary": return "Portfolio Summary";
    case "daily_brief": return "Daily Brief";
    case "broker_connect": return "Connect Brokerage";
    default: return "Analysis";
  }
}

export function ArtifactPanel() {
  const { artifact, setArtifact } = useChat();

  if (!artifact) return null;

  return (
    <div className="artifactPanel">
      <div className="artifactHeader">
        <span style={{ fontWeight: 600, fontSize: "0.95rem", color: "var(--text)" }}>
          {artifactTitle(artifact.type, artifact.symbol)}
        </span>
        <button className="artifactCloseBtn" onClick={() => setArtifact(null)} aria-label="Close">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
      </div>
      {artifact.type === "stock_research" && artifact.symbol && (
        <StockResearchCard symbol={artifact.symbol} />
      )}
      {artifact.type === "portfolio_summary" && <PortfolioSummaryCard />}
      {artifact.type === "daily_brief" && <DailyBriefCard />}
      {artifact.type === "broker_connect" && <BrokerConnectCard />}
    </div>
  );
}
