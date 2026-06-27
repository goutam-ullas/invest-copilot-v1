// apps/web/src/lib/chat-types.ts

export type ArtifactType = "stock_research" | "portfolio_summary" | "portfolio_review" | "contribution" | "daily_brief" | "broker_connect" | "goal" | "action_queue" | "tax_summary";

export type ChatArtifact = {
  type: ArtifactType;
  symbol?: string;
  data?: Record<string, unknown>;
  refreshKey?: number;
};

// Per-answer evidence trail attached to an assistant message (the chat
// Sources panel). by_symbol values carry the reader-shaped evidence buckets.
export type ChatSources = {
  symbols: string[];
  by_symbol: Record<string, {
    evidence_buckets: any;
    independence_ratio: number | null;
    verdict_run_ts: string | null;
  }>;
  // P1.3 — count of $/% figures in the answer not grounded in Dawo's sources or
  // any tool result, so the panel can footnote them as general knowledge.
  ungrounded_figure_count?: number;
};

// A board-greeting suggestion chip, rendered as an icon + label + subtitle card
// (the same affordance the symbol EmptyState used). Clicking sends `message`.
export type GreetingChip = {
  /** Heroicon-style SVG path (single `d` attribute). */
  icon: string;
  /** Short chip label. */
  label: string;
  /** Muted one-line subtitle under the label. */
  subtitle: string;
  /** The chat message sent on click. */
  message: string;
};

// ── Unified message type — supports both simple chat and tool execution ──
export type UnifiedMessage =
  | { id: string; type: "user"; content: string; ts: number }
  | { id: string; type: "assistant"; content: string; streaming: boolean; ts: number; sources?: ChatSources | null }
  | { id: string; type: "tool_start"; tool: string; toolId: string; ts: number }
  | { id: string; type: "tool_complete"; tool: string; toolId: string; result: any; summary: string; ts: number }
  | { id: string; type: "tool_error"; tool: string; toolId: string; error: string; ts: number }
  | { id: string; type: "suggestions"; items: string[]; ts: number }
  // Board greeting — the analyst opener posted when a symbol board opens.
  // Rendered as a Today-style card (verdict dot + label + headline + deep-dive
  // chips) rather than a plain prose bubble, so it matches the Today surface.
  // The chips are the unified set (formerly split between this greeting and the
  // symbol EmptyState) rendered as icon+subtitle cards.
  | { id: string; type: "board_greeting"; headline: string; view?: string; conviction?: string | null; items: GreetingChip[]; ts: number }
  // Deploy intent — surfaced when a deterministic detector spots "I have $X to
  // deploy…" in an OUTGOING user message. Rendered as a non-intrusive, rd-gated
  // affordance ("Open the deploy planner with $X →") that routes into the Deploy
  // surface pre-filled with `amount`. An OFFER, never an auto-navigate.
  | { id: string; type: "deploy_intent"; amount: number; ts: number }
  | { id: string; type: "system"; content: string; ts: number };

// Legacy compat — CopilotPanel still references ChatMessage in some places
export type ChatRole = "user" | "assistant";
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

// ── Investigation workspace types ──────────────────────────────────────────

export type InvestigationStatus = "open" | "in_progress" | "concluded" | "archived";
export type FindingSeverity = "critical" | "warning" | "info" | "positive";

export type Investigation = {
  investigation_id: string;
  title: string;
  question: string | null;
  status: InvestigationStatus;
  investigation_type: string;
  priority: string;
  source: string;
  created_at: string;
  updated_at: string;
  concluded_at: string | null;
  conclusion: string | null;
};

export type Finding = {
  finding_id: string;
  investigation_id: string | null;
  finding_type: string;
  severity: FindingSeverity;
  title: string;
  description: string | null;
  symbols: string | null;
  drivers_json: any[] | null;
  next_investigations_json: any[] | null;
  status: string;
  created_at: string;
};

export type SuggestedInvestigation = {
  title: string;
  question: string;
  investigation_type: string;
  priority: string;
  reason: string;
};
