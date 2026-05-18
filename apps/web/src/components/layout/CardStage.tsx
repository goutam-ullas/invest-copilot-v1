"use client";

import { useChat } from "@/providers/ChatProvider";
import { ArtifactPanel } from "@/components/chat/ArtifactPanel";
import type { ChatArtifact, ArtifactType } from "@/lib/chat-types";

// 2026-05-18 — Pulse tab removed from the permanent carousel; the canonical
// Updates surface is now the dedicated #updates screen reached via the
// top-nav tab and the mobile bottom bar. CardStage continues to handle the
// remaining artifact-style tabs (portfolio_summary, stock_research, etc.).
const PERMANENT_TABS: { type: ArtifactType; label: string }[] = [
  { type: "portfolio_summary", label: "Portfolio" },
];

function tabLabel(a: ChatArtifact): string {
  switch (a.type) {
    case "stock_research": return a.symbol || "Research";
    case "portfolio_summary": return "Portfolio";
    case "portfolio_review": return "Review";
    case "contribution": return "New Money";
    case "daily_brief": return "Pulse";
    case "broker_connect": return "Broker";
    case "goal": return "Goals";
    case "action_queue": return "Actions";
    case "tax_summary": return "Tax";
    default: return "Analysis";
  }
}

function tabKey(a: ChatArtifact): string {
  return a.type + (a.symbol || "");
}

export function CardStage() {
  const { artifact, recentArtifacts, setArtifact, removeArtifact } = useChat();
  const activeKey = artifact ? tabKey(artifact) : "";

  // Build tab list: permanent tabs + dynamic (non-permanent) recent artifacts
  const permanentKeys = new Set(PERMANENT_TABS.map((t) => t.type as string));
  const dynamicTabs = recentArtifacts.filter((a) => !permanentKeys.has(tabKey(a)));

  return (
    <div className="cardStage">
      <div className="cardTabBar">
        {PERMANENT_TABS.map((t) => (
          <button
            key={t.type}
            className={`cardTab ${activeKey === t.type ? "cardTabActive" : ""}`}
            onClick={() => setArtifact({ type: t.type })}
          >
            {t.label}
          </button>
        ))}
        {dynamicTabs.map((a) => (
          <button
            key={tabKey(a)}
            className={`cardTab ${activeKey === tabKey(a) ? "cardTabActive" : ""}`}
            onClick={() => setArtifact({ type: a.type, symbol: a.symbol })}
          >
            {tabLabel(a)}
            <span
              className="cardTabClose"
              onClick={(e) => { e.stopPropagation(); removeArtifact(tabKey(a)); }}
            >
              ×
            </span>
          </button>
        ))}
      </div>
      <div className="cardStageContent">
        <ArtifactPanel />
      </div>
    </div>
  );
}
