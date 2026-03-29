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
import type { ChatMessage, ChatArtifact, ChatSession } from "@/lib/chat-types";
import { streamAdvisorMessage } from "@/lib/client";

function genId() {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
}

type ChatContextValue = {
  messages: ChatMessage[];
  sessions: ChatSession[];
  currentSessionId: string;
  streaming: boolean;
  thinking: boolean;
  thinkingSlow: boolean;
  streamError: string | null;
  artifact: ChatArtifact | null;
  recentArtifacts: ChatArtifact[];
  vizPanelOpen: boolean;
  chatDrawerOpen: boolean;
  chatLimitReached: boolean;
  sendMessage: (text: string) => void | Promise<void>;
  stopStreaming: () => void;
  retryLastMessage: () => void;
  setArtifact: (a: ChatArtifact | null) => void;
  toggleVizPanel: () => void;
  toggleChatDrawer: () => void;
  newSession: () => void;
  switchSession: (id: string) => void;
  deleteSession: (id: string) => void;
  removeArtifact: (key: string) => void;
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
  } catch {
    return [];
  }
}

function saveSessions(sessions: ChatSession[]) {
  try {
    localStorage.setItem(SESSIONS_KEY, JSON.stringify(sessions));
  } catch {}
}

function loadMessages(sessionId: string): ChatMessage[] {
  try {
    const raw = localStorage.getItem(MESSAGES_PREFIX + sessionId);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function saveMessages(sessionId: string, messages: ChatMessage[]) {
  try {
    localStorage.setItem(MESSAGES_PREFIX + sessionId, JSON.stringify(messages));
  } catch {}
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string>("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [thinkingSlow, setThinkingSlow] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [chatLimitReached, setChatLimitReached] = useState(false);
  const [artifact, setArtifactRaw] = useState<ChatArtifact | null>(null);
  const [vizPanelOpen, setVizPanelOpen] = useState(false);
  const [chatDrawerOpen, setChatDrawerOpen] = useState(false);
  const [recentArtifacts, setRecentArtifacts] = useState<ChatArtifact[]>([]);
  const abortRef = useRef<(() => void) | null>(null);
  const thinkingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastUserMsgRef = useRef<string>("");

  // Initialize viz + chat drawer panels from localStorage (default open on desktop)
  useEffect(() => {
    const isMobile = window.innerWidth < 768;
    const storedViz = localStorage.getItem("dawo_viz_panel");
    setVizPanelOpen(storedViz !== null ? storedViz === "1" : !isMobile);
    const storedChat = localStorage.getItem("dawo_chat_drawer");
    setChatDrawerOpen(storedChat !== null ? storedChat === "1" : !isMobile);
  }, []);

  const toggleVizPanel = useCallback(() => {
    setVizPanelOpen((prev) => {
      const next = !prev;
      localStorage.setItem("dawo_viz_panel", next ? "1" : "0");
      return next;
    });
  }, []);

  const toggleChatDrawer = useCallback(() => {
    setChatDrawerOpen((prev) => {
      const next = !prev;
      localStorage.setItem("dawo_chat_drawer", next ? "1" : "0");
      return next;
    });
  }, []);

  // Wrapper: when setting an artifact, also track in recent artifacts
  const setArtifact = useCallback((a: ChatArtifact | null) => {
    const enriched = a ? { ...a, refreshKey: Date.now() } : null;
    setArtifactRaw(enriched);
    if (enriched) {
      setRecentArtifacts((prev) => {
        // Dedup by type+symbol, keep most recent at front
        const key = enriched.type + (enriched.symbol || "");
        const filtered = prev.filter((p) => (p.type + (p.symbol || "")) !== key);
        return [enriched, ...filtered].slice(0, 8);
      });
    }
  }, []);

  const removeArtifact = useCallback((key: string) => {
    setRecentArtifacts((prev) => {
      const filtered = prev.filter((p) => (p.type + (p.symbol || "")) !== key);
      return filtered;
    });
    // If the removed tab was active, switch to the first permanent tab
    if (artifact && (artifact.type + (artifact.symbol || "")) === key) {
      setArtifactRaw({ type: "portfolio_summary" as any });
    }
  }, [artifact]);

  // Initialize sessions from localStorage
  useEffect(() => {
    const stored = loadSessions();
    if (stored.length > 0) {
      setSessions(stored);
      setCurrentSessionId(stored[0].id);
      setMessages(loadMessages(stored[0].id));
    } else {
      const id = genId();
      const initial: ChatSession = {
        id,
        title: "New conversation",
        lastMessage: "",
        updatedAt: Date.now(),
      };
      setSessions([initial]);
      setCurrentSessionId(id);
      saveSessions([initial]);
    }
  }, []);

  // Default: always show portfolio card on app init (panels-first)
  useEffect(() => {
    if (currentSessionId && !artifact) {
      setArtifact({ type: "portfolio_summary" });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentSessionId]);

  // Persist messages when they change
  useEffect(() => {
    if (currentSessionId && messages.length > 0) {
      saveMessages(currentSessionId, messages);
    }
  }, [messages, currentSessionId]);

  const sendMessage = useCallback(
    async (text: string) => {
      if (!text.trim() || streaming) return;

      const userMsg: ChatMessage = {
        id: genId(),
        role: "user",
        content: text.trim(),
        timestamp: Date.now(),
      };

      const assistantMsg: ChatMessage = {
        id: genId(),
        role: "assistant",
        content: "",
        timestamp: Date.now(),
        streaming: true,
      };

      // Detect artifact from user input
      const lower = text.trim().toLowerCase();
      const STOP_WORDS = new Set(["a", "an", "the", "at", "me", "my", "it", "is", "on", "to", "do", "in", "up", "if", "or", "so", "no", "of", "for"]);
      let artifactSet = !!artifact; // track whether artifact was already/just set
      const tickerInput = lower.match(/(?:analy[sz]e|research|look at|tell me about)\s+([a-z]{1,5})\b/i);
      if (tickerInput && !STOP_WORDS.has(tickerInput[1].toLowerCase())) {
        setArtifact({ type: "stock_research", symbol: tickerInput[1].toUpperCase() });
        artifactSet = true;
      } else if (lower.includes("portfolio review") || lower.includes("review my portfolio") || lower.includes("what needs attention") || lower.includes("review my holdings")) {
        setArtifact({ type: "portfolio_review" });
        artifactSet = true;
      } else if (lower.includes("new money") || lower.includes("where should i invest") || lower.includes("where to invest") || lower.includes("contribution") || lower.includes("allocate") || lower.includes("where should new") || lower.includes("deploy cash") || lower.includes("put money")) {
        setArtifact({ type: "contribution" });
        artifactSet = true;
      } else if (lower.includes("portfolio") || lower.includes("my holdings") || lower.includes("my positions") || lower.includes("summary")) {
        setArtifact({ type: "portfolio_summary" });
        artifactSet = true;
      } else if (lower.includes("brief") || lower.includes("daily update") || lower.includes("what should i")) {
        setArtifact({ type: "daily_brief" });
        artifactSet = true;
      } else if (lower.includes("goal") || lower.includes("retirement") || lower.includes("saving") || lower.includes("target amount") || lower.includes("financial plan")) {
        setArtifact({ type: "goal" });
        artifactSet = true;
      } else if (lower.includes("action") || lower.includes("to do") || lower.includes("todo") || lower.includes("what should i do") || lower.includes("my tasks") || lower.includes("pending")) {
        setArtifact({ type: "action_queue" });
        artifactSet = true;
      } else if (lower.includes("connect") && (lower.includes("broker") || lower.includes("brokerage") || lower.includes("plaid") || lower.includes("schwab"))) {
        setArtifact({ type: "broker_connect" });
        artifactSet = true;
      }

      // Coverage commands: "add AAPL to coverage", "remove GOOG from coverage"
      const addCovMatch = lower.match(/(?:add|put|enable|activate)\s+([a-z]{1,5})\s+(?:to|in|for)\s+(?:deep\s+)?coverage/i);
      const rmCovMatch = lower.match(/(?:remove|drop|disable|take)\s+([a-z]{1,5})\s+(?:from|out of)\s+(?:deep\s+)?coverage/i);
      if (addCovMatch || rmCovMatch) {
        const covSymbol = (addCovMatch?.[1] || rmCovMatch?.[1] || "").toUpperCase();
        if (covSymbol && !STOP_WORDS.has(covSymbol.toLowerCase())) {
          const { addCoverage: addCov, removeCoverage: rmCov } = await import("@/lib/client");
          setMessages((prev) => [...prev, userMsg, assistantMsg]);
          try {
            if (addCovMatch) {
              const res = await addCov(covSymbol, "active_coverage");
              const reply = res.ok
                ? `Done \u2014 ${covSymbol} is now in deep coverage (${res.slots_used}/${res.slots_max} slots used). It will receive daily thesis updates, forward models, and earnings analysis.`
                : (res.error || `Could not add ${covSymbol} to deep coverage.`);
              setMessages((prev) => {
                const updated = [...prev];
                updated[updated.length - 1] = { ...updated[updated.length - 1], content: reply, streaming: false };
                return updated;
              });
            } else {
              const res = await rmCov(covSymbol);
              const reply = res.ok
                ? `Done \u2014 ${covSymbol} has been removed from deep coverage.`
                : (res.error || `Could not remove ${covSymbol} from coverage.`);
              setMessages((prev) => {
                const updated = [...prev];
                updated[updated.length - 1] = { ...updated[updated.length - 1], content: reply, streaming: false };
                return updated;
              });
            }
          } catch (e: any) {
            setMessages((prev) => {
              const updated = [...prev];
              updated[updated.length - 1] = { ...updated[updated.length - 1], content: e.message || "Coverage update failed.", streaming: false };
              return updated;
            });
          }
          return; // Don't stream to advisor for coverage commands
        }
      }

      // Build conversation history from existing messages (before adding new ones)
      const history = messages
        .filter((m) => m.role === "user" || m.role === "assistant")
        .filter((m) => m.content && m.content.trim())
        .map((m) => ({ role: m.role, content: m.content }));

      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      setStreaming(true);
      setThinking(true);
      setThinkingSlow(false);
      setStreamError(null);
      lastUserMsgRef.current = text.trim();

      // Show "taking longer than expected" after 20s with no tokens
      if (thinkingTimerRef.current) clearTimeout(thinkingTimerRef.current);
      thinkingTimerRef.current = setTimeout(() => {
        setThinkingSlow(true);
      }, 20000);

      let fullText = "";

      const abort = streamAdvisorMessage(
        text.trim(),
        currentSessionId,
        (token) => {
          // First token received — clear thinking state
          setThinking(false);
          setThinkingSlow(false);
          if (thinkingTimerRef.current) {
            clearTimeout(thinkingTimerRef.current);
            thinkingTimerRef.current = null;
          }
          fullText += token;
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (last.role === "assistant") {
              updated[updated.length - 1] = { ...last, content: fullText };
            }
            return updated;
          });

          // Detect stock artifact from response if not already set
          if (!artifactSet) {
            const tickerMatch = fullText.match(
              /(?:analysis of|research for|looking at|report on)\s+([A-Z]{1,5})\b/i
            );
            if (tickerMatch && !STOP_WORDS.has(tickerMatch[1].toLowerCase())) {
              setArtifact({ type: "stock_research", symbol: tickerMatch[1].toUpperCase() });
              artifactSet = true;
            }
          }
        },
        () => {
          setStreaming(false);
          setThinking(false);
          setThinkingSlow(false);
          if (thinkingTimerRef.current) {
            clearTimeout(thinkingTimerRef.current);
            thinkingTimerRef.current = null;
          }
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (last.role === "assistant") {
              updated[updated.length - 1] = {
                ...last,
                content: fullText || "I couldn't generate a response. Please try again.",
                streaming: false,
              };
            }
            return updated;
          });

          // Update session title from first user message
          setSessions((prev) => {
            const updated = prev.map((s) =>
              s.id === currentSessionId
                ? { ...s, title: text.trim().slice(0, 50), lastMessage: fullText.slice(0, 80), updatedAt: Date.now() }
                : s
            );
            saveSessions(updated);
            return updated;
          });
        },
        (err) => {
          setStreaming(false);
          setThinking(false);
          setThinkingSlow(false);
          if (thinkingTimerRef.current) {
            clearTimeout(thinkingTimerRef.current);
            thinkingTimerRef.current = null;
          }

          // Detect chat limit / upgrade gate
          if (typeof err === "string" && err.startsWith("__UPGRADE_REQUIRED__:")) {
            setChatLimitReached(true);
            setMessages((prev) => {
              const updated = [...prev];
              const last = updated[updated.length - 1];
              if (last.role === "assistant") {
                updated[updated.length - 1] = {
                  ...last,
                  content: "You've used your 10 free messages today. Upgrade to Pro for unlimited conversations with Dawo, or try again tomorrow.",
                  streaming: false,
                };
              }
              return updated;
            });
            return;
          }

          setStreamError("I'm having trouble responding right now.");
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (last.role === "assistant") {
              updated[updated.length - 1] = {
                ...last,
                content: `I'm having trouble responding right now. Please try again.`,
                streaming: false,
              };
            }
            return updated;
          });
        },
        history
      );

      abortRef.current = abort;
    },
    [streaming, currentSessionId, artifact]
  );

  const stopStreaming = useCallback(() => {
    abortRef.current?.();
    setStreaming(false);
    setThinking(false);
    setThinkingSlow(false);
    if (thinkingTimerRef.current) {
      clearTimeout(thinkingTimerRef.current);
      thinkingTimerRef.current = null;
    }
    setMessages((prev) => {
      const updated = [...prev];
      const last = updated[updated.length - 1];
      if (last?.role === "assistant") {
        updated[updated.length - 1] = { ...last, streaming: false };
      }
      return updated;
    });
  }, []);

  const retryLastMessage = useCallback(() => {
    const lastMsg = lastUserMsgRef.current;
    if (!lastMsg || streaming) return;
    // Remove the failed assistant message before retrying
    setMessages((prev) => {
      const updated = [...prev];
      if (updated.length >= 2 && updated[updated.length - 1].role === "assistant" && updated[updated.length - 2].role === "user") {
        return updated.slice(0, -2);
      }
      return updated;
    });
    setStreamError(null);
    // Use setTimeout to let state settle before re-sending
    setTimeout(() => sendMessage(lastMsg), 50);
  }, [streaming, sendMessage]);

  const newSession = useCallback(() => {
    const id = genId();
    const session: ChatSession = {
      id,
      title: "New conversation",
      lastMessage: "",
      updatedAt: Date.now(),
    };
    setSessions((prev) => {
      const updated = [session, ...prev];
      saveSessions(updated);
      return updated;
    });
    setCurrentSessionId(id);
    setMessages([]);
    // Reset to portfolio default (don't clear panel)
    setArtifactRaw({ type: "portfolio_summary" });
  }, []);

  const switchSession = useCallback((id: string) => {
    setCurrentSessionId(id);
    setMessages(loadMessages(id));
    // Keep current artifact (portfolio default set by useEffect if null)
  }, []);

  const deleteSession = useCallback((id: string) => {
    // Remove messages from localStorage
    try { localStorage.removeItem(MESSAGES_PREFIX + id); } catch {}

    setSessions((prev) => {
      const updated = prev.filter((s) => s.id !== id);

      if (updated.length === 0) {
        // No sessions left — create a fresh one
        const freshId = genId();
        const fresh: ChatSession = { id: freshId, title: "New conversation", lastMessage: "", updatedAt: Date.now() };
        saveSessions([fresh]);
        setCurrentSessionId(freshId);
        setMessages([]);
        setArtifactRaw({ type: "portfolio_summary" });
        return [fresh];
      }

      saveSessions(updated);

      // If we deleted the active session, switch to the first remaining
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
        messages,
        sessions,
        currentSessionId,
        streaming,
        thinking,
        thinkingSlow,
        streamError,
        chatLimitReached,
        artifact,
        recentArtifacts,
        vizPanelOpen,
        chatDrawerOpen,
        sendMessage,
        stopStreaming,
        retryLastMessage,
        setArtifact,
        toggleVizPanel,
        toggleChatDrawer,
        newSession,
        switchSession,
        deleteSession,
        removeArtifact,
      }}
    >
      {children}
    </ChatContext.Provider>
  );
}
