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
import type { UnifiedMessage, ChatArtifact, ChatSession } from "@/lib/chat-types";
import { streamAnalysis, listChatSessions, upsertChatSession, upsertChatMessages, getChatMessages, deleteChatSession as apiDeleteSession } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";

function genId() {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
}

// ── Parse [SUGGEST: ...] markers from text ───────────────────────────────
function extractSuggestions(text: string): { cleanText: string; suggestions: string[] } {
  const suggestions: string[] = [];
  const cleanText = text.replace(/\[SUGGEST:\s*([^\]]+)\]/g, (_, q) => {
    suggestions.push(q.trim());
    return "";
  }).trim();
  return { cleanText, suggestions };
}

type ChatContextValue = {
  messages: UnifiedMessage[];
  sessions: ChatSession[];
  currentSessionId: string;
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
  sendMessage: (text: string, opts?: { hidden?: boolean; investigationId?: string; depth?: string }) => void;
  addLocalMessage: (role: "user" | "assistant", content: string) => void;
  stopStreaming: () => void;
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
    // Don't save system messages
    const filtered = messages
      .filter((m) => m.type !== "system")
      .map((m) => m.type === "assistant" ? { ...m, streaming: false } : m);
    localStorage.setItem(MESSAGES_PREFIX + sessionId, JSON.stringify(filtered));
  } catch {}
}

const DEMO_WELCOME = "Welcome! You\u2019re exploring a sample 8-stock tech-heavy portfolio.\n\nTry asking me anything \u2014 tap a suggestion below or type your own question.\n\nWhen you\u2019re ready, sign up free to import your own holdings.";

export function ChatProvider({ children }: { children: ReactNode }) {
  const { email: authEmail, isDemoSession } = useAuth();
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string>("");
  const [messages, setMessages] = useState<UnifiedMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [thinkingSlow, setThinkingSlow] = useState(false);
  const [thinkingText, setThinkingText] = useState("");
  const [streamError, setStreamError] = useState<string | null>(null);
  const [chatLimitReached, setChatLimitReached] = useState(false);
  const lastUserMessageRef = useRef<string>("");
  const mountedRef = useRef(false);
  const thinkingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // autoAnalyzeDone removed — Analysis tab shows static tiles instead of auto-running LLM
  const [artifact, setArtifactRaw] = useState<ChatArtifact | null>(null);
  const [vizPanelOpen, setVizPanelOpen] = useState(false);
  const [chatDrawerOpen, setChatDrawerOpen] = useState(false);
  const [recentArtifacts, setRecentArtifacts] = useState<ChatArtifact[]>([]);
  const [investigationId, setInvestigationId] = useState<string | null>(null);
  const [onFindingsUpdateCb, setOnFindingsUpdateCb] = useState<((findings: any[]) => void) | null>(null);
  const abortRef = useRef<(() => void) | null>(null);
  const textAccumRef = useRef("");
  const tokenRafRef = useRef<number | null>(null);

  // Initialize panels from localStorage
  useEffect(() => {
    const isMobile = window.innerWidth < 768;
    const storedViz = localStorage.getItem("dawo_viz_panel");
    setVizPanelOpen(storedViz !== null ? storedViz === "1" : !isMobile);
    const storedChat = localStorage.getItem("dawo_chat_drawer");
    setChatDrawerOpen(storedChat !== null ? storedChat === "1" : !isMobile);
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
      // For demo sessions: if the restored messages are empty, seed the welcome message
      if (isDemoSession && restored.length === 0) {
        const welcomeMsg: UnifiedMessage = { id: genId(), type: "assistant", content: DEMO_WELCOME, streaming: false, ts: Date.now() };
        setMessages([welcomeMsg]);
        saveMessages(stored[0].id, [welcomeMsg]);
      } else {
        setMessages(restored);
      }
    } else {
      const id = genId();
      const initial: ChatSession = { id, title: "New conversation", lastMessage: "", updatedAt: Date.now() };
      setSessions([initial]);
      setCurrentSessionId(id);
      saveSessions([initial]);
      // Seed demo welcome message into the fresh session
      if (isDemoSession) {
        const welcomeMsg: UnifiedMessage = { id: genId(), type: "assistant", content: DEMO_WELCOME, streaming: false, ts: Date.now() };
        setMessages([welcomeMsg]);
        saveMessages(id, [welcomeMsg]);
      }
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
    if (!mountedRef.current || !authEmail || !currentSessionId || messages.length === 0) return;
    if (syncTimerRef.current) clearTimeout(syncTimerRef.current);
    syncTimerRef.current = setTimeout(() => {
      // Find current session metadata
      const sess = sessions.find((s) => s.id === currentSessionId);
      if (sess) {
        upsertChatSession(currentSessionId, {
          title: sess.title,
          last_message: sess.lastMessage,
          updated_at: sess.updatedAt,
        }).catch((e) => console.warn("[chat-sync] session:", e.message));
      }
      // Sync messages (filter system messages, strip streaming state)
      const toSync = messages
        .filter((m) => m.type !== "system" && m.type !== "suggestions")
        .map((m) => {
          const base: any = { id: m.id, type: m.type, ts: m.ts };
          if ("content" in m) base.content = m.content;
          if ("tool" in m) base.tool = (m as any).tool;
          if ("toolId" in m) base.tool_id = (m as any).toolId;
          if ("result" in m) base.result_json = (m as any).result;
          if ("summary" in m) base.summary = (m as any).summary;
          return base;
        });
      if (toSync.length > 0) {
        upsertChatMessages(currentSessionId, toSync).catch((e) => console.warn("[chat-sync] messages:", e.message));
      }
    }, 2000); // 2s debounce
    return () => { if (syncTimerRef.current) clearTimeout(syncTimerRef.current); };
  }, [messages, currentSessionId, authEmail, sessions]);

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
      // If current session has no local messages, try loading from backend
      if (currentSessionId && messages.length === 0) {
        getChatMessages(currentSessionId).then((msgRes) => {
          if (msgRes?.ok && msgRes.messages?.length) {
            const restored: UnifiedMessage[] = msgRes.messages.map((m: any) => {
              if (m.type === "user") return { id: m.id, type: "user", content: m.content || "", ts: m.ts };
              if (m.type === "assistant") return { id: m.id, type: "assistant", content: m.content || "", streaming: false, ts: m.ts };
              if (m.type === "tool_start") return { id: m.id, type: "tool_start", tool: m.tool || "", toolId: m.tool_id || "", ts: m.ts };
              if (m.type === "tool_complete") return { id: m.id, type: "tool_complete", tool: m.tool || "", toolId: m.tool_id || "", result: m.result_json, summary: m.summary || "", ts: m.ts };
              if (m.type === "tool_error") return { id: m.id, type: "tool_error", tool: m.tool || "", toolId: m.tool_id || "", error: m.content || "", ts: m.ts };
              return { id: m.id, type: "user" as const, content: m.content || "", ts: m.ts };
            });
            setMessages(restored);
            saveMessages(currentSessionId, restored);
          }
        }).catch(() => {});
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

  // ── Send message via agentic stream ─────────────────────────────────
  const sendMessage = useCallback(
    (text: string, opts?: { hidden?: boolean; investigationId?: string; depth?: string }) => {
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
      setThinkingSlow(false);
      setThinkingText("");
      lastUserMessageRef.current = text.trim();
      if (thinkingTimerRef.current) clearTimeout(thinkingTimerRef.current);
      thinkingTimerRef.current = setTimeout(() => setThinkingSlow(true), 8000);
      textAccumRef.current = "";
      let assistantMsgId: string | null = null;

      const history = messages
        .filter((m) => m.type === "user" || (m.type === "assistant" && !m.streaming))
        .slice(-10)
        .map((m) => ({ role: m.type === "user" ? "user" : "assistant", content: (m as any).content || "" }));

      const abort = streamAnalysis(
        text.trim(),
        currentSessionId,
        // onToolStart
        (tool, id) => {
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
          setMessages((prev) => prev.map((m) =>
            m.type === "tool_start" && (m as any).tool === tool
              ? { id: m.id, type: "tool_complete" as const, tool, toolId: id, result, summary, ts: Date.now() }
              : m
          ));
        },
        // onToolError
        (tool, id, error) => {
          setMessages((prev) => prev.map((m) =>
            m.type === "tool_start" && (m as any).tool === tool
              ? { id: m.id, type: "tool_error" as const, tool, toolId: id, error, ts: Date.now() }
              : m
          ));
        },
        // onToken — accumulate in ref, flush to state via rAF for smooth streaming
        (token) => {
          setThinking(false);
          if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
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
          setStreaming(false);
          setThinking(false);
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
          setStreaming(false);
          setThinking(false);
          if (tokenRafRef.current) { cancelAnimationFrame(tokenRafRef.current); tokenRafRef.current = null; }
          if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
          setStreamError(err);
          const isUpgradeRequired = err.includes("__UPGRADE_REQUIRED__");
          if (isUpgradeRequired) setChatLimitReached(true);
          const isOverloaded = err.includes("529") || err.includes("overloaded");
          setMessages((prev) => [
            ...prev.filter((m) => m.type !== "system"),
            { id: genId(), type: "assistant" as const, content: isUpgradeRequired
              ? "You've used your 3 free messages today. Upgrade to Pro for unlimited conversations, or come back tomorrow."
              : isOverloaded
              ? "Dawo's AI is temporarily overloaded. Try again in a few seconds."
              : `Analysis encountered an issue: ${err}`, streaming: false, ts: Date.now() },
            ...(isUpgradeRequired ? [] : [{ id: genId(), type: "suggestions" as const, items: ["Try again"], ts: Date.now() }]),
          ]);
          textAccumRef.current = "";
          assistantMsgId = null;
        },
        history,
        effectiveInvId,
        onFindingsUpdateCb || undefined,
        // onThinking — accumulate extended thinking text from Claude
        (text: string) => {
          setThinkingText((prev) => prev + text);
        },
        opts?.depth,
      );
      abortRef.current = abort;
    },
    [streaming, currentSessionId, messages, investigationId, onFindingsUpdateCb],
  );

  const stopStreaming = useCallback(() => {
    abortRef.current?.();
    setStreaming(false);
    setThinking(false);
    if (tokenRafRef.current) { cancelAnimationFrame(tokenRafRef.current); tokenRafRef.current = null; }
    if (thinkingTimerRef.current) { clearTimeout(thinkingTimerRef.current); thinkingTimerRef.current = null; }
    if (textAccumRef.current.trim()) {
      const { cleanText } = extractSuggestions(textAccumRef.current);
      setMessages((prev) => prev.map((m) =>
        m.type === "assistant" && m.streaming ? { ...m, content: cleanText, streaming: false } : m
      ));
    }
    textAccumRef.current = "";
  }, []);

  const retryLastMessage = useCallback(() => {
    if (lastUserMessageRef.current) {
      setStreamError(null);
      sendMessage(lastUserMessageRef.current);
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
    setCurrentSessionId(id);
    setMessages(loadMessages(id));
    // Session switched
  }, []);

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
        messages, sessions, currentSessionId, streaming, thinking, thinkingSlow, thinkingText, streamError,
        chatLimitReached, artifact, recentArtifacts, vizPanelOpen, chatDrawerOpen, investigationId,
        sendMessage, addLocalMessage, stopStreaming, retryLastMessage, setArtifact, toggleVizPanel, toggleChatDrawer,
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
