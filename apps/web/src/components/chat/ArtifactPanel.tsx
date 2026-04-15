"use client";

import { useChat } from "@/providers/ChatProvider";
import { StockResearchCardV2 } from "@/components/research/StockResearchCardV2";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";
import { PortfolioSummaryCard } from "@/components/artifacts/PortfolioSummaryCard";
import { DailyBriefCard } from "@/components/artifacts/DailyBriefCard";
import { BrokerConnectCard } from "@/components/artifacts/BrokerConnectCard";
import PortfolioReviewCard from "@/components/artifacts/PortfolioReviewCard";
import ContributionCard from "@/components/artifacts/ContributionCard";
import GoalCard from "@/components/artifacts/GoalCard";
import ActionQueueCard from "@/components/artifacts/ActionQueueCard";
import { TaxSummaryCard } from "@/components/artifacts/TaxSummaryCard";

export function ArtifactPanel() {
  const { artifact, sendMessage } = useChat();

  if (!artifact) return null;

  return (
    <div className="artifactPanel">
      {artifact.type === "stock_research" && artifact.symbol && (
        <ErrorBoundary key={artifact.refreshKey} label={`artifact-research-${artifact.symbol}`}>
          <StockResearchCardV2 symbol={artifact.symbol} onAskDawo={(q) => sendMessage(q)} />
        </ErrorBoundary>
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
      {artifact.type === "tax_summary" && <TaxSummaryCard key={artifact.refreshKey} />}
    </div>
  );
}
