"use client";

import React, { useRef, useEffect, useState, useCallback, useMemo } from "react";
import { useChat } from "@/providers/ChatProvider";
import { portfolioImportCsv, portfolioExtractScreenshot, clearApiCache, importDocumentContext, type DocImportResult } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import type { UnifiedMessage } from "@/lib/chat-types";
import type { Screen } from "@/components/layout/AppLayout";
import { ScreenerResultsTable } from "./ScreenerResultsTable";
import { RiskToolResultCard, hasRichRenderer } from "./RiskToolResultCard";
import { CompareResultCard } from "./CompareResultCard";
import { GenericToolResult } from "./GenericToolResult";
import { VerificationCard } from "./VerificationCard";
import { WhatIfResultCard } from "./WhatIfResultCard";
import { ModelDiffCard } from "./ModelDiffCard";
import { ResearchPlanCard } from "./ResearchPlanCard";
import { ChatSourcesPanel } from "./ChatSourcesPanel";
import { SensitivityCard, ReverseDcfCard, BatchWhatIfCard, SweepCard } from "./AnalysisResultCards";
import { PlanCard } from "./PlanCard";
import { SynthesisCard } from "./SynthesisCard";
import { AskUserCard } from "./AskUserCard";
import { ReviewActionCard } from "./ReviewActionCard";
import { NextActionsBar } from "./NextActionsBar";
import { contextualSuggestions } from "./contextualSuggestions";
import { EmptyState, type TodayInsight } from "./EmptyState";
import { CommandPalette, COMMANDS, type CommandAction } from "./CommandPalette";
import { WorkflowIndicator } from "./WorkflowIndicator";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { useIsMobile } from "@/lib/useIsMobile";
import { formatDeployAmount } from "@/lib/deployIntent";
import type { PlanAssistantContext } from "@/components/plan/assistantContext";
import {
  decisionContextAppliesToSymbol,
  decisionContextSummary,
  normalizeDecisionAssistantContext,
} from "@/lib/advisorContext";
import {
  reviewContextSummary,
  type ReviewAssistantContext,
} from "@/lib/reviewAssistantContext";

// Phase 8.1 — names of the agentic structural tools. These don't render
// as generic "Running ... ✓" rows; they render as dedicated cards or
// invisible side-effect updates to PlanContext.
const STRUCTURAL_TOOLS = new Set<string>([
  "propose_plan",
  "update_plan_step",
  "finalize_analysis",
  "ask_user",
  "propose_review_action",
]);
// Subset that produces NO visible chat row at all — pure side-effect.
const INVISIBLE_STRUCTURAL_TOOLS = new Set<string>(["update_plan_step"]);

const CSV_TEMPLATE = "symbol,qty,avg_cost\nAAPL,10,180.50\nMSFT,5,340.00\nNVDA,8,780.25\n";

function downloadTemplate() {
  const blob = new Blob([CSV_TEMPLATE], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = "dawo_portfolio_template.csv"; a.click();
  URL.revokeObjectURL(url);
}

import type { ViewId } from "@/components/views/ViewSelector";

type Props = {
  screen: Screen;
  activeSymbol?: string | null;
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
  onClose: () => void;
  initialShowSessions?: boolean;
  // Controlled session-list visibility (the New-chat / History triggers live in
  // the left rail now). Falls back to internal state when not provided.
  showSessions?: boolean;
  onSetShowSessions?: (v: boolean) => void;
  // Always-on portfolio metrics, rendered at the panel top.
  metrics?: { totalValue: number; dayChange: number; dayChangePct: number; wtdChange?: number | null; wtdChangePct?: number | null; marketContext?: { is_market_open?: boolean; period_type?: string; period_label?: string } | null; positionCount: number } | null;
  expanded?: boolean;
  onToggleExpand?: () => void;
  onSetGoal?: () => void;
  onImportCsv?: () => void;
  // View chips
  rightView?: ViewId;
  onChangeView?: (v: ViewId) => void;
  boardSymbol?: string | null;
  onCloseBoard?: () => void;
  // The standalone mobile chat tab has no "current page" to adapt to, so its
  // empty state is pinned to one screen (Today) instead of the open view.
  emptyScreenOverride?: Screen;
  planAssistantContext?: PlanAssistantContext | null;
  reviewAssistantContext?: ReviewAssistantContext | null;
};

// Concise single-line prompts — the previous dual-example strings
// ("'X?' or 'Y?'") wrapped to two lines and clipped in the 1-row mobile
// input (min-height 38px). Short, concrete examples read fine on desktop too.
const PLACEHOLDERS: Record<Screen, string> = {
  strategy: "\u201cMore gold, less US\u201d \u2014 or ask why the window is short",
  updates: "What changed today?",
  portfolio: "Is my portfolio too risky?",
  analysis: "What should I prioritize?",
  research: "Is AAPL expensive?",
  opportunities: "Research a holding or ticker",
  deploy: "Place cash inside the plan",
};

function planPlaceholder(context?: PlanAssistantContext | null): string {
  const symbol = context?.symbol ? ` ${context.symbol}` : "";
  if (context?.stage === "target") return `What changes at this${symbol} target?`;
  if (context?.stage === "path") return `Which${symbol} route costs least after tax?`;
  if (context?.stage === "tracking") return `What should reopen this${symbol} decision?`;
  if (context?.focusTaxCostMap) return "What would trimming this cost?";
  return "Set a rule, price the move";
}

function reviewPlaceholder(context: ReviewAssistantContext): string {
  if (context.mode === "followup") return "Ask about an open follow-up";
  if (context.proposals.some((proposal) => proposal.verificationStatus !== "verified" || proposal.unresolved)) {
    return "Ask what still needs verifying";
  }
  if (context.summary.openQuestions > 0) return "Ask about your review questions";
  return "Ask about this wealth review";
}

// 2026-05-15 (Phase 8.1 Day 4) — QUICK_ACTIONS + DEMO_QUICK_ACTIONS
// const maps removed. Suggestion chips are now computed at render time
// from `contextualSuggestions({ screen, isDemoSession, holdings,
// currentSymbol })` so chip prompts interpolate REAL entities (biggest
// sector, top holdings, currently-viewed symbol) instead of static text.
// See `./contextualSuggestions.ts` for the helper.
type QuickAction = {
  label: string;
  message?: string;
  action?: "upload";
};

const TOOL_LABELS: Record<string, string> = {
  // Portfolio tools
  portfolio_summary: "Analyzing your portfolio",
  concentration_analysis: "Checking diversification",
  factor_attribution: "Understanding what drives returns",
  stress_test: "Crash-testing your portfolio",
  monte_carlo_simulation: "Modeling possible outcomes",
  historical_scenario_replay: "Replaying past crises",
  portfolio_what_if: "Modeling your change",
  position_sizing: "Calculating the right amount",
  // Research tools
  get_la_verdict: "Dawo Research",
  refresh_la_verdict: "Refreshing analysis",
  valuation_deep_dive: "Figuring out fair value",
  quick_dcf: "Running valuation model",
  forensic_check: "Checking the books",
  filing_evidence: "Reading SEC filings",
  peer_comparison: "Comparing to similar stocks",
  compare_symbols: "Comparing stocks side by side",
  compare_my_assumptions: "Comparing your model to ours",
  run_research_plan: "Building your research plan",
  sensitivity_analysis: "Testing the assumptions",
  reverse_dcf: "Reading what the price implies",
  whatif_valuation: "Running your what-if",
  assumption_sweep: "Sweeping the assumptions",
  // XE UX Phase B — Expectations-Engine interrogation.
  explain_priced_in: "Reading what's priced in",
  explain_fair_value_distribution: "Reading the fair-value range",
  explain_driver_posterior: "Reading the driver estimate",
  explain_return_decomposition: "Breaking down the return",
  explain_scenario_drivers: "Reading the scenarios",
  estimate_momentum: "Checking earnings expectations",
  earnings_prediction: "Predicting earnings surprise",
  options_deep_dive: "Reading options market",
  // Discovery tools
  natural_language_screen: "Checking the research universe",
  get_opportunities: "Reading research candidates",
  rank_symbols: "Comparing symbols",
  etf_analysis: "Analyzing ETF",
  sector_lens: "Analyzing the sector",
  market_pulse: "Reading the market",
  // Supplementary signals
  symbol_intel: "Gathering signals",
  recall_prior_work: "Checking prior analysis",
  // Agent tools
  create_finding: "Creating finding",
  propose_change: "Proposing change",
  propose_review_action: "Preparing a review update",
  conclude_investigation: "Wrapping up",
};
function toolLabel(raw: string): string {
  return TOOL_LABELS[raw] || raw.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
}

// Backends sometimes send a raw "{tool} complete" as the summary (e.g.
// "get_la_verdict complete"), which leaks internal jargon. Replace those with
// a plain-English line — for the analyst verdict, derive it from the result.
function cleanToolSummary(toolName: string, summary: string | undefined, result: any): string {
  const raw = (summary || "").trim();
  const internal =
    !raw ||
    raw.toLowerCase() === `${toolName} complete`.toLowerCase() ||
    raw.toLowerCase().includes(toolName.toLowerCase());
  if (!internal) return raw;
  if ((toolName === "get_la_verdict" || toolName === "refresh_la_verdict") && result && typeof result === "object") {
    const parts: string[] = [];
    if (result.view) parts.push(String(result.view));
    const c = result.conviction_score ?? result.conviction;
    if (c != null && Number.isFinite(Number(c))) parts.push(`${Math.round(Number(c))}% conviction`);
    const t = result.target_base;
    if (t != null && Number.isFinite(Number(t))) parts.push(`target $${Math.round(Number(t)).toLocaleString()}`);
    if (parts.length) return parts.join(" · ");
  }
  return "Done";
}

// Tools whose results are visual/interactive enough to be worth the working
// surface (right panel). On desktop these auto-promote to the panel and show
// a compact chip in chat instead of a full inline card (no double-render).
// Compact tools stay inline. Each listed tool has a real renderer in
// CanvasPanel's PanelBody.
// A2 — mid-stream steering UX. Default off; when on, the composer stays usable
// during a stream and Enter sends a redirect into the running analysis. Matches
// the backend CHAT_STEERING_ENABLED gate.
const STEERING_ON = process.env.NEXT_PUBLIC_CHAT_STEERING_ENABLED === "1";

const PROMOTE_WHITELIST = new Set<string>([
  "stress_test",
  "monte_carlo_simulation",
  "historical_scenario_replay",
  "compare_symbols",
  "portfolio_summary",
  "portfolio_what_if",
  "valuation_deep_dive",
  "quick_dcf",
  "get_la_verdict",
  // 2026-06-30 — portfolio-analytics cards (were chip-only → raw JSON).
  "factor_attribution",
  "concentration_analysis",
  "diagnose_portfolio",
  // 2026-06-30 Phase 1.5/2 — newly given rich renderers.
  "peer_comparison",
  "estimate_momentum",
  "advanced_technicals",
  "options_deep_dive",
  // 2026-06-30 batch 2 — deep/wide cards worth the working surface. Scannable
  // lists (get_opportunities, sector_lens, superinvestor_holdings) stay inline.
  "symbol_intel",
  "etf_analysis",
  "supply_chain_map",
  "ipo_verdict",
  "portfolio_stress_ranking",
  "market_pulse",
]);

// Redesign-only ("Editorial Terminal", [data-rd="1"]) promotions. These tools
// already have rich CanvasPanel stage renderers (ScreenerResultsTable /
// ForensicResultCard) and flow through the GENERIC chat-render path — so
// promoting them yields a chip-in-chat + a full render on the stage (the
// no-duplication contract), with zero raw-JSON risk. Gated behind the flag so
// non-redesign users keep today's inline behavior (additive + reversible).
// Tools converted to stage-promotion (chip-in-chat + ONE stage render). Each
// must have a CanvasPanel renderer + a promote-path early-return in its bespoke
// block below (else it would double-render: inline card + auto-promoted panel).
const PROMOTE_WHITELIST_RD = new Set<string>([
  "natural_language_screen",
  "forensic_check",
  "run_research_plan",
  "sensitivity_analysis",
  "reverse_dcf",
  "whatif_valuation",
  "assumption_sweep",
  "compare_my_assumptions",
  "batch_whatif",
  "sector_whatif",
  // XE UX Phase B — Expectations-Engine interrogation cards (ship-dark; the
  // tools only fire when the engine is on). Rich renderers in RiskToolResultCard.
  "explain_priced_in",
  "explain_fair_value_distribution",
  "explain_driver_posterior",
  "explain_return_decomposition",
  "explain_scenario_drivers",
]);

function isRedesignOn(): boolean {
  return typeof document !== "undefined" && document.documentElement.dataset.rd === "1";
}

function isPromotableTool(tool: string): boolean {
  return PROMOTE_WHITELIST.has(tool) || (isRedesignOn() && PROMOTE_WHITELIST_RD.has(tool));
}

// Shared high-water mark across BOTH CopilotPanel mounts (desktop + mobile are
// both in the tree, one hidden via CSS). A narrate_change is dispatched once,
// but each mounted consumer's effect fires before the other's consumeNarration()
// null-update lands — a per-instance ref can't see the sibling's consume, so the
// line appends twice. This module-level guard is shared by every instance, so a
// gesture narrates exactly once. (Exposed prominently by the Idea Studio, which
// fires frequent narrations; the symbol-brief editors double the same way.)
let _lastConsumedNarrationTs = 0;

// A promotable tool still stays inline when its result is an error / gated /
// empty shell — those aren't worth the stage. The auto-promote effect and each
// converted bespoke block consult this so we never push a non-card to the
// working surface (a gated research plan, an errored sweep, etc.).
function isStageWorthy(result: any): boolean {
  if (!result || typeof result !== "object") return false;
  if (result.ok === false || result.error || result.gated) return false;
  // compare_my_assumptions "your model matches Dawo's" — a trivial no-diff
  // result; keep it inline rather than promoting an empty diff to the stage.
  // (Keeps the auto-promote effect + the bespoke early-return in lockstep so a
  // matches result never double-renders.)
  if (result.matches === true) return false;
  return true;
}

// Redesign ([data-rd="1"]) — a promoted tool's chat row becomes a compact chip;
// the full card lives ONCE on the stage (the no-duplication contract). Mirrors
// the generic promotable chip header (✓ + label + summary + "↗ panel"). The
// caller wraps this in a `chatToolEvent chatToolDone` div so it can append a
// NextActionsBar exactly like the generic render path.
function PromotedToolChipHeader({
  toolName,
  summary,
  result,
  onOpen,
  chipLabel = "↗ panel",
}: {
  toolName: string;
  summary?: string;
  result?: any;
  onOpen: () => void;
  chipLabel?: string;
}) {
  return (
    <div
      className="chatToolHeader"
      role="button"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(); }
      }}
    >
      <span className="chatToolIcon">✓</span>
      <span><strong>{toolLabel(toolName)}</strong> — {cleanToolSummary(toolName, summary, result)}</span>
      <span className="chatToolViewBtn" aria-hidden="true" style={{ fontSize: "0.66rem", color: "var(--muted)" }}>
        {chipLabel}
      </span>
    </div>
  );
}

import { parseMessageContent } from "@/lib/chatParser";
import { useAuth } from "@/providers/AuthProvider";
import { getAdvisorUsage, portfolioEnrichedHoldings, fetchMorningBrief } from "@/lib/client";
import { ActionPanel } from "./ActionPanel";
import type { ActionType } from "./actions/types";
import { Icon, type IconName } from "@/components/ui/Icon";

type DepthMode = "quick" | "auto" | "deep";

// 2026-05-15 — each tool shortcut now opens an inline `ActionPanel`
// picker that gathers parameters and assembles a well-formed prompt,
// rather than just prefilling chat text. `actionType` keys map to the
// ActionPanel's dispatch.
const TOOL_SHORTCUTS: {
  icon: IconName;
  label: string;
  actionType: ActionType;
  tip: string;
}[] = [
  { icon: "actions", label: "Crash test", actionType: "stress_test",
    tip: "What would happen to my portfolio in a downturn?" },
  { icon: "whatif", label: "What if...", actionType: "what_if",
    tip: "See what happens if I buy, sell, or change a position" },
  { icon: "document", label: "Check the books", actionType: "forensics",
    tip: "Look for red flags in a company's financials" },
];

// Today tab: a short SUBJECTIVE read of the user's day for the chat empty-state
// heading — Dawo's take on YOUR book (which thesis to revisit / what's carrying
// vs dragging you). Deliberately NOT the market-news headline the Today hero
// already shows (different facet → complements, doesn't duplicate). Returns null
// when there's nothing notable (the empty-state then shows an inviting fallback).
type _BriefLite = {
  ok?: boolean; empty?: boolean; skipped?: boolean;
  pulse?: string;
  narrative?: { headline?: string } | null;
  portfolio_recap?: { top_movers?: { symbol?: string; change_pct?: number }[] };
  thesis_dashboard?: { symbol?: string; status?: string; reason?: string }[] | { gated?: boolean; count?: number };
};
type _TodaySnapshot = { pulse?: string; headline?: string; mover?: { symbol?: string; change_pct?: number } | null; atRisk: number };

// A short reason fragment for a thesis row, falling back gracefully.
function _thesisReason(t: { reason?: string; status?: string }): string {
  const r = (t.reason || "").trim();
  if (r && r.toLowerCase() !== "mixed signals" && r.toLowerCase() !== "no recent signals") return r;
  return t.status === "threatened" ? "Thesis under pressure" : "Worth watching";
}

function _pctLabel(n: number): string {
  return `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
}

function deriveTodayInsight(b: _BriefLite | null | undefined): TodayInsight | null {
  if (!b || !b.ok || b.empty || b.skipped) return null;
  const td = Array.isArray(b.thesis_dashboard) ? b.thesis_dashboard : [];
  const atRisk = td.filter(
    (t): t is { symbol: string; status?: string; reason?: string } =>
      !!(t && (t.status === "threatened" || t.status === "watch") && t.symbol),
  );
  if (atRisk.length === 1) {
    return {
      text: `${atRisk[0].symbol}'s thesis is the one to revisit today.`,
      items: [{ symbol: atRisk[0].symbol, reason: _thesisReason(atRisk[0]) }],
      kind: "thesis",
    };
  }
  if (atRisk.length > 1) {
    return {
      text: `${atRisk.length} of your theses are worth a second look today.`,
      items: atRisk.slice(0, 6).map((t) => ({ symbol: t.symbol, reason: _thesisReason(t) })),
      kind: "thesis",
    };
  }
  const movers = (b.portfolio_recap?.top_movers || []).filter(
    (m): m is { symbol: string; change_pct: number } =>
      !!(m && m.symbol && typeof m.change_pct === "number" && Number.isFinite(m.change_pct)),
  );
  const up = movers.find((m) => m.change_pct > 0);
  const down = movers.find((m) => m.change_pct < 0);
  if (up && down) return { text: `${up.symbol} is carrying you today; ${down.symbol} is the drag.`, items: [{ symbol: up.symbol, reason: _pctLabel(up.change_pct) }, { symbol: down.symbol, reason: _pctLabel(down.change_pct) }], kind: "mover" };
  if (up) return { text: `${up.symbol} is leading your book today.`, items: [{ symbol: up.symbol, reason: _pctLabel(up.change_pct) }], kind: "mover" };
  if (down) return { text: `${down.symbol} is weighing on you today.`, items: [{ symbol: down.symbol, reason: _pctLabel(down.change_pct) }], kind: "mover" };
  return { text: "Quiet on your holdings — a good day to look at what you're missing.", items: [], kind: "quiet" };
}

export function CopilotPanel({ screen, activeSymbol, onOpenResearch, onNavigate, onClose, initialShowSessions, showSessions: showSessionsControlled, onSetShowSessions, metrics, expanded, onToggleExpand, onSetGoal, onImportCsv, rightView, onChangeView, boardSymbol, emptyScreenOverride, planAssistantContext, reviewAssistantContext }: Props) {
  const {
    messages, streaming, thinking, thinkingSlow, thinkingText, streamError,
    sendMessage, steerMessage, addLocalMessage, stopStreaming, retryLastMessage, setArtifact,
    artifact,
    sessions, currentSessionId, sessionLoading, newSession, switchSession, deleteSession,
  } = useChat();
  // Expose messages for Cmd+S save handler in AppLayout
  useEffect(() => { (window as any).__dawoChatMessages = messages; }, [messages]);
  const { dispatch: panelDispatch, canvasPanels, lastNarration, consumeNarration } = usePanelCommand();
  // Redesign — editor→chat echo: when the user steers a visual control, the
  // editor dispatches narrate_change; append it as a one-line Dawo narration so
  // the conversation log faithfully records the gesture (the round-trip's
  // reverse direction). Deduped by ts; no-op until an editor dispatches.
  useEffect(() => {
    if (lastNarration && lastNarration.ts !== _lastConsumedNarrationTs) {
      _lastConsumedNarrationTs = lastNarration.ts;
      addLocalMessage("assistant", lastNarration.text);
      consumeNarration();
    }
  }, [lastNarration, addLocalMessage, consumeNarration]);
  const isMobile = useIsMobile();
  const { planTier, isDemoSession } = useAuth();
  const isStarter = !planTier || planTier === "starter";
  const [thinkingCollapsed, setThinkingCollapsed] = useState(true);
  const [expandedTools, setExpandedTools] = useState<Set<string>>(new Set());
  const [showSessionsLocal, setShowSessionsLocal] = useState(!!initialShowSessions);
  const showSessions = showSessionsControlled ?? showSessionsLocal;
  const setShowSessions = (v: boolean) => { onSetShowSessions ? onSetShowSessions(v) : setShowSessionsLocal(v); };
  useEffect(() => { if (initialShowSessions && !onSetShowSessions) setShowSessionsLocal(true); }, [initialShowSessions, onSetShowSessions]);
  const [input, setInput] = useState("");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteIndex, setPaletteIndex] = useState(0);

  // Open palette when input starts with /
  useEffect(() => {
    if (input.startsWith("/") && input.length >= 1) {
      setPaletteOpen(true);
      setPaletteIndex(0);
    } else {
      setPaletteOpen(false);
    }
  }, [input]);

  // handlePaletteSelect defined after sendWithContext — use ref bridge
  const paletteSelectRef = useRef<(action: CommandAction, cmd: string) => void>(() => {});
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  // M2.1 — a parsed file the user attached as context for their next message.
  const [attachedDoc, setAttachedDoc] = useState<(DocImportResult & { name: string; size: number }) | null>(null);
  // 2026-06-26 — the Quick/Auto/Deep depth toggle was removed from the composer.
  // Depth stays pinned to "auto" so the send path behaves exactly like the old
  // Auto mode (see handleSend: `depth !== "auto"` is now always false → undefined).
  const [depth] = useState<DepthMode>("auto");
  // 2026-06-26 — the "+" composer menu (attach a file / tool shortcuts / "/" hint).
  const [composerMenuOpen, setComposerMenuOpen] = useState(false);
  const composerMenuRef = useRef<HTMLDivElement>(null);
  const [chatUsage, setChatUsage] = useState<{ used: number; limit: number; remaining: number } | null>(null);
  const [portfolioSymbols, setPortfolioSymbols] = useState<{ symbol: string; sector?: string; weight?: number | null }[]>([]);
  // Today tab: a subjective read of the day for the chat empty-state heading.
  // Fetches the (server-cached) morning brief only while on Today; the
  // empty-state shows an inviting fallback until it resolves.
  const [todayInsight, setTodayInsight] = useState<TodayInsight | null>(null);
  const [todaySnapshot, setTodaySnapshot] = useState<_TodaySnapshot | null>(null);
  useEffect(() => {
    if (screen !== "updates") { setTodayInsight(null); setTodaySnapshot(null); return; }
    let cancelled = false;
    fetchMorningBrief()
      .then((b) => {
        if (cancelled) return;
        const lite = b as _BriefLite;
        setTodayInsight(deriveTodayInsight(lite));
        if (lite && lite.ok && !lite.empty && !lite.skipped) {
          const td = Array.isArray(lite.thesis_dashboard) ? lite.thesis_dashboard : [];
          setTodaySnapshot({
            pulse: lite.pulse,
            headline: lite.narrative?.headline,
            mover: lite.portfolio_recap?.top_movers?.[0] ?? null,
            atRisk: td.filter((t) => t.status === "threatened" || t.status === "watch").length,
          });
        } else {
          setTodaySnapshot(null);
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [screen]);
  // 2026-05-15 — which inline action picker is currently open (null = none).
  // Clicking a tool-shortcut chip toggles the matching picker; submitting
  // or clicking ✕ closes it.
  const [openAction, setOpenAction] = useState<ActionType | null>(null);
  const [mentionOpen, setMentionOpen] = useState(false);
  const [mentionQuery, setMentionQuery] = useState("");
  const [mentionIndex, setMentionIndex] = useState(0);
  const bottomRef = useRef<HTMLDivElement>(null);
  const messageListRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const toolTimesRef = useRef<Map<string, number>>(new Map());

  // Mobile "Ask Dawo" dock → focus the composer when the chat is opened from a
  // content screen (the dock dispatches this after toggling the chat open).
  useEffect(() => {
    const onAsk = () => { try { inputRef.current?.focus(); } catch {} };
    window.addEventListener("dawo-focus-composer", onAsk);
    return () => window.removeEventListener("dawo-focus-composer", onAsk);
  }, []);
  // Tools the user has manually toggled (either direction) — once a
  // user opens or closes a tool card, we respect their choice and
  // never auto-collapse it later. Tools NOT in this set are still
  // under "auto-collapse on stream end" management.
  const userToggledToolsRef = useRef<Set<string>>(new Set());
  const [unreadBelow, setUnreadBelow] = useState(false);
  const userScrolledUpRef = useRef(false);
  // Delay the "Loading conversation…" spinner so warm-cache session
  // switches don't flash a spinner for ~150-200ms. Only show after
  // 1.5s of actually waiting for the backend.
  const [sessionLoadingDelayed, setSessionLoadingDelayed] = useState(false);
  // 2026-05-16 — tracks which tool result cards have been auto-expanded
  // already. Without this, every re-render re-auto-expanded rich tool
  // results, defeating the user's Hide toggle.
  const autoExpandedRef = useRef<Set<string>>(new Set());
  // Tracks which tool results have already been auto-promoted to the working
  // surface, so we propose focus exactly once per result (not every render).
  const autoPromotedRef = useRef<Set<string>>(new Set());
  const [chatSendCount, setChatSendCount] = useState(0);

  // Derive current symbol — activeSymbol (from AppLayout's selectedSymbol)
  // takes priority over the artifact, since it reflects what's actually
  // visible in the center panel.
  const artifactCanLead = !reviewAssistantContext && (
    rightView === "board" || screen === "research" || emptyScreenOverride === "research"
  );
  const currentSymbolForChat =
    reviewAssistantContext
      ? null
      : activeSymbol
      ? activeSymbol.toUpperCase()
      : artifactCanLead && artifact && artifact.type === "stock_research" && (artifact as any).symbol
        ? String((artifact as any).symbol).toUpperCase()
        : null;
  const activeDecisionContext = useMemo(
    () => normalizeDecisionAssistantContext(planAssistantContext),
    [planAssistantContext],
  );
  const relevantDecisionContext = decisionContextAppliesToSymbol(activeDecisionContext, currentSymbolForChat)
    ? activeDecisionContext
    : null;
  const decisionAnchor = decisionContextSummary(relevantDecisionContext);
  const reviewAnchor = reviewContextSummary(reviewAssistantContext);

  // Auto-promote whitelisted tool results to the working surface (right panel),
  // once each. Desktop only — mobile has no side panel, results stay inline.
  // Uses propose_focus so AppLayout can decline if the user is on a board.
  useEffect(() => {
    if (isMobile) return;
    for (const m of messages) {
      if (m.type !== "tool_complete") continue;
      const tn = (m as any).tool;
      const tr = (m as any).result;
      const id = (m as any).toolId || m.id;
      if (!tr || !isPromotableTool(tn) || autoPromotedRef.current.has(id)) continue;
      // Error / gated / empty results stay inline — never steal the stage for a
      // non-card (e.g. a Pro-gated research plan or an errored what-if).
      if (!isStageWorthy(tr)) continue;
      autoPromotedRef.current.add(id);
      panelDispatch({
        action: "propose_focus",
        panel: {
          id,
          type: tn,
          tool: tn,
          data: tr,
          symbol: (tr as any)?.symbol ? String((tr as any).symbol).toUpperCase() : undefined,
          title: toolLabel(tn),
        },
      });
    }
  }, [messages, isMobile, panelDispatch]);

  // Track which tools have been run this session for progressive chips
  const completedToolsSet = useMemo(() => {
    const set = new Set<string>();
    for (const m of messages) {
      if (m.type === "tool_complete") set.add((m as any).tool);
    }
    return set;
  }, [messages]);

  // Track latest tool results for stage-aware suggestions
  const lastToolResultsMap = useMemo(() => {
    const map = new Map<string, Record<string, unknown>>();
    for (const m of messages) {
      if (m.type === "tool_complete" && (m as any).result) {
        const r = (m as any).result as Record<string, unknown>;
        map.set((m as any).tool, {
          workflow_stage: r.workflow_stage,
          concentration: r.concentration,
          position_impacts: Array.isArray(r.position_impacts)
            ? (r.position_impacts as unknown[]).slice(0, 3)
            : undefined,
          max_drawdown_pct: r.max_drawdown_pct,
          matches: Array.isArray(r.matches)
            ? (r.matches as unknown[]).slice(0, 3)
            : undefined,
          results: Array.isArray(r.results)
            ? (r.results as unknown[]).slice(0, 3)
            : undefined,
          ideas: Array.isArray(r.ideas)
            ? (r.ideas as unknown[]).slice(0, 3)
            : undefined,
          red_flags: r.red_flags,
          symbol: r.symbol,
        });
      }
    }
    return map;
  }, [messages]);

  // Carry the active view and decision data into each message automatically.
  const sendWithContext = useCallback(
    (text: string, extra?: { hidden?: boolean; depth?: string; greeting?: boolean }) => {
      sendMessage(text, {
        ...extra,
        screen,
        currentSymbol: reviewAssistantContext ? undefined : currentSymbolForChat ?? relevantDecisionContext?.symbol ?? undefined,
        decisionContext: reviewAssistantContext ? undefined : relevantDecisionContext ?? undefined,
        reviewContext: reviewAssistantContext ?? undefined,
        // M2.1 — attach the parsed file (if any) as context for this message.
        documentContext: attachedDoc?.text,
      });
      if (attachedDoc) setAttachedDoc(null);
    },
    [sendMessage, screen, currentSymbolForChat, relevantDecisionContext, reviewAssistantContext, attachedDoc],
  );

  // Wire palette select handler now that sendWithContext is available
  paletteSelectRef.current = (action: CommandAction, _cmd: string) => {
    setPaletteOpen(false);
    if (action.type === "view" && onChangeView) {
      setInput("");
      onChangeView(action.view);
    } else if (action.type === "prompt") {
      if (action.prompt.endsWith(" ")) {
        setInput(action.prompt);
      } else {
        setInput("");
        sendWithContext(action.prompt);
        setChatSendCount((c) => c + 1);
      }
    }
  };

  const handleNewSession = useCallback(() => {
    newSession();
  }, [newSession]);

  // 2026-06-26 — close the "+" composer menu on outside pointerdown or Esc
  // (mirrors the palette/mention dismissal pattern). Selecting an item closes
  // it inline at the handler.
  useEffect(() => {
    if (!composerMenuOpen) return;
    const onPointerDown = (e: PointerEvent) => {
      if (composerMenuRef.current && !composerMenuRef.current.contains(e.target as Node)) {
        setComposerMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setComposerMenuOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [composerMenuOpen]);

  // Toggle a tool row's expanded details. Records the toolId as a
  // user-initiated toggle so the post-streaming auto-collapse leaves it alone.
  const toggleToolExpanded = useCallback((toolId: string) => {
    userToggledToolsRef.current.add(toolId);
    setExpandedTools((prev) => {
      const next = new Set(prev);
      if (next.has(toolId)) next.delete(toolId);
      else next.add(toolId);
      return next;
    });
  }, []);

  // Demo welcome message is injected by ChatProvider during session init
  // (avoids duplicate due to mount/restore race conditions)

  // Fetch usage for Starter users
  useEffect(() => {
    if (!isStarter) return;
    getAdvisorUsage().then((res) => {
      if (res?.chat) setChatUsage(res.chat);
    }).catch(() => {});
  }, [isStarter, messages.length]);

  // Fetch portfolio symbols for @ mention + action-panel pickers
  // (WhatIfBuilder / ForensicsPicker need symbol + weight to render
  // sorted dropdowns and prefilled selections).
  useEffect(() => {
    portfolioEnrichedHoldings().then((res) => {
      if (res?.holdings) {
        setPortfolioSymbols(
          (res.holdings as any[]).map((h: any) => ({
            symbol: h.symbol,
            sector: h.sector || undefined,
            weight: typeof h.weight === "number" ? h.weight : (typeof h.weight_pct === "number" ? h.weight_pct / 100 : null),
          }))
        );
      }
    }).catch(() => {});
  }, []);

  // Pending file awaiting import mode selection
  const [pendingImportFile, setPendingImportFile] = useState<File | null>(null);
  const [pendingImportInfo, setPendingImportInfo] = useState<string>("");

  const doImport = useCallback(async (file: File, mode: string, info: string) => {
    setUploading(true);
    try {
      const result = await portfolioImportCsv(file, null, mode) as any;
      if (result?.ok) {
        const count = result.imported ?? result.rows_upserted ?? 0;
        let msg = `${info} — ${count} positions imported (${mode}). Ask me anything about your portfolio when you're ready.`;
        if (result.warnings?.length) msg += ` Warnings: ${result.warnings.join(", ")}.`;
        addLocalMessage("assistant", msg);
        // Clear stale cache and notify screens to refresh
        clearApiCache();
        window.dispatchEvent(new Event("portfolio-imported"));
        // 2026-05-17 — user-driven import via Copilot drop-zone; hide the
        // sample-portfolio banner on PortfolioScreen.
        window.dispatchEvent(new Event("portfolio-real-imported"));
        setArtifact({ type: "portfolio_summary" });
        // Refresh portfolio symbols for @ mentions
        portfolioEnrichedHoldings().then((res) => {
          if (res?.holdings) {
            setPortfolioSymbols(
              (res.holdings as any[]).map((h: any) => ({
                symbol: h.symbol,
                sector: h.sector || undefined,
                weight: typeof h.weight === "number" ? h.weight : (typeof h.weight_pct === "number" ? h.weight_pct / 100 : null),
              })),
            );
          }
        }).catch(() => {});
      } else {
        addLocalMessage("assistant", `Import failed: ${result?.error || "Unknown error"}. You can try the Import button for more control.`);
      }
    } catch {
      addLocalMessage("assistant", `Import failed. Please check your file and try again.`);
    } finally {
      setUploading(false);
      setPendingImportFile(null);
      setPendingImportInfo("");
    }
  }, [addLocalMessage, setArtifact]);

  const handleImportMode = useCallback((mode: string) => {
    if (!pendingImportFile) return;
    addLocalMessage("user", mode === "merge" ? "Merge with existing" : mode === "replace" ? "Replace existing portfolio" : "Append new positions only");
    doImport(pendingImportFile, mode, pendingImportInfo);
  }, [pendingImportFile, pendingImportInfo, doImport, addLocalMessage]);

  const handleFiles = useCallback(async (files: File[]) => {
    if (files.length === 0) return;

    const images = files.filter(f => f.type.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp|heic)$/i.test(f.name));
    const csvs = files.filter(f => f.name.toLowerCase().endsWith(".csv"));
    // M2.1 — non-CSV docs (Excel / PDF / notes) become advisor CONTEXT, not a
    // portfolio import. CSV stays on the portfolio-import path (established UX).
    const docs = files.filter(f => /\.(xlsx|md|markdown|txt|text|pdf)$/i.test(f.name));
    const other = files.filter(f => !images.includes(f) && !csvs.includes(f) && !docs.includes(f));

    // Document-as-context path: parse the first doc and attach it; the next
    // message the user sends carries it as analysis context.
    if (docs.length > 0 && images.length === 0 && csvs.length === 0) {
      const f = docs[0];
      setUploading(true);
      try {
        const r = await importDocumentContext(f);
        if (r.ok && r.text) {
          setAttachedDoc({ ...r, name: f.name, size: f.size });
          addLocalMessage("assistant", `Attached **${f.name}**${r.truncated ? " (truncated to fit)" : ""} as context — now ask me anything about it.`);
        } else {
          addLocalMessage("assistant", `I couldn't read **${f.name}** (${r.error || "unsupported file"}). Supported: .csv, .xlsx, .pdf, .md, .txt.`);
        }
      } catch (e: any) {
        if (e?.status === 403) addLocalMessage("assistant", "Attaching a file as context is a Pro feature — upgrade to bring your own models and notes into the analysis.");
        else addLocalMessage("assistant", `I couldn't read ${f.name}. Please try again.`);
      } finally {
        setUploading(false);
      }
      return;
    }

    if (other.length > 0 && images.length === 0 && csvs.length === 0) {
      addLocalMessage("assistant", "Drop a .csv or screenshot to import holdings, or a .xlsx / .pdf / .md / .txt to use as context.");
      return;
    }

    setUploading(true);
    let csvFile: File;
    let info: string;

    try {
      if (images.length > 0) {
        // Extract from all screenshots, combine rows
        addLocalMessage("assistant", `Extracting portfolio data from ${images.length} screenshot${images.length > 1 ? "s" : ""}...`);
        const allRows: any[] = [];
        let detectedFormat: string = "positions";
        let failCount = 0;

        // Process all screenshots in parallel
        const results = await Promise.all(images.map(f => portfolioExtractScreenshot(f)));
        for (let i = 0; i < results.length; i++) {
          const extract = results[i];
          if (extract?.ok && extract.rows?.length) {
            allRows.push(...extract.rows);
            if (extract.format === "transactions") detectedFormat = "transactions";
          } else {
            failCount++;
          }
        }

        if (allRows.length === 0) {
          addLocalMessage("assistant", "Could not extract portfolio data from your screenshots. Try clearer images of a table with stock symbols and quantities.");
          setUploading(false);
          return;
        }

        let csvText: string;
        if (detectedFormat === "transactions") {
          csvText = "symbol,action,qty,price,trade_date\n" +
            allRows.map((r: any) => `${r.symbol},${r.action},${r.qty},${r.price},${r.trade_date}`).join("\n");
        } else {
          csvText = "symbol,qty,avg_cost\n" +
            allRows.map((r: any) => `${r.symbol},${r.qty},${r.avg_cost ?? 0}`).join("\n");
        }
        csvFile = new File([csvText], "screenshot_import.csv", { type: "text/csv" });
        info = `Extracted ${allRows.length} ${detectedFormat} from ${images.length} screenshot${images.length > 1 ? "s" : ""}`;
        let msg = `Found ${allRows.length} ${detectedFormat} across ${images.length} screenshot${images.length > 1 ? "s" : ""}.`;
        if (failCount > 0) msg += ` (${failCount} screenshot${failCount > 1 ? "s" : ""} could not be read.)`;
        addLocalMessage("assistant", msg);
      } else if (csvs.length > 0) {
        addLocalMessage("assistant", `Reading ${csvs[0].name}...`);
        csvFile = csvs[0];
        info = `Imported from ${csvs[0].name}`;
      } else {
        setUploading(false);
        return;
      }

      // Always ask how to import
      setUploading(false);
      setPendingImportFile(csvFile);
      setPendingImportInfo(info);
      if (portfolioSymbols.length > 0) {
        addLocalMessage("assistant", `You already have ${portfolioSymbols.length} positions. How would you like to import?`);
      } else {
        addLocalMessage("assistant", "How would you like to import?");
      }
    } catch {
      addLocalMessage("assistant", "Upload failed. Please check your files and try again.");
      setUploading(false);
    }
  }, [addLocalMessage, setArtifact, doImport, portfolioSymbols]);

  // Drag-and-drop handlers
  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation(); setDragging(true);
  }, []);
  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation(); setDragging(false);
  }, []);
  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation(); setDragging(false);
    const dt = e.dataTransfer.files;
    if (dt?.length) handleFiles(Array.from(dt));
  }, [handleFiles]);

  // Smart auto-scroll: follow the stream ONLY when the user hasn't
  // deliberately scrolled up. Once they scroll up (even slightly) we
  // lock their viewport and show a "↓ New content" pill. Scrolling
  // back to the bottom (or sending a new message) re-engages auto-scroll.
  //
  // Why a ref instead of the distance-from-bottom check: during streaming,
  // new content pushes the bottom further away every animation frame.
  // A pure distance check can't distinguish "user scrolled up" from
  // "content grew past the viewport." The ref records actual user-initiated
  // scroll events so we never yank the viewport while they're reading.

  // Detect user-initiated scroll-up events on the message container.
  useEffect(() => {
    const el = messageListRef.current;
    if (!el) return;
    let prevScrollTop = el.scrollTop;
    function onScroll() {
      const node = messageListRef.current;
      if (!node) return;
      const distance = node.scrollHeight - node.scrollTop - node.clientHeight;
      const scrolledUp = node.scrollTop < prevScrollTop;
      prevScrollTop = node.scrollTop;

      if (distance < 60) {
        // User is at the bottom — re-engage auto-scroll
        userScrolledUpRef.current = false;
        setUnreadBelow(false);
      } else if (scrolledUp) {
        // User actively scrolled upward — lock their position
        userScrolledUpRef.current = true;
      }
    }
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);

  // Auto-scroll on new content — only when user hasn't scrolled up.
  useEffect(() => {
    if (userScrolledUpRef.current) {
      setUnreadBelow(true);
      return;
    }
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // sessionLoading → sessionLoadingDelayed (1.5s delay).
  useEffect(() => {
    if (!sessionLoading) {
      setSessionLoadingDelayed(false);
      return;
    }
    const t = setTimeout(() => setSessionLoadingDelayed(true), 1500);
    return () => clearTimeout(t);
  }, [sessionLoading]);

  // Auto-collapse tool cards once streaming ends.
  //
  // The "1 finding, 3 surfaces" anti-pattern: tool-complete card
  // (expanded) + rich result inline + assistant prose all restate the
  // same finding. Auto-expansion while streaming lets the user see
  // the result land in real time; collapsing after streaming ends
  // shrinks the scrollback so the assistant prose becomes the
  // canonical surface. User can re-expand any tool on demand.
  //
  // Tools the user manually toggled (`userToggledToolsRef`) are
  // left alone — their explicit choice wins.
  const prevStreamingRef = useRef(streaming);
  useEffect(() => {
    if (prevStreamingRef.current && !streaming) {
      // Transition from streaming → idle. Collapse any tool card the
      // user hasn't explicitly opened (or closed) themselves.
      setExpandedTools((prev) => {
        const next = new Set(prev);
        let changed = false;
        for (const id of prev) {
          if (!userToggledToolsRef.current.has(id)) {
            next.delete(id);
            changed = true;
          }
        }
        return changed ? next : prev;
      });
    }
    prevStreamingRef.current = streaming;
  }, [streaming]);

  // @ mention filtering
  const mentionFiltered = mentionOpen
    ? portfolioSymbols.filter((s) => s.symbol.toLowerCase().startsWith(mentionQuery.toLowerCase())).slice(0, 8)
    : [];

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const val = e.target.value;
    setInput(val);
    // Detect @ mention trigger
    const cursor = e.target.selectionStart ?? val.length;
    const before = val.slice(0, cursor);
    const atMatch = before.match(/@([A-Za-z]{0,5})$/);
    if (atMatch) {
      setMentionOpen(true);
      setMentionQuery(atMatch[1]);
      setMentionIndex(0);
    } else {
      setMentionOpen(false);
    }
  };

  const insertMention = (symbol: string) => {
    const cursor = inputRef.current?.selectionStart ?? input.length;
    const before = input.slice(0, cursor);
    const after = input.slice(cursor);
    const atPos = before.lastIndexOf("@");
    const newVal = before.slice(0, atPos) + symbol + " " + after;
    setInput(newVal);
    setMentionOpen(false);
    setTimeout(() => {
      const pos = atPos + symbol.length + 1;
      inputRef.current?.setSelectionRange(pos, pos);
      inputRef.current?.focus();
    }, 0);
  };

  const handleSend = () => {
    const text = input.trim();
    if (!text) return;
    // A2 — soft-steer: while a stream is in flight, Enter sends a redirect into
    // the running analysis (the ◼ button still stops). Gated by a frontend flag
    // (default off); when off we keep the original "locked during streaming"
    // behavior. The backend also self-gates on CHAT_STEERING_ENABLED.
    if (streaming) {
      if (STEERING_ON) {
        steerMessage(text);
        setInput("");
        setMentionOpen(false);
      }
      return;
    }
    setInput("");
    setMentionOpen(false);
    userScrolledUpRef.current = false;
    setUnreadBelow(false);

    // Slash commands — client-side routing
    if (text.startsWith("/")) {
      const parts = text.split(/\s+/);
      const cmd = parts[0].toLowerCase();
      const arg = parts.slice(1).join(" ").trim();

      if (cmd === "/board" && arg) {
        onOpenResearch(arg.toUpperCase());
        return;
      }
      if (cmd === "/dcf" && arg) {
        sendWithContext(`Run a quick DCF on ${arg.toUpperCase()}. Show the valuation model with assumptions.`);
        setChatSendCount((c) => c + 1);
        return;
      }
      if (cmd === "/risk") {
        sendWithContext("Run a full portfolio risk report — stress tests, Monte Carlo, and historical replay.");
        setChatSendCount((c) => c + 1);
        return;
      }
      if (cmd === "/screen") {
        sendWithContext(
          arg
            ? `Do not screen for new stocks. Use "${arg}" only as research context, then help me connect it to holdings I already own or a ticker I name.`
            : "Dawo is scoped to decisions around holdings I already own. Help me research a holding I name, or show which parts of my current portfolio need evidence, tax-cost, or revisit work.",
        );
        setChatSendCount((c) => c + 1);
        return;
      }
      if (cmd === "/compare" && arg) {
        const symbols = arg.split(/[,\s]+/).filter(Boolean).map(s => s.toUpperCase()).join(", ");
        sendWithContext(`Compare ${symbols} head to head as research: valuation, quality, evidence strength, concentration impact, and what would make each thesis worth revisiting. Do not recommend a trade.`);
        setChatSendCount((c) => c + 1);
        return;
      }
    }

    const lower = text.toLowerCase();
    const STOP_WORDS = new Set(["a","an","the","at","me","my","it","is","on","to","do","in","up","if","or","so","no","of","for"]);
    const tickerMatch = lower.match(/(?:analy[sz]e|research|look at|tell me about)\s+([a-z]{1,5})\b/i);
    if (tickerMatch && !STOP_WORDS.has(tickerMatch[1])) {
      onOpenResearch(tickerMatch[1].toUpperCase());
    }

    sendWithContext(text, depth !== "auto" ? { depth } : undefined);
    setChatSendCount((c) => c + 1);
    trackEvent("chat_message_sent");
  };

  // Up-arrow history: cycle through previous user messages
  const queryHistoryRef = useRef<string[]>([]);
  const historyIndexRef = useRef(-1);

  // Build history from messages
  useEffect(() => {
    const userMsgs = messages
      .filter((m) => m.type === "user" && (m as any).content)
      .map((m) => (m as any).content as string)
      .reverse()
      .slice(0, 20);
    queryHistoryRef.current = userMsgs;
  }, [messages]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Command palette navigation
    if (paletteOpen) {
      const filtered = COMMANDS.filter(c => {
        const q = input.replace(/^\//, "").toLowerCase();
        return !q || c.cmd.toLowerCase().includes(q) || c.label.toLowerCase().includes(q);
      });
      if (e.key === "ArrowDown") { e.preventDefault(); setPaletteIndex(i => Math.min(i + 1, filtered.length - 1)); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setPaletteIndex(i => Math.max(i - 1, 0)); return; }
      if (e.key === "Enter" && filtered[paletteIndex]) { e.preventDefault(); paletteSelectRef.current(filtered[paletteIndex].action, filtered[paletteIndex].cmd); return; }
      if (e.key === "Escape") { e.preventDefault(); setPaletteOpen(false); setInput(""); return; }
      if (e.key === "Tab" && filtered[paletteIndex]) { e.preventDefault(); paletteSelectRef.current(filtered[paletteIndex].action, filtered[paletteIndex].cmd); return; }
    }
    if (mentionOpen && mentionFiltered.length > 0) {
      if (e.key === "ArrowDown") { e.preventDefault(); setMentionIndex((i) => (i + 1) % mentionFiltered.length); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setMentionIndex((i) => (i - 1 + mentionFiltered.length) % mentionFiltered.length); return; }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); insertMention(mentionFiltered[mentionIndex].symbol); return; }
      if (e.key === "Escape") { e.preventDefault(); setMentionOpen(false); return; }
    }
    // Up arrow in empty input → cycle through previous queries
    if (e.key === "ArrowUp" && !input.trim() && queryHistoryRef.current.length > 0) {
      e.preventDefault();
      const nextIdx = Math.min(historyIndexRef.current + 1, queryHistoryRef.current.length - 1);
      historyIndexRef.current = nextIdx;
      setInput(queryHistoryRef.current[nextIdx] || "");
      return;
    }
    if (e.key === "ArrowDown" && historyIndexRef.current >= 0) {
      e.preventDefault();
      const nextIdx = historyIndexRef.current - 1;
      historyIndexRef.current = nextIdx;
      setInput(nextIdx >= 0 ? queryHistoryRef.current[nextIdx] || "" : "");
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      historyIndexRef.current = -1;
      handleSend();
    }
  };

  const handleQuickAction = (a: QuickAction) => {
    if (a.action === "upload") {
      // Phase 8.1 Day 5 — telemetry for contextual chips.
      trackEvent("contextual_chip_clicked", {
        chip_label: a.label,
        action: "upload",
        screen,
        is_demo: isDemoSession,
      });
      fileInputRef.current?.click();
      return;
    }
    if (a.message) {
      trackEvent("contextual_chip_clicked", {
        chip_label: a.label,
        screen,
        is_demo: isDemoSession,
      });
      setInput("");
      sendWithContext(a.message);
      setChatSendCount((c) => c + 1);
    }
  };

  return (
    <div className={`copilotPanel ${expanded ? "copilotExpanded" : ""}`} style={{ position: "relative" }}>
      {/* New-chat / History moved to the left rail (AppRail). */}
      {/* Always-on portfolio metrics — relocated from the top header (2026-06-16). */}
      {metrics && metrics.totalValue > 0 && (() => {
        const mctx = metrics.marketContext;
        const showWtd = mctx?.period_type === "week" && metrics.wtdChangePct != null;
        return (
          <div className="copilotMetricsStrip">
            <span className="cmsValue rd-num">${metrics.totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
            {showWtd ? (
              <span className="rd-num" style={{ color: (metrics.wtdChangePct ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 600, fontSize: "0.95rem" }}>
                {(metrics.wtdChangePct ?? 0) >= 0 ? "+" : ""}{(metrics.wtdChangePct ?? 0).toFixed(1)}% {(mctx?.period_label || "This week").toLowerCase()}
              </span>
            ) : (
              <span className="rd-num" style={{ color: metrics.dayChange >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 600, fontSize: "0.95rem" }}>
                {metrics.dayChange >= 0 ? "+" : ""}{metrics.dayChange.toLocaleString(undefined, { maximumFractionDigits: 0 })} ({metrics.dayChangePct >= 0 ? "+" : ""}{metrics.dayChangePct.toFixed(1)}%){mctx?.is_market_open === false ? " at close" : ""}
              </span>
            )}
            <span className="cmsCount rd-num">{metrics.positionCount} pos</span>
          </div>
        );
      })()}

      {/* View tabs relocated to the left rail (AppRail) — 2026-06-16. The board /
          symbol surface has its own close affordance (SymbolDetailScreen back + Esc). */}

      {showSessions ? (
        <div className="copilotSessionsFull">
          <div className="copilotSessionsHeader">
            <button className="copilotSessionsBack" onClick={() => setShowSessions(false)} title="Back to the active conversation">
              <Icon name="back" size={13} strokeWidth={2.2} />
              Back to chat
            </button>
            <span className="copilotSessionsHeaderLabel rd-display">All conversations</span>
          </div>
          <div className="copilotSessionsList">
            {sessions.map((s) => (
              <div
                key={s.id}
                className={`copilotSession ${s.id === currentSessionId ? "copilotSessionActive" : ""}`}
                onClick={() => { switchSession(s.id); setShowSessions(false); }}
              >
                <span className="copilotSessionTitle">{s.title || "New conversation"}</span>
                <button
                  className="copilotSessionDelete"
                  onClick={(e) => { e.stopPropagation(); deleteSession(s.id); }}
                  aria-label="Delete"
                >
                  <Icon name="trash" size={13} strokeWidth={2} />
                </button>
              </div>
            ))}
            {sessions.length === 0 && (
              <div style={{ padding: "16px", fontSize: "0.82rem", color: "var(--muted)" }}>No conversations yet. Ask Dawo anything.</div>
            )}
          </div>
          <button className="copilotNewConvBtn" onClick={() => { handleNewSession(); setShowSessions(false); }}>+ New conversation</button>
        </div>
      ) : (
      <>
      {/* ── Messages (flex: 1, scrollable) ──────────────────── */}
      <div ref={messageListRef} className={`copilotMessages${messages.length <= 1 && isDemoSession ? " copilotMessagesGreeting" : ""}`} onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop} style={{ position: "relative" }}>
        {/* Path C extension (2026-05-18) — the research-publication
            disclaimer moved into the copilotHeader (compressed) to
            save vertical space inside the chat panel. The per-message
            footer in ChatMessage still carries the same line on every
            assistant bubble. */}
        {dragging && (
          <div className="copilotDropOverlay">
            <div className="copilotDropOverlayInner">Drop a file — portfolio (CSV / screenshot) or context (Excel, PDF, notes)</div>
          </div>
        )}
        {/* Phase 7.28 — distinguish three empty states:
            (a) switchSession fired a backend fetch because local cache
                was empty: show "Loading conversation…" so users know
                history is coming rather than staring at a blank panel.
            (b) Session exists but has never had a message (freshly
                created via newSession): show the default "Ask Dawo"
                prompt.
            (c) Session had messages but switchSession's fetch came
                back empty (shouldn't happen in practice — backend
                always carries at least the user turn): treat as (b). */}
        {messages.length === 0 && sessionLoading && sessionLoadingDelayed && (
          <div className="copilotEmpty">
            <div className="copilotSpinner" aria-hidden />
            Loading conversation…
          </div>
        )}
        {/* During the 1.5s grace window (sessionLoading=true but
            sessionLoadingDelayed=false) we render nothing — keeps
            warm-cache switches from flashing the "Ask Dawo" empty
            state for a frame. */}
        {messages.length === 0 && !sessionLoading && (
          <EmptyState
            screen={
              emptyScreenOverride ? emptyScreenOverride
                : rightView === "ipo" ? "ipo" as any
                : rightView === "ideas" ? "opportunities"
                : rightView === "plan" ? "strategy"
                : rightView === "board" && boardSymbol ? "research"
                : rightView === "positions" ? "positions" as any
                : rightView === "sectors" ? "sectors" as any
                : rightView === "saved" ? "saved" as any
                : screen
            }
            currentSymbol={emptyScreenOverride ? null : (rightView === "board" ? boardSymbol : currentSymbolForChat)}
            holdings={portfolioSymbols}
            hasPortfolio={portfolioSymbols.length > 0 || isDemoSession}
            isDemoSession={isDemoSession}
            updatesInsight={todayInsight}
            todaySnapshot={todaySnapshot}
            planAssistantContext={planAssistantContext}
            reviewAssistantContext={reviewAssistantContext}
            onOpenToday={() => onNavigate("updates")}
            onSend={(msg) => { sendWithContext(msg); setChatSendCount((c) => c + 1); }}
            onUpload={() => fileInputRef.current?.click()}
            setArtifact={setArtifact}
          />
        )}
        {messages.map((m: UnifiedMessage) => {
          if (m.type === "user") return (
            <div key={m.id} className="chatMsg user"><div className="chatMsgBubble">{m.content}</div></div>
          );
          // Board greeting — the analyst opener, formatted exactly like the Today
          // hero (verdict dot + uppercase label + 1rem/600 headline) + the
          // standard chat chips. NO white tile — renders directly on the chat bg.
          if (m.type === "board_greeting") {
            // Driver model (2026-09-06): the verdict word and the conviction band
            // are retired from the user path. The greeting opens with the read,
            // not a call; `m.view` / `m.conviction` are ignored on purpose.
            return (
              <div key={m.id} style={{ margin: "2px 0 14px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 7, marginBottom: 6 }}>
                  <span aria-hidden style={{ width: 8, height: 8, borderRadius: "50%", flexShrink: 0, background: "var(--accent, #1A8FD4)" }} />
                  <span style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)" }}>The read</span>
                </div>
                <div className="rd-display" style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.4 }}>
                  {parseMessageContent(m.headline, false)}
                </div>
                {m.items.length > 0 && (
                  <div className="chatEmptyCards" style={{ marginTop: 10, maxWidth: "100%" }}>
                    {m.items.map((c, i) => (
                      <button
                        key={i}
                        className="chatEmptyCard"
                        onClick={() => { sendWithContext(c.message); setChatSendCount((cc) => cc + 1); }}
                        disabled={streaming}
                      >
                        <svg className="chatEmptyCardIcon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d={c.icon}/></svg>
                        <div className="chatEmptyCardText">
                          <div className="chatEmptyCardLabel rd-display">{c.label}</div>
                          <div className="chatEmptyCardSub">{c.subtitle}</div>
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            );
          }
          if (m.type === "assistant") return (
            <div
              key={m.id}
              className="chatMsg assistant"
              style={{ position: "relative" }}
            >
              {parseMessageContent(m.content, m.streaming)}
              {m.streaming && <span className="streamCursor" />}
              {/* Hover-to-reveal copy button. Only on completed
                  messages (no point copying a partial stream). */}
              {!m.streaming && m.content && (
                <button
                  type="button"
                  className="chatMsgCopyBtn"
                  onClick={() => {
                    try {
                      navigator.clipboard.writeText(m.content);
                    } catch {}
                  }}
                  title="Copy message"
                  aria-label="Copy message"
                  style={{
                    position: "absolute",
                    top: 4,
                    right: 4,
                    background: "var(--bg-inset)",
                    border: "1px solid var(--border)",
                    color: "var(--muted)",
                    fontSize: "0.66rem",
                    padding: "2px 6px",
                    borderRadius: 4,
                    cursor: "pointer",
                    // Always discoverable on touch, but subtle —
                    // brighter on hover/focus so it feels like an
                    // optional action rather than chrome.
                    opacity: 0.5,
                    transition: "opacity 0.15s ease",
                    fontFamily: "inherit",
                  }}
                  onMouseEnter={(e) => { e.currentTarget.style.opacity = "1"; }}
                  onMouseLeave={(e) => { e.currentTarget.style.opacity = "0.5"; }}
                  onFocus={(e) => { e.currentTarget.style.opacity = "1"; }}
                  onBlur={(e) => { e.currentTarget.style.opacity = "0.5"; }}
                >
                  Copy
                </button>
              )}
              {/* P0 — collapsible "Sources" trail: the verdict-backed evidence
                  (filing excerpts + EDGAR links, consensus datapoints, news)
                  for the symbols this answer is about, so the user can check
                  what the claims rest on. Only on completed answers. */}
              {!m.streaming && m.sources ? (
                <ChatSourcesPanel sources={m.sources} />
              ) : null}
            </div>
          );
          if (m.type === "tool_start") {
            const toolName = (m as any).tool;
            // Phase 8.1 — structural tools (propose_plan, finalize_analysis,
            // update_plan_step) don't render a "Running tool..." spinner;
            // the dedicated cards appear instantly on tool_complete (these
            // are pass-throughs with zero server work).
            if (STRUCTURAL_TOOLS.has(toolName)) return null;
            toolTimesRef.current.set((m as any).toolId || m.id, m.ts);
            return (
              <div key={m.id} className="chatToolEvent chatToolRunning">
                <span className="chatToolSpinner" />
                <span>Running <strong>{toolLabel(toolName)}</strong>...</span>
              </div>
            );
          }
          if (m.type === "tool_complete") {
            const toolId = (m as any).toolId || m.id;
            const toolName = (m as any).tool;
            // Phase 8.1 — structural agentic tools.
            if (INVISIBLE_STRUCTURAL_TOOLS.has(toolName)) {
              // update_plan_step is pure side-effect (it advanced the
              // existing PlanCard via PlanContext). No visible row.
              return null;
            }
            if (toolName === "propose_plan") {
              return (
                <PlanCard
                  key={m.id}
                  data={(m as any).result || {}}
                  messageId={m.id}
                />
              );
            }
            if (toolName === "finalize_analysis") {
              return (
                <SynthesisCard
                  key={m.id}
                  data={(m as any).result || {}}
                  onContinuationClick={(q) => sendWithContext(q)}
                />
              );
            }
            if (toolName === "ask_user") {
              return (
                <AskUserCard
                  key={m.id}
                  data={(m as any).result || {}}
                  onAnswer={(reply) => sendWithContext(reply)}
                />
              );
            }
            if (toolName === "propose_review_action") {
              return (
                <ReviewActionCard
                  key={m.id}
                  proposal={(m as any).result || {}}
                />
              );
            }
            // NL what-if (Phase 5) — render a dedicated inline card; the
            // "Open in valuation panel →" affordance mounts the ValuationPanel
            // (working surface) with the mapped overrides PRE-APPLIED. Not in
            // PROMOTE_WHITELIST, so it renders inline (no auto-promote).
            if (toolName === "whatif_valuation") {
              const r = (m as any).result || {};
              const wsym = r?.symbol ? String(r.symbol).toUpperCase() : undefined;
              // One whole: if the brief for this symbol is already open, route the
              // overrides INTO its live editors (apply_whatif) instead of a
              // competing canvas. Else mount the canvas ValuationPanel as before.
              const briefOpen = !!boardSymbol && !!wsym && boardSymbol.toUpperCase() === wsym;
              // CTA plan 3a — "Make this your call →". Only when this symbol's
              // Brief is open: scroll-to + highlight the hero capture (reusing
              // the PanelCommand bus) AND fire `dawo-conviction-focus` so the
              // YourConvictions capture opens its form + centers itself. The
              // user authors the call; Dawo keeps the record (research, not
              // advice). Additive — never replaces the "Apply in the brief →"
              // CTA. Shared by both the promote-to-stage chip path and the
              // inline-card path below.
              const makeYourCall =
                briefOpen && wsym
                  ? () => {
                      panelDispatch({ action: "highlight", targets: [{ type: "section", id: "your-conviction" }] });
                      panelDispatch({ action: "scroll_to", target: { type: "section", id: "your-conviction" } });
                      if (typeof window !== "undefined") {
                        window.dispatchEvent(new CustomEvent("dawo-conviction-focus", { detail: { symbol: wsym } }));
                      }
                    }
                  : undefined;
              // Redesign ([data-rd="1"]): chip in chat, full WhatIfResultCard
              // once on the stage (no double render). PRESERVES the special
              // branch — when the symbol's brief is already open, the chip
              // routes the overrides INTO its live editors (apply_whatif)
              // instead of a competing stage panel; the auto-promote proposal is
              // vetoed by AppLayout while a board is open, so nothing competes.
              // Otherwise the WhatIfResultCard promotes to the stage. ok:false
              // (friendly error) falls through to the inline message below.
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                const onChip =
                  briefOpen && r?.overrides
                    ? () => panelDispatch({ action: "apply_whatif", symbol: wsym!, overrides: r.overrides })
                    : () =>
                        panelDispatch({
                          action: "focus_artifact",
                          panel: {
                            id: toolId,
                            type: toolName,
                            tool: toolName,
                            data: r,
                            symbol: wsym,
                            title: toolLabel(toolName),
                          },
                        });
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      onOpen={onChip}
                      chipLabel={briefOpen && r?.overrides ? "↗ apply in brief" : "↗ panel"}
                    />
                    {/* CTA plan 3a — surface the conviction capture so the
                        reprice can become the user's authored call. */}
                    {makeYourCall && (
                      <button
                        type="button"
                        onClick={makeYourCall}
                        style={{
                          marginTop: 4, padding: 0, background: "transparent", border: "none",
                          cursor: "pointer", fontFamily: "inherit", fontSize: "0.74rem",
                          fontWeight: 600, color: "var(--text-2, var(--text))", textAlign: "left",
                        }}
                      >
                        Make this your call →
                      </button>
                    )}
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                    )}
                  </div>
                );
              }
              const openPanel =
                isMobile || r?.ok === false
                  ? undefined
                  : briefOpen && r?.overrides
                  ? () => panelDispatch({ action: "apply_whatif", symbol: wsym!, overrides: r.overrides })
                  : () =>
                      panelDispatch({
                        action: "focus_artifact",
                        panel: {
                          id: toolId + "-val",
                          type: "get_la_verdict",
                          tool: "get_la_verdict",
                          data: r.verdict || { symbol: r.symbol, expected_price: r.new_expected },
                          symbol: wsym,
                          title: wsym ? `${wsym} valuation — your what-if` : "Valuation — your what-if",
                          whatif: r.overrides || undefined,
                        },
                      });
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <WhatIfResultCard result={r} onOpenPanel={openPanel} openLabel={briefOpen && r?.overrides ? "Apply in the brief →" : undefined} onMakeYourCall={makeYourCall} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar
                      actions={r.next_actions}
                      stage={r.workflow_stage}
                      onActionClick={(q: string) => sendWithContext(q)}
                    />
                  )}
                </div>
              );
            }
            // Model round-trip diff (M2.2) — render the side-by-side diff card;
            // "Open in valuation panel →" mounts the ValuationPanel with the
            // user's assumptions PRE-APPLIED (same overrides shape as what-if).
            if (toolName === "compare_my_assumptions") {
              const r = (m as any).result || {};
              const wsym = r?.symbol ? String(r.symbol).toUpperCase() : undefined;
              const briefOpen = !!boardSymbol && !!wsym && boardSymbol.toUpperCase() === wsym;
              // Redesign ([data-rd="1"]): promote to the stage — chip in chat,
              // ModelDiffCard once on the surface (no double render). When the
              // symbol's brief is open, the chip APPLIES the edits into the live
              // valuation editors (apply_whatif) instead of spawning a competing
              // panel. Trivial "matches" results stay inline. Flag-off unchanged.
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      chipLabel={briefOpen && r?.overrides ? "↗ apply in brief" : "↗ panel"}
                      onOpen={() =>
                        briefOpen && r?.overrides
                          ? panelDispatch({ action: "apply_whatif", symbol: wsym!, overrides: r.overrides })
                          : panelDispatch({
                              action: "focus_artifact",
                              panel: {
                                id: toolId,
                                type: toolName,
                                tool: toolName,
                                data: r,
                                symbol: wsym,
                                title: toolLabel(toolName),
                              },
                            })
                      }
                    />
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                    )}
                  </div>
                );
              }
              const openPanel =
                isMobile || r?.ok === false || r?.matches || !r?.overrides
                  ? undefined
                  : briefOpen
                  ? () => panelDispatch({ action: "apply_whatif", symbol: wsym!, overrides: r.overrides })
                  : () =>
                      panelDispatch({
                        action: "focus_artifact",
                        panel: {
                          id: toolId + "-val",
                          type: "get_la_verdict",
                          tool: "get_la_verdict",
                          data: r.verdict || { symbol: r.symbol, expected_price: r.new_expected },
                          symbol: wsym,
                          title: wsym ? `${wsym} valuation — your model` : "Valuation — your model",
                          whatif: r.overrides || undefined,
                        },
                      });
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <ModelDiffCard result={r} onOpenPanel={openPanel} openLabel={briefOpen ? "Apply in the brief →" : undefined} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar
                      actions={r.next_actions}
                      stage={r.workflow_stage}
                      onActionClick={(q: string) => sendWithContext(q)}
                    />
                  )}
                </div>
              );
            }
            // Agentic flagship (research plan) — render the multi-section plan
            // card; "Open in panel →" mounts the same card on the working surface.
            if (toolName === "run_research_plan") {
              const r = (m as any).result || {};
              // Redesign ([data-rd="1"]): promote to the stage — the chat row is
              // a compact chip and the full ResearchPlanCard renders ONCE on the
              // working surface (no-duplication contract). The auto-promote
              // effect pushes it; the chip re-focuses. Flag-off keeps the inline
              // card below (additive + reversible).
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      onOpen={() =>
                        panelDispatch({
                          action: "focus_artifact",
                          panel: {
                            id: toolId,
                            type: toolName,
                            tool: toolName,
                            data: r,
                            title: toolLabel(toolName),
                          },
                        })
                      }
                    />
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar
                        actions={r.next_actions}
                        stage={r.workflow_stage}
                        onActionClick={(q: string) => sendWithContext(q)}
                      />
                    )}
                  </div>
                );
              }
              const openPanel =
                !isMobile && r?.ok !== false && !r?.gated
                  ? () =>
                      panelDispatch({
                        action: "focus_artifact",
                        panel: {
                          id: toolId + "-plan",
                          type: "research_plan",
                          tool: "run_research_plan",
                          data: r,
                          title: "Research plan",
                        },
                      })
                  : undefined;
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <ResearchPlanCard result={r} onOpenPanel={openPanel} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar
                      actions={r.next_actions}
                      stage={r.workflow_stage}
                      onActionClick={(q: string) => sendWithContext(q)}
                    />
                  )}
                </div>
              );
            }
            if (toolName === "sensitivity_analysis") {
              const r = (m as any).result || {};
              // Redesign ([data-rd="1"]): promote to the stage — chip in chat,
              // full SensitivityCard once on the working surface (no double
              // render). Flag-off keeps the inline card (additive + reversible).
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      onOpen={() =>
                        panelDispatch({
                          action: "focus_artifact",
                          panel: {
                            id: toolId,
                            type: toolName,
                            tool: toolName,
                            data: r,
                            symbol: r?.symbol ? String(r.symbol).toUpperCase() : undefined,
                            title: toolLabel(toolName),
                          },
                        })
                      }
                    />
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                    )}
                  </div>
                );
              }
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <SensitivityCard result={r} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                  )}
                </div>
              );
            }
            if (toolName === "reverse_dcf") {
              const r = (m as any).result || {};
              // Redesign ([data-rd="1"]): promote to the stage — chip in chat,
              // full ReverseDcfCard once on the working surface (no double
              // render). Flag-off keeps the inline card (additive + reversible).
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      onOpen={() =>
                        panelDispatch({
                          action: "focus_artifact",
                          panel: {
                            id: toolId,
                            type: toolName,
                            tool: toolName,
                            data: r,
                            symbol: r?.symbol ? String(r.symbol).toUpperCase() : undefined,
                            title: toolLabel(toolName),
                          },
                        })
                      }
                    />
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                    )}
                  </div>
                );
              }
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <ReverseDcfCard result={r} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                  )}
                </div>
              );
            }
            if (toolName === "batch_whatif" || toolName === "sector_whatif") {
              const r = (m as any).result || {};
              // Redesign ([data-rd="1"]): promote to the stage — chip in chat,
              // full BatchWhatIfCard once on the working surface (no double
              // render). Flag-off keeps the inline card (additive + reversible).
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      onOpen={() =>
                        panelDispatch({
                          action: "focus_artifact",
                          panel: {
                            id: toolId,
                            type: toolName,
                            tool: toolName,
                            data: r,
                            symbol: r?.symbol ? String(r.symbol).toUpperCase() : undefined,
                            title: toolLabel(toolName),
                          },
                        })
                      }
                    />
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                    )}
                  </div>
                );
              }
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <BatchWhatIfCard result={r} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                  )}
                </div>
              );
            }
            if (toolName === "assumption_sweep") {
              const r = (m as any).result || {};
              // Redesign ([data-rd="1"]): promote to the stage — chip in chat,
              // full SweepCard once on the working surface (no double render).
              // Flag-off keeps the inline card (additive + reversible).
              if (!isMobile && isPromotableTool(toolName) && isStageWorthy(r)) {
                return (
                  <div key={m.id} className="chatToolEvent chatToolDone">
                    <PromotedToolChipHeader
                      toolName={toolName}
                      summary={(m as any).summary}
                      result={r}
                      onOpen={() =>
                        panelDispatch({
                          action: "focus_artifact",
                          panel: {
                            id: toolId,
                            type: toolName,
                            tool: toolName,
                            data: r,
                            symbol: r?.symbol ? String(r.symbol).toUpperCase() : undefined,
                            title: toolLabel(toolName),
                          },
                        })
                      }
                    />
                    {!streaming && r?.next_actions?.length > 0 && (
                      <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                    )}
                  </div>
                );
              }
              return (
                <div key={m.id} className="chatToolEvent chatToolDone">
                  <SweepCard result={r} />
                  {!streaming && r?.next_actions?.length > 0 && (
                    <NextActionsBar actions={r.next_actions} stage={r.workflow_stage} onActionClick={(q: string) => sendWithContext(q)} />
                  )}
                </div>
              );
            }
            // Tool results render INLINE — this is the unified canvas+chat surface
            const toolResult = (m as any).result;
            const isScreener = toolName === "natural_language_screen";
            const isRiskTool = hasRichRenderer(toolName);
            const isCompare = toolName === "compare_symbols";
            if ((isScreener || isRiskTool || isCompare) && !autoExpandedRef.current.has(toolId)) {
              autoExpandedRef.current.add(toolId);
              if (!expandedTools.has(toolId)) {
                setExpandedTools(prev => new Set(prev).add(toolId));
              }
            }
            const isExpanded = expandedTools.has(toolId);
            // Promotable tools live on the working surface (right panel): the
            // chat row becomes a chip (click → open/refocus the panel) and the
            // full card is NOT rendered inline — this avoids the double-render
            // that sank the earlier canvas. Non-promotable tools keep the inline
            // expand/collapse card plus a manual "⤢ open in panel" control.
            const isPromotable = !isMobile && !!toolResult && isPromotableTool(toolName);
            const openInPanel = () => panelDispatch({
              action: "focus_artifact",
              panel: {
                id: toolId,
                type: toolName,
                tool: toolName,
                data: toolResult,
                symbol: (toolResult as any)?.symbol ? String((toolResult as any).symbol).toUpperCase() : undefined,
                title: toolLabel(toolName),
              },
            });
            return (
              <div key={m.id} className="chatToolEvent chatToolDone">
                <div
                  className="chatToolHeader"
                  role="button"
                  tabIndex={0}
                  aria-expanded={isPromotable ? undefined : isExpanded}
                  onClick={() => (isPromotable ? openInPanel() : toggleToolExpanded(toolId))}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (isPromotable) { openInPanel(); } else { toggleToolExpanded(toolId); } }
                  }}
                >
                  <span className="chatToolIcon">✓</span>
                  <span><strong>{toolLabel(toolName)}</strong> — {cleanToolSummary(toolName, (m as any).summary, toolResult)}</span>
                  {/* Manual "open in panel" for non-promotable tools (desktop).
                      Promotable tools use the whole row + an "in panel" hint. */}
                  {toolResult && !isMobile && !isPromotable && (
                    <button
                      type="button"
                      title="Open in panel"
                      onClick={(e) => { e.stopPropagation(); openInPanel(); }}
                      style={{
                        background: "transparent", border: "none", color: "var(--muted)",
                        cursor: "pointer", fontSize: "0.82rem", padding: "0 4px",
                        fontFamily: "inherit", lineHeight: 1,
                      }}
                    >
                      ⤢
                    </button>
                  )}
                  <span className="chatToolViewBtn" aria-hidden="true" style={isPromotable ? { fontSize: "0.66rem", color: "var(--muted)" } : undefined}>
                    {isPromotable ? "↗ panel" : (isExpanded ? "▴" : "▾")}
                  </span>
                </div>
                {!isPromotable && isExpanded && toolResult && (
                  isScreener && Array.isArray(toolResult?.results) ? (
                    <ScreenerResultsTable
                      results={toolResult.results}
                      totalMatches={toolResult.total_matches}
                      query={toolResult.query}
                      onOpenResearch={onOpenResearch}
                    />
                  ) : isRiskTool ? (
                    <RiskToolResultCard
                      tool={toolName}
                      result={toolResult}
                      onOpenResearch={onOpenResearch}
                      onAskDawo={(q: string) => sendWithContext(q)}
                    />
                  ) : isCompare ? (
                    <CompareResultCard
                      data={toolResult}
                      onOpenResearch={onOpenResearch}
                    />
                  ) : (
                    <GenericToolResult result={toolResult} />
                  )
                )}
                {/* A3 — adversarial self-check. Shown beneath the verdict row
                    even for promotable tools (the chip routes the full card to
                    the panel) so the trust signal stays in the conversation.
                    Backend only attaches `verification` when
                    VERIFICATION_CARD_ENABLED is on. */}
                {toolResult?.verification?.challenged && (
                  <VerificationCard verification={toolResult.verification} />
                )}
                {!streaming && toolResult?.next_actions?.length > 0 && (
                  <NextActionsBar
                    actions={toolResult.next_actions}
                    stage={toolResult.workflow_stage}
                    onActionClick={(q: string) => sendWithContext(q)}
                  />
                )}
              </div>
            );
          }
          if (m.type === "tool_error") {
            // When a tool fails but Dawo keeps streaming, surface
            // "still attempting…" so the user understands the agent
            // is trying a fallback rather than silently broken.
            // Once the stream ends with no recovery, the error stays
            // visible by itself — which is the failure state.
            return (
              <div
                key={m.id}
                className="chatToolEvent chatToolError"
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                  padding: "8px 12px",
                  background: "var(--tone-bad-bg)",
                  border: "1px solid var(--tone-bad-border)",
                  borderRadius: 6,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className="chatToolIcon">✗</span>
                  <span>
                    <strong>{toolLabel((m as any).tool)}</strong> — {(m as any).error}
                  </span>
                </div>
                {streaming && (
                  <div
                    style={{
                      fontSize: "0.72rem",
                      color: "var(--muted)",
                      fontStyle: "italic",
                      paddingLeft: 22,
                    }}
                  >
                    Attempting alternate approach…
                  </div>
                )}
              </div>
            );
          }
          if (m.type === "suggestions") return (
            <div key={m.id} className="copilotChips" style={{ padding: "4px 0" }}>
              {(m as any).items.map((s: string, i: number) => (
                <button key={i} className="copilotChip dawoChip" onClick={() => { sendWithContext(s); setChatSendCount((c) => c + 1); }} disabled={streaming}>{s}</button>
              ))}
            </div>
          );
          // Deploy wedge — the "I have $X to deploy" affordance. An OFFER (not an
          // auto-navigate): a non-intrusive chip that routes into the Deploy
          // planner pre-filled with the detected amount. rd-gated so flag-off is
          // byte-identical (the message exists in state but renders nothing).
          if (m.type === "deploy_intent") {
            if (!isRedesignOn()) return null;
            const amt = (m as any).amount as number;
            const label = formatDeployAmount(amt);
            return (
              <div key={m.id} className="copilotChips" style={{ padding: "4px 0" }}>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5, marginBottom: 6 }}>
                  Sounds like you&rsquo;ve got capital to put to work.
                </div>
                <button
                  className="copilotChip dawoChip"
                  onClick={() => {
                    panelDispatch({ action: "navigate", screen: "deploy", amount: amt });
                    trackEvent("deploy_intent_chip_clicked", { amount: amt });
                  }}
                >
                  Open the deploy planner with {label} &rarr;
                </button>
              </div>
            );
          }
          if (m.type === "system") return (
            <div key={m.id} className="chatMsg assistant" style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
              {m.content}
            </div>
          );
          return null;
        })}
        {/* Extended thinking — shown when Claude shares its reasoning */}
        {thinkingText && (
          <div className={`copilotThinkingBlock ${!streaming && thinkingCollapsed ? "collapsed" : ""}`} onClick={() => !streaming && setThinkingCollapsed((p) => !p)}>
            <div className="copilotThinkingHeader">
              <span className="copilotThinkingDot" />
              {streaming ? "Reasoning..." : (thinkingCollapsed ? "Reasoning (click to expand)" : "Reasoning (click to collapse)")}
            </div>
            {(streaming || !thinkingCollapsed) && (
              <div className="copilotThinkingText">{thinkingText}</div>
            )}
          </div>
        )}
        {/* Thinking indicator — shown after user sends, before first token */}
        {thinking && !thinkingText && (
          <div className="copilotThinking">
            <span className="thinkingDot" />
            <span className="thinkingDot" />
            <span className="thinkingDot" />
            <span className="thinkingLabel">
              {thinkingSlow ? "Working on it..." : "Thinking..."}
            </span>
          </div>
        )}
        {/* Error with retry. "Retry" was ambiguous — users couldn't
            tell whether the click would resume the partial stream
            (cheap) or restart the whole thing (expensive on tool-heavy
            flows). Today it always restarts; the label now says so. */}
        {streamError && !streaming && !thinking && (
          <div className="copilotStreamError">
            <span>{streamError}</span>
            <button
              className="copilotRetryBtn"
              onClick={retryLastMessage}
              title="Re-send the last message from scratch"
            >
              Restart from last message
            </button>
          </div>
        )}
        {/* Import mode chooser */}
        {pendingImportFile && (
          <div className="copilotImportChoices">
            <button className="copilotImportChoice" onClick={() => handleImportMode("merge")}>
              <strong>Merge</strong>
              <span>Update existing, add new</span>
            </button>
            <button className="copilotImportChoice" onClick={() => handleImportMode("replace")}>
              <strong>Replace</strong>
              <span>Start fresh with this data</span>
            </button>
            <button className="copilotImportChoice" onClick={() => handleImportMode("append")}>
              <strong>Append</strong>
              <span>Only add new positions</span>
            </button>
          </div>
        )}
        <div ref={bottomRef} />
        {unreadBelow && (
          <button
            type="button"
            onClick={() => {
              userScrolledUpRef.current = false;
              setUnreadBelow(false);
              bottomRef.current?.scrollIntoView({ behavior: "smooth" });
            }}
            style={{
              position: "sticky",
              bottom: 12,
              alignSelf: "center",
              padding: "6px 12px",
              fontSize: "0.74rem",
              fontWeight: 600,
              color: "var(--text)",
              background: "var(--card2)",
              border: "1px solid var(--border)",
              borderRadius: 999,
              cursor: "pointer",
              boxShadow: "0 2px 8px rgba(0,0,0,0.18)",
              fontFamily: "inherit",
            }}
            aria-label="Jump to latest message"
          >
            ↓ New content
          </button>
        )}
      </div>

      {/* OnboardingChecklist retired 2026-05-17 — the new WelcomeCard
          on the PortfolioScreen covers the same 3-item checklist in
          one place instead of duplicating across CopilotPanel + the
          portfolio empty state. */}

      {/* ── Context-aware Quick Actions (Phase 8.1 Day 4) ───────
            Chips are derived from the user's current context:
            screen, holdings (top sector + top positions), and whichever
            symbol is open in the research panel. Replaces the static
            screen-keyed QUICK_ACTIONS map. */}
      {/* 2026-05-16 — streaming status indicator. Before this, once
          the LLM ran a few tools the user had no way to tell whether
          Dawo was still working or had silently stopped. The pill
          stays visible whenever `streaming === true` (between
          sendMessage and onDone) and includes a Stop button so users
          can cancel runaway agentic flows. */}
      {/* "Dawo is working" banner removed — streaming is already visible
          in the message stream and stop button is in the input area. */}

      {(reviewAnchor || decisionAnchor) && (
        <div
          data-ask-dawo-context
          aria-label={reviewAnchor ? `Current review: ${reviewAnchor}` : `Current decision: ${decisionAnchor}`}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            padding: "7px 12px",
            borderTop: "1px solid var(--border)",
            background: "transparent",
            fontSize: "0.74rem",
            lineHeight: 1.4,
          }}
        >
          <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--text-2)", fontWeight: 650 }}>
            {reviewAnchor || decisionAnchor}
          </span>
          {reviewAssistantContext
            ? reviewAssistantContext.proposals.some((proposal) => proposal.verificationStatus !== "verified" || proposal.unresolved) && (
              <span style={{ flexShrink: 0, color: "var(--tone-warn)", whiteSpace: "nowrap" }}>
                Needs verification
              </span>
            )
            : relevantDecisionContext?.missingData?.length ? (
            <span style={{ flexShrink: 0, color: "var(--tone-warn)", whiteSpace: "nowrap" }}>
              {relevantDecisionContext.missingData.length} data {relevantDecisionContext.missingData.length === 1 ? "gap" : "gaps"}
            </span>
          ) : null}
        </div>
      )}

      {messages.length > 0 && <div className="copilotChips">
        {contextualSuggestions({
          screen:
            emptyScreenOverride ? emptyScreenOverride
              : rightView === "ipo" ? "ipo"
              : rightView === "ideas" ? "opportunities"
              : rightView === "board" && boardSymbol ? "research"
              : rightView === "positions" ? "positions"
              : rightView === "sectors" ? "sectors"
              : rightView === "markets" ? "sectors"
              : rightView === "portfolio" ? "portfolio"
              : rightView === "plan" ? "strategy"
              : screen === "updates" ? "updates"
              : screen === "opportunities" ? "opportunities"
              // Deploy has its own chip set (the "I have $X — what now?" moment);
              : screen === "deploy" ? "deploy"
              : screen,
          isDemoSession,
          holdings: portfolioSymbols,
          currentSymbol: emptyScreenOverride ? null : (rightView === "board" ? boardSymbol : currentSymbolForChat),
          messageCount: messages.length,
          completedTools: completedToolsSet,
          streaming,
          lastToolResults: lastToolResultsMap,
          planAssistantContext,
          reviewAssistantContext,
        }).map((a) => (
          <button
            key={a.label}
            className="copilotChip dawoChip"
            onClick={() => handleQuickAction(a)}
            disabled={streaming || (uploading && a.action === "upload")}
          >
            {uploading && a.action === "upload" ? "Uploading..." : a.label}
          </button>
        ))}
      </div>}

      {/* Hidden file input */}
      <input
        ref={fileInputRef}
        type="file"
        accept=".csv,.xlsx,.md,.markdown,.txt,.pdf,image/*"
        multiple
        style={{ display: "none" }}
        onChange={(e) => {
          const fl = e.target.files;
          if (fl?.length) handleFiles(Array.from(fl));
          e.target.value = "";
        }}
      />

      {/* ── Input at BOTTOM ─────────────────────────────────── */}
      {/* Inline quota warning: surfaces "last free message" before the
          user wastes it. Previously the limit was only enforced AFTER
          the send round-tripped to the backend — Starter users would
          send their 3rd message, wait, then see "you've used all 3"
          with no warning that #3 was their last. */}
      {isStarter && chatUsage && chatUsage.remaining === 1 && !streaming && (
        <div
          style={{
            margin: "0 12px 6px",
            padding: "6px 10px",
            background: "var(--tone-warn-bg)",
            border: "1px solid var(--tone-warn-border)",
            borderRadius: 6,
            fontSize: "0.74rem",
            color: "var(--tone-warn)",
            lineHeight: 1.4,
          }}
        >
          Last free message today — <a href="/pricing" style={{ color: "var(--text)", textDecoration: "underline" }}>upgrade to Pro</a> for unlimited.
        </div>
      )}
      {isStarter && chatUsage && chatUsage.remaining === 0 && !streaming && (
        <div
          style={{
            margin: "0 12px 6px",
            padding: "6px 10px",
            background: "var(--tone-bad-bg)",
            border: "1px solid var(--tone-bad-border)",
            borderRadius: 6,
            fontSize: "0.74rem",
            color: "var(--tone-bad)",
            lineHeight: 1.4,
          }}
        >
          Out of free messages — <a href="/pricing" style={{ color: "var(--text)", textDecoration: "underline" }}>upgrade to Pro</a> or come back tomorrow.
        </div>
      )}

      {/* M2.1 — attached-file chip: parsed doc rides along as context on the
          next send, then clears. */}
      {attachedDoc && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            margin: "0 12px 6px",
            padding: "6px 10px",
            background: "var(--card2, var(--card))",
            border: "1px solid var(--border)",
            borderRadius: 8,
            fontSize: "0.74rem",
            color: "var(--text-2)",
          }}
        >
          <span style={{ fontSize: "0.82rem" }}>📎</span>
          <span style={{ fontWeight: 600, color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 180 }}>
            {attachedDoc.name}
          </span>
          <span style={{ color: "var(--muted)" }}>
            {Math.max(1, Math.round(attachedDoc.size / 1024))} KB · context for next message
          </span>
          {attachedDoc.truncated && (
            <span style={{ color: "var(--tone-warn)", border: "1px solid var(--tone-warn-border)", borderRadius: 4, padding: "0 5px", fontSize: "0.66rem" }}>
              truncated
            </span>
          )}
          <button
            type="button"
            onClick={() => setAttachedDoc(null)}
            aria-label="Remove attached file"
            title="Remove"
            style={{ marginLeft: "auto", background: "transparent", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.9rem", lineHeight: 1, padding: 2 }}
          >
            ✕
          </button>
        </div>
      )}

      <div className="copilotInputArea copilotInputBottom" style={{ position: "relative" }}>
        {/* / Command palette */}
        {paletteOpen && (
          <CommandPalette
            filter={input}
            onSelect={(a, c) => paletteSelectRef.current(a, c)}
            onClose={() => { setPaletteOpen(false); setInput(""); }}
            activeIndex={paletteIndex}
            onChangeIndex={setPaletteIndex}
          />
        )}
        {/* @ Mention dropdown */}
        {mentionOpen && mentionFiltered.length > 0 && (
          <div className="copilotMentionDropdown">
            {mentionFiltered.map((s, i) => (
              <div
                key={s.symbol}
                className={`copilotMentionItem ${i === mentionIndex ? "copilotMentionItemActive" : ""}`}
                onMouseDown={(e) => { e.preventDefault(); insertMention(s.symbol); }}
                onMouseEnter={() => setMentionIndex(i)}
              >
                <span className="copilotMentionSymbol">{s.symbol}</span>
                {s.sector && <span className="copilotMentionSector">{s.sector}</span>}
              </div>
            ))}
            <div
              style={{
                padding: "6px 12px",
                fontSize: "0.66rem",
                color: "var(--muted)",
                borderTop: "1px solid var(--border)",
                fontStyle: "italic",
              }}
            >
              ↑↓ navigate · Enter to insert · Esc to close
            </div>
          </div>
        )}
        {/* "+" composer menu — attach a file, the 4 tool shortcuts, and a
            "/ for commands" hint (Claude/Codex pattern). */}
        {/* 2026-06-26 — Claude-Code-style composer: one bordered, full-width box
            on a single row — the "+" menu, the textarea (which fills the width),
            and send/stop, all vertically centered. Previously the textarea was a
            rounded pill with the "+" and send buttons floating *outside* it. */}
        <div className="copilotComposer">
          <div className="copilotComposerMenuWrap" ref={composerMenuRef}>
            <button
              className="copilotAttachBtn"
              onClick={() => setComposerMenuOpen((o) => !o)}
              aria-label="Add — attach a file or run a tool"
              title="Attach a file or run a tool"
              aria-haspopup="menu"
              aria-expanded={composerMenuOpen}
            >
              <Icon name="plus" size={18} strokeWidth={2} />
            </button>
            {composerMenuOpen && (
              <div className="copilotComposerMenu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="copilotComposerMenuItem"
                  onClick={() => { setComposerMenuOpen(false); fileInputRef.current?.click(); }}
                  disabled={uploading}
                >
                  <Icon name="paperclip" size={15} strokeWidth={2} />
                  <span>Attach a file</span>
                </button>
                <div className="copilotComposerMenuDivider" />
                {TOOL_SHORTCUTS.map((t) => (
                  <button
                    key={t.label}
                    type="button"
                    role="menuitem"
                    className="copilotComposerMenuItem"
                    onClick={() => { setComposerMenuOpen(false); setOpenAction(t.actionType); }}
                    title={t.tip}
                  >
                    <Icon name={t.icon} size={15} strokeWidth={2} />
                    <span>{t.label}</span>
                  </button>
                ))}
                <div className="copilotComposerMenuDivider" />
                <div className="copilotComposerMenuHint" aria-hidden="true">
                  Type
                  <kbd>/</kbd>
                  for commands
                </div>
              </div>
            )}
          </div>
          <textarea
            ref={inputRef}
            className="copilotInput"
            placeholder={
              streaming
                ? (STEERING_ON
                    ? "Dawo is working — type to redirect it, or click ◼ to stop"
                    : "Dawo is replying — click ◼ to stop, or wait to send a follow-up")
                : currentSymbolForChat
                  ? `Ask about ${currentSymbolForChat} — 'Is it fairly valued?' or 'What's the risk?'`
                  : reviewAssistantContext
                    ? reviewPlaceholder(reviewAssistantContext)
                    : (rightView === "plan" || screen === "strategy") ? planPlaceholder(planAssistantContext) : PLACEHOLDERS[screen]
            }
            value={input}
            onChange={handleInputChange}
            onKeyDown={handleKeyDown}
            rows={1}
            // Lock input while a stream is in flight UNLESS steering is enabled
            // — then the composer stays usable so the user can redirect the
            // running analysis (A2). Without steering, locking avoids the
            // "typed a follow-up, Send was a Stop button" confusion.
            readOnly={streaming && !STEERING_ON}
            aria-disabled={streaming && !STEERING_ON}
            style={streaming && !STEERING_ON ? { opacity: 0.6, cursor: "not-allowed" } : undefined}
          />
          <button
            className="copilotSendBtn copilotSendIcon"
            onClick={streaming ? stopStreaming : handleSend}
            // Disable when: no streaming AND (empty input OR quota exhausted).
            // Stop button (during streaming) is always enabled so users can
            // always abort.
            disabled={
              !streaming &&
              (!input.trim() ||
                (isStarter && !!chatUsage && chatUsage.remaining === 0))
            }
            aria-label={streaming ? "Stop generating" : "Send"}
            title={
              streaming
                ? "Stop generating"
                : isStarter && chatUsage && chatUsage.remaining === 0
                  ? "Out of free messages — upgrade to Pro"
                  : "Send message"
            }
          >
            {streaming ? (
              // A bare filled-square glyph (the universal "stop" affordance) —
              // no "Stop" label. Inside the composer the button is unambiguous.
              <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor" aria-hidden="true">
                <rect x="2.5" y="2.5" width="9" height="9" rx="1.5" />
              </svg>
            ) : (
              <Icon name="enter" size={16} strokeWidth={2.5} />
            )}
          </button>
        </div>
      </div>

      {/* ── Usage counter (Starter only) ─────────────────────── */}
      {/* The depth toggle, the standalone "/" hint, and the persistent tool-
          shortcut pill row all moved into the "+" composer menu (2026-06-26).
          The compact boundary now lives here once instead of being repeated in
          every assistant answer; Starter usage shares the same quiet row. */}
      <div className="copilotInputMeta">
        <span style={{ color: "var(--muted)", fontSize: "0.66rem" }}>
          Research, not advice. You decide.
        </span>
        {isStarter && chatUsage && (
          <div className="copilotUsage">
            {chatUsage.remaining} of {chatUsage.limit} left{" "}
            <a href="/pricing" className="copilotUsageUpgrade">Upgrade</a>
          </div>
        )}
      </div>

      {/* ── Action Picker (one of: stress/whatif/forensics) ─── */}
      {openAction && (
        <div style={{ padding: "0 12px 8px" }}>
          <ActionPanel
            actionType={openAction}
            holdings={portfolioSymbols}
            onSubmit={(prompt) => { setInput(""); sendWithContext(prompt); }}
            onClose={() => setOpenAction(null)}
          />
        </div>
      )}
      </>
      )}
    </div>
  );
}
