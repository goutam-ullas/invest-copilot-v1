"use client";

import { useChat } from "@/providers/ChatProvider";
import { StockResearchCard } from "@/components/artifacts/StockResearchCard";
import { PortfolioSummaryCard } from "@/components/artifacts/PortfolioSummaryCard";
import { DailyBriefCard } from "@/components/artifacts/DailyBriefCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";
import PortfolioReviewCard from "@/components/artifacts/PortfolioReviewCard";
import ContributionCard from "@/components/artifacts/ContributionCard";
import GoalCard from "@/components/artifacts/GoalCard";
import ActionQueueCard from "@/components/artifacts/ActionQueueCard";

function artifactTitle(type: string, symbol?: string): string {
  switch (type) {
    case "stock_research": return symbol ? `${symbol} Research` : "Research";
    case "portfolio_summary": return "Portfolio Summary";
    case "portfolio_review": return "Portfolio Review";
    case "contribution": return "New Money Allocation";
    case "daily_brief": return "Daily Brief";
    case "broker_connect": return "Connect Brokerage";
    case "goal": return "Investment Goals";
    case "action_queue": return "Action Queue";
    default: return "Analysis";
  }
}

interface ArtifactPanelProps {
  onCollapse?: () => void;
}

export function ArtifactPanel({ onCollapse }: ArtifactPanelProps) {
  const { artifact, sendMessage } = useChat();

  if (!artifact) return null;

  return (
    <div className="artifactPanel">
      <div className="artifactHeader">
        <span style={{ fontWeight: 600, fontSize: "0.95rem", color: "var(--text)" }}>
          {artifactTitle(artifact.type, artifact.symbol)}
        </span>
        {onCollapse && (
          <button className="artifactCloseBtn" onClick={onCollapse} aria-label="Collapse panel">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
              <line x1="20" y1="6" x2="20" y2="18" />
            </svg>
          </button>
        )}
      </div>
      {artifact.type === "stock_research" && artifact.symbol && (
        <StockResearchCard key={artifact.refreshKey} symbol={artifact.symbol} />
      )}
      {artifact.type === "portfolio_summary" && <PortfolioSummaryCard key={artifact.refreshKey} />}
      {artifact.type === "portfolio_review" && (
        <PortfolioReviewCard
          key={artifact.refreshKey}
          onAskQuestion={(q) => sendMessage(q)}
        />
      )}
      {artifact.type === "contribution" && (
        <ContributionCard
          key={artifact.refreshKey}
          onAskQuestion={(q) => sendMessage(q)}
        />
      )}
      {artifact.type === "daily_brief" && <DailyBriefCard key={artifact.refreshKey} />}
      {artifact.type === "broker_connect" && <BrokerConnectCard key={artifact.refreshKey} />}
      {artifact.type === "goal" && <GoalCard key={artifact.refreshKey} />}
      {artifact.type === "action_queue" && <ActionQueueCard key={artifact.refreshKey} />}
    </div>
  );
}
