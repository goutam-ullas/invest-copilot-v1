"use client";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { UnifiedMessage, ChatArtifact, ChatSession, ArtifactType, GreetingChip } from "@/lib/chat-types";
import { streamAnalysis, sendSteerMessage, listChatSessions, upsertChatSession, upsertChatMessages, getChatMessages, deleteChatSession as apiDeleteSession } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import { usePlan, type PlanStepStatus } from "@/components/chat/PlanContext";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import { fallbackMessageForContext } from "@/lib/chatFallback";
import type { DecisionAssistantContext } from "@/lib/advisorContext";
import type { ReviewAssistantContext } from "@/lib/reviewAssistantContext";
import { extractSuggestions, FIRST_RESPONSE_TIMEOUT_MS, matchesToolInvocation } from "@/lib/chatStreamUtils";

type ChatSendOptions = {
  hidden?: boolean;
  investigationId?: string;
  depth?: string;
  screen?: string;
  currentSymbol?: string;
  greeting?: boolean;
  documentContext?: string;
  decisionContext?: DecisionAssistantContext;
  reviewContext?: ReviewAssistantContext;
};

function genId() {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
}

// Phase 8.1 Day 5 — coarse classification of plan titles for PostHog
// telemetry. Tells us what KINDS of questions are triggering the
// agentic flow most often so we can tune the system prompt or chip set.
function classifyPlanTitle(title: string): string {
  const t = title.toLowerCase();
  if (t.includes("compare") || t.includes(" vs ") || t.includes(" vs.")) return "compare";
  if (t.includes("portfolio") || t.includes("rebalance") || t.includes("review")) return "portfolio";
  if (t.includes("deep dive") || /\b[A-Z]{2,5}\b/.test(title)) return "symbol_deep_dive";
  if (t.includes("etf") || t.includes("fund")) return "etf";
  if (t.includes("screen") || t.includes("find")) return "discovery";
  return "other";
}

/**
 * Phase 7.28 — normalize a backend `chat_messages` row into a client
 * UnifiedMessage. Extracted from the initial-hydration block so
 * `switchSession` can reuse it when backfilling messages from the
 * server. Matches the shape `upsertChatMessages` writes, so round-trips
 * are symmetric.
 */
function normalizeServerMessage(m: any): UnifiedMessage {
  const base: any = { id: m.id, ts: m.ts };
  if (m.type === "user") return { ...base, type: "user", content: m.content || "" };
  if (m.type === "assistant")
    return {
      ...base,
      type: "assistant",
      content: m.content || "",
      streaming: false,
      // P1.1 — rehydrate the per-answer evidence trail so the Sources panel
      // survives reload (backend returns it parsed under sources_json).
      sources: m.sources_json ?? null,
    };
  if (m.type === "tool_start")
    return { ...base, type: "tool_start", tool: m.tool || "", toolId: m.tool_id || "" };
  if (m.type === "tool_complete")
    return {
      ...base,
      type: "tool_complete",
      tool: m.tool || "",
      toolId: m.tool_id || "",
      result: m.result_json,
      summary: m.summary || "",
    };
  if (m.type === "tool_error")
    return {
      ...base,
      type: "tool_error",
      tool: m.tool || "",
      toolId: m.tool_id || "",
      error: m.content || "",
    };
  return { ...base, type: "user" as const, content: m.content || "" };
}

type ChatContextValue = {
  messages: UnifiedMessage[];
  sessions: ChatSession[];
  currentSessionId: string;
  /** Phase 7.28 — true while backfilling messages from the server
   *  on a session switch. UI can render a "Loading conversation…"
   *  placeholder instead of the silent empty panel. */
  sessionLoading: boolean;
  streaming: boolean;
  thinking: boolean;
  thinkingSlow: boolean;
  thinkingText: string;
  streamError: string | null;
  artifact: ChatArtifact | null;
  recentArtifacts: ChatArtifact[];
  vizPanelOpen: boolean;
  chatDrawerOpen: boolean;
  chatLimitReached: boolean;
  investigationId: string | null;
  sendMessage: (text: string, opts?: ChatSendOptions) => void;
  addLocalMessage: (role: "user" | "assistant", content: string) => void;
  /** Post the board greeting as a Today-style card (no network). */
  postGreeting: (g: { headline: string; view?: string; conviction?: string | null; chips?: GreetingChip[] }) => void;
  /** Drop the board greeting (+ trailing chips) IF the user never engaged — so
   *  leaving a symbol board reverts the chat to the new screen's EmptyState.
   *  Never touches a real conversation (any user message = engaged). */
  clearGreetingIfUnengaged: () => void;
  stopStreaming: () => void;
  steerMessage: (text: string) => void;
  retryLastMessage: () => void;
  setArtifact: (a: ChatArtifact | null) => void;
  toggleVizPanel: () => void;
  toggleChatDrawer: () => void;
  newSession: () => void;
  switchSession: (id: string) => void;
  deleteSession: (id: string) => void;
  removeArtifact: (key: string) => void;
  clearSuggestions: () => void;
  setInvestigationId: (id: string | null) => void;
  onFindingsUpdate: ((findings: any[]) => void) | null;
  setOnFindingsUpdate: (cb: ((findings: any[]) => void) | null) => void;
};

const ChatContext = createContext<ChatContextValue>(null!);

export function useChat() {
  return useContext(ChatContext);
}

const SESSIONS_KEY = "dawo_chat_sessions";
const MESSAGES_PREFIX = "dawo_chat_msgs_";

function loadSessions(): ChatSession[] {
  try {
    const raw = localStorage.getItem(SESSIONS_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch { return []; }
}
function saveSessions(sessions: ChatSession[]) {
  try { localStorage.setItem(SESSIONS_KEY, JSON.stringify(sessions)); } catch {}
}
function loadMessages(sessionId: string): UnifiedMessage[] {
  try {
    const raw = localStorage.getItem(MESSAGES_PREFIX + sessionId);
    if (!raw) return [];
    const items = JSON.parse(raw);
    // Remove streaming state from restored items
    return items.map((m: any) => m.type === "assistant" ? { ...m, streaming: false } : m);
  } catch { return []; }
}
function saveMessages(sessionId: string, messages: UnifiedMessage[]) {
  try {
    // Don't persist ephemeral openers — system, the per-symbol board greeting,
    // and suggestions are all regenerated live (the greeting on board open).
    // Persisting them replayed the LAST symbol's greeting on the next sign-in
    // (it was rehydrated from cache). Mirror the backend-sync filter exactly.
    const filtered = messages
      .filter((m) => m.type !== "system" && m.type !== "board_greeting" && m.type !== "suggestions" && m.type !== "deploy_intent")
      .map((m) => m.type === "assistant" ? { ...m, streaming: false } : m);
    localStorage.setItem(MESSAGES_PREFIX + sessionId, JSON.stringify(filtered));
  } catch {}
}

const DEMO_WELCOME = "Sample portfolio mode.\n\nAsk Dawo about the read, exposure, or tax-cost map.\n\nSign up free when you want the same analysis on your own holdings.";

// 2026-05-16 \u2014 one-shot migration. Strips legacy "Welcome! " prefix
// from any cached demo welcome message in localStorage. Runs once per
// app load (idempotent \u2014 a no-op once the flag is set). Outside React
// so it executes before any ChatProvider mount; this avoids the
// isDemoSession-init race where the first render persisted the stale
// content back to cache before the second render could migrate it.
const WELCOME_MIGRATION_KEY = "dawo_demo_welcome_v2_migrated";
function migrateLegacyDemoWelcome() {
  if (typeof window === "undefined") return;
  try {
    if (localStorage.getItem(WELCOME_MIGRATION_KEY) === "1") return;
    for (const k of Object.keys(localStorage)) {
      if (!k.startsWith(MESSAGES_PREFIX)) continue;
      try {
        const arr = JSON.parse(localStorage.getItem(k) || "[]");
        if (!Array.isArray(arr) || arr.length === 0) continue;
        const first = arr[0];
        if (
          first?.type === "assistant" &&
          typeof first.content === "string" &&
          first.content.startsWith("Welcome! ")
        ) {
          arr[0] = { ...first, content: first.content.slice("Welcome! ".length) };
          localStorage.setItem(k, JSON.stringify(arr));
        }
      } catch {}
    }
    localStorage.setItem(WELCOME_MIGRATION_KEY, "1");
  } catch {}
}
migrateLegacyDemoWelcome();

export function ChatProvider({ children }: { children: ReactNode }) {
  const { email: authEmail, isDemoSession, planTier } = useAuth();
  const { startPlan, advanceStep, autoFinalize } = usePlan();
  const { dispatch: panelDispatch } = usePanelCommand();
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string>("");
  const [messages, setMessages] = useState<UnifiedMessage[]>([]);
  // Phase 7.28 — true when a session switch fired a backend fetch and
  // the local cache was empty. Cleared when the fetch resolves.
  const [sessionLoading, setSessionLoading] = useState(false);
  // Phase 7.28 — race-protection counter. Incremented on every
  // switchSession call. An in-flight fetch checks its captured seq
  // against this ref when it resolves; if the user has clicked
  // another session since, the result is dropped.
  const switchSeqRef = useRef<number>(0);
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [thinkingSlow, setThinkingSlow] = useState(false);
  const [thinkingText, setThinkingText] = useState("");
  const [streamError, setStreamError] = useState<string | null>(null);
  const [chatLimitReached, setChatLimitReached] = useState(false);
  const lastUserMessageRef = useRef<string>("");
  const lastUserOptionsRef = useRef<ChatSendOptions | undefined>(undefined);
  const mountedRef = useRef(false);
  const thinkingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const firstAnswerTimerRef = useRef<number | null>(null);
  // autoAnalyzeDone removed — Analysis tab shows static tiles instead of auto-running LLM
  const [artifact, setArtifactRaw] = useState<ChatArtifact | null>(null);
  const [vizPanelOpen, setVizPanelOpen] = useState(false);
  const [chatDrawerOpen, setChatDrawerOpen] = useState(false);
  const [recentArtifacts, setRecentArtifacts] = useState<ChatArtifact[]>([]);
  const [investigationId, setInvestigationId] = useState<string | null>(null);
  const [onFindingsUpdateCb, setOnFindingsUpdateCb] = useState<((findings: any[]) => void) | null>(null);
  const abortRef = useRef<(() => void) | null>(null);
  // A2 — the running stream's nonce (from the 'stream_id' meta event); the
  // target for mid-stream steering. Null when no stream is in flight.
  const streamIdRef = useRef<string | null>(null);
  const textAccumRef = useRef("");
  const tokenRafRef = useRef<number | null>(null);

  // Initialize panels from localStorage
  useEffect(() => {
    const isMobile = window.innerWidth < 768;
    const explicitContentRoute = isMobile && !!window.location.hash && window.location.hash !== "#";
    const storedViz = localStorage.getItem("dawo_viz_panel");
    setVizPanelOpen(storedViz !== null ? storedViz === "1" : !isMobile);
    const storedChat = localStorage.getItem("dawo_chat_drawer");
    if (explicitContentRoute) {
      localStorage.setItem("dawo_chat_drawer", "0");
      setChatDrawerOpen(false);
    } else {
      setChatDrawerOpen(storedChat !== null ? storedChat === "1" : !isMobile);
    }
  }, []);

  const toggleVizPanel = useCallback(() => {
    setVizPanelOpen((prev) => { const n = !prev; localStorage.setItem("dawo_viz_panel", n ? "1" : "0"); return n; });
  }, []);
  const toggleChatDrawer = useCallback(() => {
    setChatDrawerOpen((prev) => { const n = !prev; localStorage.setItem("dawo_chat_drawer", n ? "1" : "0"); return n; });
  }, []);

  const setArtifact = useCallback((a: ChatArtifact | null) => {
    const enriched = a ? { ...a, refreshKey: Date.now() } : null;
    setArtifactRaw(enriched);
    if (enriched) {
      setRecentArtifacts((prev) => {
        const key = enriched.type + (enriched.symbol || "");
        const filtered = prev.filter((p) => (p.type + (p.symbol || "")) !== key);
        return [enriched, ...filtered].slice(0, 8);
      });
    }
  }, []);

  const removeArtifact = useCallback((key: string) => {
    setRecentArtifacts((prev) => prev.filter((p) => (p.type + (p.symbol || "")) !== key));
    if (artifact && (artifact.type + (artifact.symbol || "")) === key) {
      setArtifactRaw({ type: "portfolio_summary" as any });
    }
  }, [artifact]);

  // Initialize sessions
  useEffect(() => {
    const stored = loadSessions();
    if (stored.length > 0) {
      setSessions(stored);
      setCurrentSessionId(stored[0].id);
      const restored = loadMessages(stored[0].id);
      // Demo no longer shows a blocking welcome message — it shows the per-tab
      // empty state (heading + cards + chips), exactly like a signed-in session,
      // plus a slim sample banner (rendered in EmptyState). So migrate the
      // cached opening message: strip the legacy "Welcome! " prefix, and DROP a
      // leading DEMO_WELCOME (demo OR signed-in — a persisted demo welcome must
      // not hide the per-tab empty state).
      let migrated = restored;
      let changed = false;
      const first = restored[0];
      if (first && first.type === "assistant" && typeof first.content === "string" && first.content.startsWith("Welcome! ")) {
        migrated = restored.map((m, i) =>
          i === 0 && m.type === "assistant" && typeof m.content === "string"
            ? { ...m, content: m.content.slice("Welcome! ".length) }
            : m
        );
        changed = true;
      }
      const head = migrated[0];
      if (head && head.type === "assistant" && head.content === DEMO_WELCOME) {
        migrated = migrated.slice(1);
        changed = true;
      }
      setMessages(migrated);
      if (changed) {
        try { saveMessages(stored[0].id, migrated); } catch {}
      }
    } else {
      const id = genId();
      const initial: ChatSession = { id, title: "New conversation", lastMessage: "", updatedAt: Date.now() };
      setSessions([initial]);
      setCurrentSessionId(id);
      saveSessions([initial]);
      // No demo welcome seeding — demo shows the per-tab empty state + a slim
      // sample banner (EmptyState), same as a signed-in session.
    }
    mountedRef.current = true;
  }, [isDemoSession]);

  // Persist messages — only after mount completes to avoid overwriting on init
  useEffect(() => {
    if (mountedRef.current && currentSessionId && messages.length > 0) {
      saveMessages(currentSessionId, messages);
    }
  }, [messages, currentSessionId]);

  // ── Backend sync: debounced save to server ──────────────────────────
  const syncTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    // Demo / ln sessions are ephemeral — never persist their chat to the
    // backend (it accumulated hundreds of throwaway sessions indistinguishable
    // from real ones in the data). Demo chat still lives in localStorage for the
    // in-session experience; it just never hits chat_sessions/chat_messages.
    if (!mountedRef.current || !authEmail || isDemoSession || !currentSessionId || messages.length === 0) return;
    if (syncTimerRef.current) clearTimeout(syncTimerRef.current);
    syncTimerRef.current = setTimeout(() => {
      // Build the REAL messages first (filter ephemeral openers, strip streaming
      // state). The board greeting + suggestions are regenerated on board open —
      // never synced, like system. A session whose only content is an ephemeral
      // greeting (e.g. the user just *viewed* a symbol) is empty — we must NOT
      // create a backend session row for it, or it shows up in History as an
      // empty "New conversation" (that was the clutter).
      const toSync = messages
        .filter((m) => m.type !== "system" && m.type !== "suggestions" && m.type !== "board_greeting" && m.type !== "deploy_intent")
        .map((m) => {
          const base: any = { id: m.id, type: m.type, ts: m.ts };
          if ("content" in m) base.content = m.content;
          if ("tool" in m) base.tool = (m as any).tool;
          if ("toolId" in m) base.tool_id = (m as any).toolId;
          if ("result" in m) base.result_json = (m as any).result;
          // P1.1 — persist the assistant message's evidence trail (Sources panel).
          if ("sources" in m && (m as any).sources) base.sources_json = (m as any).sources;
          if ("summary" in m) base.summary = (m as any).summary;
          return base;
        });
      if (toSync.length === 0) return; // no real content yet → don't persist an empty session
      // Persist the session metadata + the real messages.
      const sess = sessions.find((s) => s.id === currentSessionId);
      if (sess) {
        upsertChatSession(currentSessionId, {
          title: sess.title,
          last_message: sess.lastMessage,
          updated_at: sess.updatedAt,
        }).catch((e) => console.warn("[chat-sync] session:", e.message));
      }
      upsertChatMessages(currentSessionId, toSync).catch((e) => console.warn("[chat-sync] messages:", e.message));
    }, 2000); // 2s debounce
    return () => { if (syncTimerRef.current) clearTimeout(syncTimerRef.current); };
  }, [messages, currentSessionId, authEmail, isDemoSession, sessions]);

  // ── Backend sync: hydrate from server on login ──────────────────────
  const hydratedRef = useRef(false);
  useEffect(() => {
    if (!authEmail || hydratedRef.current) return;
    hydratedRef.current = true;
    listChatSessions().then((res) => {
      if (!res?.ok || !res.sessions?.length) return;
      const localSessions = loadSessions();
      const localMap = new Map(localSessions.map((s) => [s.id, s]));
      const merged: ChatSession[] = [];
      const seen = new Set<string>();
      // Backend sessions win on conflict by updatedAt
      for (const remote of res.sessions) {
        const local = localMap.get(remote.id);
        const remoteTs = remote.updated_at ? new Date(remote.updated_at).getTime() : 0;
        if (local && local.updatedAt > remoteTs) {
          merged.push(local);
        } else {
          merged.push({
            id: remote.id,
            title: remote.title || "Conversation",
            lastMessage: remote.last_message || "",
            updatedAt: remoteTs || Date.now(),
          });
        }
        seen.add(remote.id);
      }
      // Add local-only sessions
      for (const local of localSessions) {
        if (!seen.has(local.id)) merged.push(local);
      }
      merged.sort((a, b) => b.updatedAt - a.updatedAt);
      setSessions(merged);
      saveSessions(merged);
      // If current session has no local messages, try loading from backend.
      // Phase 7.28 — shares the normalizeServerMessage helper with
      // switchSession so the two paths can't drift.
      if (currentSessionId && messages.length === 0) {
        getChatMessages(currentSessionId).then((msgRes) => {
          if (msgRes?.ok && msgRes.messages?.length) {
            const restored = msgRes.messages.map(normalizeServerMessage);
            setMessages(restored);
            saveMessages(currentSessionId, restored);
          }
        }).catch(() => {});
      }

      // Phase 7.28/Track D — opportunistic prefetch of the 4 most
      // recent sessions' messages. Warms localStorage so that when the
      // user clicks one of them, switchSession paints instantly from
      // cache and the backend fetch is basically a no-op sanity check.
      // Debounced so we don't spawn dozens of requests for power users
      // with long session lists.
      try {
        const topRecent = merged
          .filter((s) => s.id !== currentSessionId)
          .slice(0, 4);
        for (const s of topRecent) {
          const cached = loadMessages(s.id);
          if (cached.length > 0) continue;
          getChatMessages(s.id).then((msgRes) => {
            if (msgRes?.ok && Array.isArray(msgRes.messages) && msgRes.messages.length > 0) {
              const restored = msgRes.messages.map(normalizeServerMessage);
              saveMessages(s.id, restored);
            }
          }).catch(() => {});
        }
      } catch {
        // Prefetch is best-effort; never block login on it.
      }
    }).catch(() => {});
  }, [authEmail]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── Add a local message without triggering AI response ──────────────
  const addLocalMessage = useCallback((role: "user" | "assistant", content: string) => {
    setMessages((prev) => [...prev, role === "assistant"
      ? { id: genId(), type: "assistant" as const, content, streaming: false, ts: Date.now() }
      : { id: genId(), type: "user" as const, content, ts: Date.now() }
    ]);
  }, []);

  // Unified analyst workspace — post a templated, network-free analyst opener
  // (+ suggested-move chips) when a symbol board opens, so research starts
  // mid-conversation instead of cold. The caller (SymbolPage) de-dups per
  // (symbol, session).
  const postGreeting = useCallback((g: { headline: string; view?: string; conviction?: string | null; chips?: GreetingChip[] }) => {
    if (!g?.headline?.trim()) return;
    setMessages((prev) => {
      // Replace any prior greeting/loose chips so switching symbols doesn't stack
      // greeting cards; the user's real Q&A stays.
      const base: UnifiedMessage[] = prev.filter((m) => m.type !== "suggestions" && m.type !== "board_greeting");
      base.push({
        id: genId(),
        type: "board_greeting",
        headline: g.headline,
        view: g.view,
        conviction: g.conviction ?? null,
        items: g.chips ?? [],
        ts: Date.now(),
      });
      return base;
    });
  }, []);

  const clearGreetingIfUnengaged = useCallback(() => {
    setMessages((prev) => {
      // Any user turn means the conversation is real — never clear it.
      if (prev.some((m) => m.type === "user")) return prev;
      if (!prev.some((m) => m.type === "board_greeting")) return prev;
      // Drop the greeting + its chips so the panel falls back to the new
      // screen's EmptyState (which only renders when messages.length === 0).
      return prev.filter((m) => m.type !== "board_greeting" && m.type !== "suggestions");
    });
  }, []);

  // ── Send message via agentic stream ─────────────────────────────────
  const sendMessage = useCallback(
    (text: string, opts?: ChatSendOptions) => {
      if (!text.trim() || streaming) return;
      const effectiveInvId = opts?.investigationId ?? investigationId;

      // Add user message (unless hidden — for auto-analyze)
      if (!opts?.hidden) {
        setMessages((prev) => [...prev, {
          id: genId(), type: "user", content: text.trim(), ts: Date.now(),
        }]);
      }

      // Auto-open tax summary card when user asks about tax topics
      const lc = text.trim().toLowerCase();
      if (/\b(tax|harvest|capital gains|wash sale|unrealized gain|realized gain|cost basis|holding period)\b/.test(lc)) {
        setArtifact({ type: "tax_summary" });
      }

      // Clear old suggestions and errors
      setMessages((prev) => prev.filter((m) => m.type !== "suggestions"));
      setStreamError(null);

      setStreaming(true);
      setThinking(true);
      // A2 — clear any prior stream's nonce so a steer can't target a dead
      // stream during the window before this stream's stream_id meta arrives.
      streamIdRef.current = null;
      setThinkingSlow(false);
      setThinkingText("");
      lastUserMessageRef.current = text.trim();
      lastUserOptionsRef.current = opts;
      if (thinkingTimerRef.current) clearTimeout(thinkingTimerRef.current);
      // 8s was too long — if the first token doesn't arrive within
      // ~3s the user starts wondering whether the request died. Flip
      // to "Working on it..." earlier so they see we're alive.
      thinkingTimerRef.current = setTimeout(() => setThinkingSlow(true), 3000);
      textAccumRef.current = "";
      let assistantMsgId: string | null = null;
      let responseStarted = false;
      let requestSettled = false;
      let abortCurrent: () => void = () => {};
      if (firstAnswerTimerRef.current) clearTimeout(firstAnswerTimerRef.current);
      const firstAnswerTimer = window.setTimeout(() => {
        if (requestSettled || responseStarted) return;
        requestSettled = true;
        firstAnswerTimerRef.current = null;
        abortCurrent();
        setStreaming(false);
        setThinking(false);
        setThinkingSlow(false);
        streamIdRef.current = null;
        if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
        setStreamError("analysis_timeout");
        setMessages((prev) => [
          ...prev.filter((m) => !(m.type === "assistant" && m.streaming) && m.type !== "system"),
          { id: genId(), type: "assistant" as const, content: fallbackMessageForContext(opts), streaming: false, ts: Date.now() },
          { id: genId(), type: "suggestions" as const, items: ["Retry deeper analysis"], ts: Date.now() },
        ]);
        trackEvent("analyst_fallback_shown", { reason: "first_answer_timeout", screen: opts?.screen || "unknown" });
      }, FIRST_RESPONSE_TIMEOUT_MS);
      firstAnswerTimerRef.current = firstAnswerTimer;
      const markResponseActivity = (hideThinking = true) => {
        responseStarted = true;
        window.clearTimeout(firstAnswerTimer);
        if (firstAnswerTimerRef.current === firstAnswerTimer) firstAnswerTimerRef.current = null;
        if (hideThinking) setThinking(false);
        if (hideThinking && thinkingTimerRef.current) {
          clearTimeout(thinkingTimerRef.current);
          thinkingTimerRef.current = null;
        }
      };

      const history = messages
        .filter((m) => m.type === "user" || (m.type === "assistant" && !m.streaming))
        .slice(-10)
        .map((m) => ({ role: m.type === "user" ? "user" : "assistant", content: (m as any).content || "" }));

      const abort = streamAnalysis(
        text.trim(),
        currentSessionId,
        // onToolStart
        (tool, id) => {
          markResponseActivity();
          // Flush accumulated text before tool card
          if (textAccumRef.current.trim()) {
            const { cleanText, suggestions } = extractSuggestions(textAccumRef.current);
            setMessages((prev) => {
              const next = prev.filter((m) => !(m.type === "assistant" && m.streaming));
              if (cleanText) next.push({ id: genId(), type: "assistant", content: cleanText, streaming: false, ts: Date.now() });
              if (suggestions.length > 0) next.push({ id: genId(), type: "suggestions", items: suggestions, ts: Date.now() });
              return next;
            });
            textAccumRef.current = "";
            assistantMsgId = null;
          }
          setMessages((prev) => [...prev, { id: genId(), type: "tool_start", tool, toolId: id, ts: Date.now() }]);
        },
        // onToolComplete
        (tool, id, result, summary) => {
          markResponseActivity();
          // Phase 8.1 — structural agentic tools drive PlanContext side
          // effects. Frontend renders dedicated cards (PlanCard /
          // SynthesisCard) for the visible ones; update_plan_step is
          // invisible (just advances the existing plan card's progress).
          try {
            // Path C extension (2026-05-18) — propose_plan / update_plan_step
            // / finalize_analysis are Advisor-only tools (backend gates the
            // dispatcher in advisor.py). Defense-in-depth: also drop the
            // PlanContext side-effects here so a stray backend payload can't
            // open the plan tracker for non-Advisor users.
            const isAdvisor = planTier === "advisor";
            if (tool === "propose_plan" && result && isAdvisor) {
              const r = result as { title?: string; steps?: string[] };
              if (Array.isArray(r.steps) && r.steps.length > 0) {
                startPlan({
                  messageId: id || "",
                  title: r.title || "Analysis plan",
                  steps: r.steps,
                });
                trackEvent("agentic_plan_emitted", {
                  step_count: r.steps.length,
                  title_class: classifyPlanTitle(r.title || ""),
                });
              }
            } else if (tool === "update_plan_step" && result && isAdvisor) {
              const r = result as { index?: number; status?: string; note?: string };
              if (
                typeof r.index === "number" &&
                (r.status === "running" || r.status === "done" || r.status === "skipped")
              ) {
                advanceStep({
                  index: r.index,
                  status: r.status as PlanStepStatus,
                  note: r.note,
                });
                trackEvent("agentic_plan_step_advanced", {
                  step_index: r.index,
                  status: r.status,
                });
              }
            } else if (tool === "finalize_analysis" && result && isAdvisor) {
              const r = result as { action_items?: string[]; continuation_questions?: string[] };
              trackEvent("agentic_synthesis_emitted", {
                action_item_count: Array.isArray(r.action_items) ? r.action_items.length : 0,
                has_continuation: Array.isArray(r.continuation_questions) && r.continuation_questions.length > 0,
              });
            } else if (tool === "ask_user" && result) {
              const r = result as { suggested_replies?: string[] };
              trackEvent("agentic_ask_user", {
                mode: Array.isArray(r.suggested_replies) && r.suggested_replies.length > 0
                  ? "multiple_choice"
                  : "open",
                option_count: Array.isArray(r.suggested_replies) ? r.suggested_replies.length : 0,
              });
            } else if (tool === "compare_symbols" && result) {
              const r = result as { symbols?: string[]; dimensions?: string[] };
              trackEvent("agentic_compare_fanout", {
                symbol_count: Array.isArray(r.symbols) ? r.symbols.length : 0,
                dimension_count: Array.isArray(r.dimensions) ? r.dimensions.length : 0,
              });
            }
          } catch {
            // Defensive — never break the stream on a malformed
            // structural-tool payload. The card just won't update.
          }
          setMessages((prev) => prev.map((m) =>
            matchesToolInvocation(m, tool, id)
              ? { id: m.id, type: "tool_complete" as const, tool, toolId: id, result, summary, ts: Date.now() }
              : m
          ));

          // Canvas bridge — push tool results as interactive canvas panels.
          // Structural tools (plan, finalize) don't produce canvas panels.
          // Navigation-only tools still navigate instead of pushing.
          const _CANVAS_TOOLS = new Set([
            "stress_test", "monte_carlo_simulation", "historical_scenario_replay",
            "compare_symbols", "natural_language_screen", "portfolio_summary",
            "concentration_analysis", "forensic_check", "factor_attribution",
            "peer_comparison", "valuation_deep_dive", "get_la_verdict",
            "portfolio_what_if", "position_sizing", "get_opportunities",
            "estimate_momentum", "earnings_prediction", "filing_evidence",
          ]);
          const _PANEL_TITLES: Record<string, string> = {
            stress_test: "Stress Test",
            monte_carlo_simulation: "Monte Carlo Simulation",
            historical_scenario_replay: "Historical Replay",
            compare_symbols: "Symbol Comparison",
            natural_language_screen: "Screener Results",
            portfolio_summary: "Portfolio Overview",
            concentration_analysis: "Concentration Analysis",
            forensic_check: "Forensic Quality Check",
            factor_attribution: "Factor Attribution",
            peer_comparison: "Peer Comparison",
            valuation_deep_dive: "Valuation Deep Dive",
            get_la_verdict: "Analyst Verdict",
            portfolio_what_if: "What-If Analysis",
            position_sizing: "Position Sizing",
            get_opportunities: "Opportunities",
            estimate_momentum: "Momentum Estimate",
            earnings_prediction: "Earnings Prediction",
            filing_evidence: "Filing Evidence",
          };
          try {
            if (_CANVAS_TOOLS.has(tool)) {
              const sym = (result as any)?.symbol;
              panelDispatch({
                action: "push_panel",
                panel: {
                  id: id || `${tool}_${Date.now()}`,
                  type: tool,
                  tool,
                  data: result,
                  symbol: sym ? String(sym).toUpperCase() : undefined,
                  title: _PANEL_TITLES[tool] || tool.replace(/_/g, " "),
                },
              });
            } else if (tool === "sector_lens") {
              panelDispatch({ action: "navigate", screen: "opportunities", section: "sectors" });
            }
          } catch { /* never break stream for panel commands */ }
        },
        // onToolError
        (tool, id, error) => {
          markResponseActivity();
          setMessages((prev) => prev.map((m) =>
            matchesToolInvocation(m, tool, id)
              ? { id: m.id, type: "tool_error" as const, tool, toolId: id, error, ts: Date.now() }
              : m
          ));
        },
        // onToken — accumulate in ref, flush to state via rAF for smooth streaming
        (token) => {
          if (requestSettled) return;
          markResponseActivity();
          textAccumRef.current += token;
          // Create assistant message on first token (synchronous to avoid flicker)
          if (!assistantMsgId) {
            assistantMsgId = genId();
            const newId = assistantMsgId;
            setMessages((prev) => {
              const filtered = prev.filter((m) => m.type !== "system");
              return [...filtered, { id: newId, type: "assistant" as const, content: textAccumRef.current, streaming: true, ts: Date.now() }];
            });
          }
          // Throttle content updates to animation frames for smooth streaming
          if (!tokenRafRef.current) {
            tokenRafRef.current = requestAnimationFrame(() => {
              tokenRafRef.current = null;
              const currentText = textAccumRef.current;
              setMessages((prev) =>
                prev.map((m) => m.id === assistantMsgId ? { ...m, content: currentText } : m)
              );
            });
          }
        },
        // onDone
        () => {
          if (requestSettled) return;
          requestSettled = true;
          window.clearTimeout(firstAnswerTimer);
          firstAnswerTimerRef.current = null;
          setStreaming(false);
          setThinking(false);
          streamIdRef.current = null;  // A2 — stream done; no steer target
          // 2026-05-15 — safety net for the case where the LLM ran
          // analytical tools but forgot to call update_plan_step (or
          // finalize_analysis). Mark any remaining pending steps as
          // done so the plan card doesn't appear "stuck" at 0/N.
          // No-op when no plan is active or all steps are already done.
          autoFinalize();
          // Cancel any pending rAF — we'll do a final flush below
          if (tokenRafRef.current) { cancelAnimationFrame(tokenRafRef.current); tokenRafRef.current = null; }
          // Keep thinkingText visible (collapsed) — cleared on next sendMessage
          if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
          if (textAccumRef.current.trim()) {
            const { cleanText, suggestions } = extractSuggestions(textAccumRef.current);
            setMessages((prev) => {
              const next = prev.map((m) =>
                m.type === "assistant" && m.streaming ? { ...m, content: cleanText, streaming: false } : m
              );
              if (suggestions.length > 0) next.push({ id: genId(), type: "suggestions" as const, items: suggestions, ts: Date.now() });
              return next;
            });
          } else {
            setMessages((prev) => [
              ...prev.filter((m) => !(m.type === "assistant" && m.streaming) && m.type !== "system"),
              { id: genId(), type: "assistant" as const, content: fallbackMessageForContext(opts), streaming: false, ts: Date.now() },
              { id: genId(), type: "suggestions" as const, items: ["Retry deeper analysis"], ts: Date.now() },
            ]);
            trackEvent("analyst_fallback_shown", { reason: "empty_stream", screen: opts?.screen || "unknown" });
          }
          textAccumRef.current = "";
          assistantMsgId = null;
          // Update session title
          setSessions((prev) => {
            const updated = prev.map((s) =>
              s.id === currentSessionId ? { ...s, title: text.trim().slice(0, 50), updatedAt: Date.now() } : s
            );
            saveSessions(updated);
            return updated;
          });
        },
        // onError
        (err) => {
          if (requestSettled) return;
          requestSettled = true;
          window.clearTimeout(firstAnswerTimer);
          firstAnswerTimerRef.current = null;
          setStreaming(false);
          setThinking(false);
          streamIdRef.current = null;  // A2 — stream ended; no steer target
          if (tokenRafRef.current) { cancelAnimationFrame(tokenRafRef.current); tokenRafRef.current = null; }
          if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
          setStreamError(err);
          const isUpgradeRequired = err.includes("__UPGRADE_REQUIRED__");
          if (isUpgradeRequired) setChatLimitReached(true);
          const isOverloaded = err.includes("529") || err.includes("overloaded");
          const partial = textAccumRef.current.trim();
          setMessages((prev) => {
            const base = prev
              .filter((m) => m.type !== "system" && !(m.type === "assistant" && m.streaming))
              .concat(partial ? [{ id: genId(), type: "assistant" as const, content: `${partial}\n\n_I couldn't complete the remaining checks._`, streaming: false, ts: Date.now() }] : []);
            const content = isUpgradeRequired
              ? "You've used your 3 free messages today. Upgrade to Pro for unlimited conversations, or come back tomorrow."
              : isOverloaded
                ? "Dawo is temporarily overloaded. The current workspace data is still available; retry the deeper analysis in a few seconds."
                : fallbackMessageForContext(opts);
            if (!partial || isUpgradeRequired) base.push({ id: genId(), type: "assistant" as const, content, streaming: false, ts: Date.now() });
            if (!isUpgradeRequired) base.push({ id: genId(), type: "suggestions" as const, items: ["Retry deeper analysis"], ts: Date.now() });
            return base;
          });
          trackEvent("analyst_fallback_shown", { reason: isOverloaded ? "overloaded" : "stream_error", screen: opts?.screen || "unknown" });
          textAccumRef.current = "";
          assistantMsgId = null;
        },
        history,
        effectiveInvId,
        onFindingsUpdateCb || undefined,
        // onThinking — accumulate extended thinking text from Claude
        (text: string) => {
          markResponseActivity(false);
          setThinkingText((prev) => prev + text);
        },
        opts?.depth,
        undefined, // accountId — auto-read from localStorage inside streamAnalysis
        opts?.screen || opts?.currentSymbol || opts?.greeting || opts?.documentContext || opts?.decisionContext || opts?.reviewContext
          ? {
              screen: opts?.screen,
              currentSymbol: opts?.currentSymbol,
              greeting: opts?.greeting,
              documentContext: opts?.documentContext,
              decisionContext: opts?.decisionContext,
              reviewContext: opts?.reviewContext,
            }
          : undefined,
        // onSources — attach the verdict-backed evidence trail to the current
        // assistant message. Emitted after the text, before done; onDone's
        // {...m} spread preserves it through finalization.
        (payload: any) => {
          const targetId = assistantMsgId;
          if (!targetId) return;
          setMessages((prev) => prev.map((m) =>
            m.id === targetId && m.type === "assistant" ? ({ ...m, sources: payload } as any) : m
          ));
        },
        // onMeta (A1/A2) — capture the stream nonce so the composer can target
        // a steering redirect at this exact run. steer_ack/agent_step are
        // currently no-ops on the client (the steered row renders optimistically).
        (event: any) => {
          if (event?.type === "stream_id" && event.id) {
            markResponseActivity(false);
            streamIdRef.current = String(event.id);
          }
        },
      );
      abortCurrent = abort;
      abortRef.current = () => {
        requestSettled = true;
        window.clearTimeout(firstAnswerTimer);
        firstAnswerTimerRef.current = null;
        abort();
      };
    },
    [streaming, currentSessionId, messages, investigationId, onFindingsUpdateCb],
  );

  // A2 — soft-steer a running analysis. Appends the redirect as a user row
  // (rendered like a normal turn) and queues it server-side targeting the
  // in-flight stream; the loop folds it in at the next iteration. No-op unless
  // a stream is actually running and we have its nonce.
  const steerMessage = useCallback((text: string) => {
    const t = (text || "").trim();
    if (!t || !streaming || !streamIdRef.current) return;
    setMessages((prev) => [...prev, { id: genId(), type: "user", content: t, ts: Date.now() }]);
    void sendSteerMessage(streamIdRef.current, t).catch(() => {});
  }, [streaming]);

  const stopStreaming = useCallback(() => {
    abortRef.current?.();
    if (firstAnswerTimerRef.current) { clearTimeout(firstAnswerTimerRef.current); firstAnswerTimerRef.current = null; }
    streamIdRef.current = null;
    setStreaming(false);
    setThinking(false);
    if (tokenRafRef.current) { cancelAnimationFrame(tokenRafRef.current); tokenRafRef.current = null; }
    if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
    // Mark the in-flight assistant message as interrupted so the
    // user sees the reply was cut short (was silently flipping
    // streaming → false, which looked indistinguishable from a
    // normal completion).
    if (textAccumRef.current.trim()) {
      const { cleanText } = extractSuggestions(textAccumRef.current);
      setMessages((prev) => prev.map((m) =>
        m.type === "assistant" && m.streaming
          ? { ...m, content: cleanText + "\n\n_— stopped by user_", streaming: false }
          : m
      ));
    } else {
      // No partial text yet — drop the empty assistant placeholder
      // and add a system message so the chat shows the abort.
      setMessages((prev) => {
        const cleared = prev.filter((m) => !(m.type === "assistant" && m.streaming));
        return [...cleared, { id: genId(), type: "assistant" as const, content: "_Stopped before any response was generated._", streaming: false, ts: Date.now() }];
      });
    }
    textAccumRef.current = "";
  }, []);

  const retryLastMessage = useCallback(() => {
    if (lastUserMessageRef.current) {
      setStreamError(null);
      sendMessage(lastUserMessageRef.current, lastUserOptionsRef.current);
    }
  }, [sendMessage]);

  const clearSuggestions = useCallback(() => {
    setMessages((prev) => prev.filter((m) => m.type !== "suggestions"));
  }, []);

  const newSession = useCallback(() => {
    const id = genId();
    const session: ChatSession = { id, title: "New conversation", lastMessage: "", updatedAt: Date.now() };
    setSessions((prev) => { const u = [session, ...prev]; saveSessions(u); return u; });
    setCurrentSessionId(id);
    setMessages([]);
    // Fresh session
    setArtifactRaw({ type: "portfolio_summary" });
  }, []);

  const switchSession = useCallback((id: string) => {
    // Phase 7.28 — fetch-on-switch with optimistic paint.
    //
    // Before: this only read from localStorage, which returned [] on any
    // device / browser / post-demo-cleanup where the cache was empty.
    // Sessions would show their titles (pulled once via listChatSessions)
    // but their bodies were silently blank — the "my chat history is
    // gone" bug.
    //
    // Now: paint whatever's in localStorage instantly (so users with
    // warm cache see zero flicker), then hit /advisor/chat/sessions/
    // {id}/messages in the background. When the fetch lands (and the
    // user hasn't switched to ANOTHER session in the meantime), replace
    // state with the server's copy and warm the local cache.
    setCurrentSessionId(id);
    const cached = loadMessages(id);
    setMessages(cached);
    // Increment race counter so any in-flight fetch for a PRIOR session
    // is abandoned when it resolves.
    const seq = ++switchSeqRef.current;
    // Only show "Loading…" when there was no local cache to paint —
    // keeps the UI quiet on warm switches.
    setSessionLoading(cached.length === 0);
    if (!authEmail) {
      // Unauthenticated (demo) sessions live entirely in localStorage.
      setSessionLoading(false);
      return;
    }
    getChatMessages(id)
      .then((res) => {
        // User switched to a different session while we were fetching.
        if (seq !== switchSeqRef.current) return;
        if (res?.ok && Array.isArray(res.messages) && res.messages.length > 0) {
          const restored = res.messages.map(normalizeServerMessage);
          setMessages(restored);
          saveMessages(id, restored);
        }
      })
      .catch((e) => {
        // Network blip / auth expired — don't clobber whatever local
        // cache gave us. Logging only.
        console.warn("[chat-switch] fetch failed:", (e && e.message) || e);
      })
      .finally(() => {
        if (seq === switchSeqRef.current) setSessionLoading(false);
      });
  }, [authEmail]);

  const deleteSession = useCallback((id: string) => {
    try { localStorage.removeItem(MESSAGES_PREFIX + id); } catch {}
    if (authEmail) apiDeleteSession(id).catch(() => {});
    setSessions((prev) => {
      const updated = prev.filter((s) => s.id !== id);
      if (updated.length === 0) {
        const freshId = genId();
        const fresh: ChatSession = { id: freshId, title: "New conversation", lastMessage: "", updatedAt: Date.now() };
        saveSessions([fresh]);
        setCurrentSessionId(freshId);
        setMessages([]);
        // Fresh session
        return [fresh];
      }
      saveSessions(updated);
      if (id === currentSessionId) {
        setCurrentSessionId(updated[0].id);
        setMessages(loadMessages(updated[0].id));
      }
      return updated;
    });
  }, [currentSessionId]);

  return (
    <ChatContext.Provider
      value={{
        messages, sessions, currentSessionId, sessionLoading, streaming, thinking, thinkingSlow, thinkingText, streamError,
        chatLimitReached, artifact, recentArtifacts, vizPanelOpen, chatDrawerOpen, investigationId,
        sendMessage, steerMessage, addLocalMessage, postGreeting, clearGreetingIfUnengaged, stopStreaming, retryLastMessage, setArtifact, toggleVizPanel, toggleChatDrawer,
        newSession, switchSession, deleteSession, removeArtifact,
        clearSuggestions, setInvestigationId,
        onFindingsUpdate: onFindingsUpdateCb,
        setOnFindingsUpdate: setOnFindingsUpdateCb,
      }}
    >
      {children}
    </ChatContext.Provider>
  );
}
