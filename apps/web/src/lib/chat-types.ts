// apps/web/src/lib/chat-types.ts

export type ChatRole = "user" | "assistant";

export type ArtifactType = "stock_research" | "portfolio_summary" | "portfolio_review" | "contribution" | "daily_brief" | "broker_connect" | "goal" | "action_queue";

export type ChatArtifact = {
  type: ArtifactType;
  symbol?: string;
  data?: Record<string, unknown>;
  /** Monotonic key to force component remount on re-set */
  refreshKey?: number;
};

export type ChatMessage = {
  id: string;
  role: ChatRole;
  content: string;
  timestamp: number;
  artifact?: ChatArtifact | null;
  streaming?: boolean;
};

export type ChatSession = {
  id: string;
  title: string;
  lastMessage: string;
  updatedAt: number;
};
