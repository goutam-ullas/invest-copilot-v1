/**
 * Analyst — streaming chat with session persistence, tool result cards,
 * contextual suggestions, and context-aware empty state.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";
import {
  View,
  TextInput,
  Pressable,
  ScrollView,
  KeyboardAvoidingView,
  Platform,
  ActivityIndicator,
  StyleSheet,
} from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { fontSize, radius, space } from "@dawo/tokens";
import {
  listChatSessions,
  upsertChatSession,
  deleteChatSession,
  getChatMessages,
  upsertChatMessages,
  getMorningBrief,
  deriveTodayInsight,
  insightSymPrompt,
  type ChatSession,
  type TodayInsight,
} from "@dawo/core";
import { Screen, Txt, Pill, Card, useTheme, BottomSheet } from "../../ui";
import { streamAdvisorMessage, type ChatTurn } from "../../lib/advisorStream";
import { haptic } from "../../lib/haptic";
import type GorhomBottomSheet from "@gorhom/bottom-sheet";

/* ── Tool label map (mirrors web CopilotPanel) ───────────────────── */
const TOOL_LABELS: Record<string, string> = {
  portfolio_summary: "Analyzing your portfolio",
  concentration_analysis: "Checking diversification",
  factor_attribution: "Understanding what drives returns",
  stress_test: "Crash-testing your portfolio",
  monte_carlo_simulation: "Modeling possible outcomes",
  historical_scenario_replay: "Replaying past crises",
  portfolio_what_if: "Modeling your change",
  position_sizing: "Calculating the right amount",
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
  estimate_momentum: "Checking earnings expectations",
  earnings_prediction: "Predicting earnings surprise",
  options_deep_dive: "Reading options market",
  natural_language_screen: "Searching for stocks",
  get_opportunities: "Finding opportunities",
  rank_symbols: "Ranking stocks",
  etf_analysis: "Analyzing ETF",
  sector_lens: "Analyzing the sector",
  market_pulse: "Reading the market",
  symbol_intel: "Gathering signals",
  recall_prior_work: "Checking prior analysis",
};
function toolLabel(raw: string): string {
  return TOOL_LABELS[raw] || raw.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/* ── Unified message type ────────────────────────────────────────── */
type MsgBase = { id: string; ts: number };
type UnifiedMsg =
  | (MsgBase & { type: "user"; content: string })
  | (MsgBase & { type: "assistant"; content: string; streaming?: boolean })
  | (MsgBase & { type: "tool_start"; tool: string; toolId: string })
  | (MsgBase & { type: "tool_complete"; tool: string; toolId: string; result: any; summary: string })
  | (MsgBase & { type: "tool_error"; tool: string; toolId: string; error: string });

let idCounter = 0;
function msgId(): string {
  return `m_${Date.now()}_${++idCounter}`;
}

/* ── Context-aware suggestions ───────────────────────────────────── */
const PORTFOLIO_SUGGESTIONS = [
  "How's my portfolio doing?",
  "Which holding looks most overvalued?",
  "What should I consider trimming?",
  "Show me my risk exposure",
];
const SYMBOL_SUGGESTIONS = (sym: string) => [
  `What's your take on ${sym}?`,
  `Is ${sym} overvalued right now?`,
  `What are the key risks for ${sym}?`,
  `Compare ${sym} to its peers`,
];
const OPPORTUNITIES_SUGGESTIONS = [
  "What stocks look interesting right now?",
  "Find me undervalued tech stocks",
  "What sectors are trending?",
  "Any earnings plays this week?",
];
const GENERAL_SUGGESTIONS = [
  "How's my portfolio doing?",
  "Which holding looks most overvalued?",
  "Find me undervalued growth stocks",
];

/* ── Progressive chip logic ──────────────────────────────────────── */
function getChips(
  msgCount: number,
  activeSymbol: string | null,
  screen: string,
): string[] {
  if (msgCount === 0) return [];
  if (activeSymbol) {
    return [
      `Deep dive on ${activeSymbol}`,
      `Compare ${activeSymbol} to peers`,
      "What's the fair value?",
      "Key risks?",
    ];
  }
  if (screen === "portfolio" || msgCount <= 2) {
    return [
      "What should I do next?",
      "Run a stress test",
      "Show risk breakdown",
      "Any red flags?",
    ];
  }
  return [
    "Tell me more",
    "What are the risks?",
    "Compare alternatives",
    "Summarize",
  ];
}

/* ── Storage keys ────────────────────────────────────────────────── */
const SESSIONS_KEY = "dawo_chat_sessions";
const MSGS_KEY = (id: string) => `dawo_chat_msgs_${id}`;

export default function ChatScreen() {
  const t = useTheme();
  const router = useRouter();
  const { ask, symbol } = useLocalSearchParams<{ ask?: string; symbol?: string }>();
  const activeSymbol = typeof symbol === "string" && symbol ? symbol.toUpperCase() : null;
  const screen = "chat";

  // Session state
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UnifiedMsg[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [sessionLoading, setSessionLoading] = useState(false);
  const scrollRef = useRef<ScrollView>(null);
  const cancelRef = useRef<(() => void) | null>(null);
  const autoSentRef = useRef<string | null>(null);
  const historyRef = useRef<GorhomBottomSheet>(null);
  const syncTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scrollToEnd = () =>
    requestAnimationFrame(() => scrollRef.current?.scrollToEnd({ animated: true }));

  // Suggestions based on context
  const suggestions = useMemo(() => {
    if (activeSymbol) return SYMBOL_SUGGESTIONS(activeSymbol);
    return GENERAL_SUGGESTIONS;
  }, [activeSymbol]);

  // Progressive chips (shown above composer when messages exist)
  const chips = useMemo(
    () => getChips(messages.length, activeSymbol, screen),
    [messages.length, activeSymbol, screen],
  );

  // Today insight for the empty state — Dawo's subjective read of YOUR book
  // (which thesis to revisit / movers) with tappable per-symbol rows. Only in
  // the general (non-symbol) context; degrades to null off the brief.
  const [insight, setInsight] = useState<TodayInsight | null>(null);
  useEffect(() => {
    if (activeSymbol) { setInsight(null); return; }
    let cancelled = false;
    getMorningBrief()
      .then((b) => { if (!cancelled) setInsight(deriveTodayInsight(b)); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [activeSymbol]);

  /* ── Session management ────────────────────────────────────────── */
  useEffect(() => {
    (async () => {
      try {
        const raw = await AsyncStorage.getItem(SESSIONS_KEY);
        const local: ChatSession[] = raw ? JSON.parse(raw) : [];
        setSessions(local);
        // Also fetch from server and merge
        try {
          const remote = await listChatSessions();
          const merged = mergeSessions(local, remote.sessions ?? []);
          setSessions(merged);
          await AsyncStorage.setItem(SESSIONS_KEY, JSON.stringify(merged));
        } catch { /* offline — use local */ }
      } catch { /* first launch */ }
    })();
  }, []);

  const persistSessions = useCallback(async (next: ChatSession[]) => {
    setSessions(next);
    await AsyncStorage.setItem(SESSIONS_KEY, JSON.stringify(next));
  }, []);

  const persistMessages = useCallback(async (sessionId: string, msgs: UnifiedMsg[]) => {
    await AsyncStorage.setItem(MSGS_KEY(sessionId), JSON.stringify(msgs));
    // Debounced server sync
    if (syncTimer.current) clearTimeout(syncTimer.current);
    syncTimer.current = setTimeout(async () => {
      try {
        const forServer = msgs.map((m) => ({
          id: m.id,
          type: m.type,
          content: "content" in m ? m.content : undefined,
          tool: "tool" in m ? m.tool : undefined,
          tool_id: "toolId" in m ? m.toolId : undefined,
          result_json: "result" in m ? m.result : undefined,
          summary: "summary" in m ? m.summary : undefined,
          ts: m.ts,
        }));
        await upsertChatMessages(sessionId, forServer);
      } catch { /* best-effort sync */ }
    }, 2000);
  }, []);

  const newSession = useCallback(() => {
    const id = `s_${Date.now()}`;
    setCurrentSessionId(id);
    setMessages([]);
    return id;
  }, []);

  const switchSession = useCallback(async (session: ChatSession) => {
    setSessionLoading(true);
    setCurrentSessionId(session.id);
    historyRef.current?.close();
    try {
      const raw = await AsyncStorage.getItem(MSGS_KEY(session.id));
      if (raw) {
        setMessages(JSON.parse(raw));
      } else {
        const remote = await getChatMessages(session.id);
        const msgs: UnifiedMsg[] = (remote.messages ?? []).map(normalizeServerMsg);
        setMessages(msgs);
        await AsyncStorage.setItem(MSGS_KEY(session.id), JSON.stringify(msgs));
      }
    } catch {
      setMessages([]);
    }
    setSessionLoading(false);
    scrollToEnd();
  }, []);

  const removeSession = useCallback(async (id: string) => {
    const next = sessions.filter((s) => s.id !== id);
    await persistSessions(next);
    await AsyncStorage.removeItem(MSGS_KEY(id));
    if (currentSessionId === id) {
      setCurrentSessionId(null);
      setMessages([]);
    }
    try { await deleteChatSession(id); } catch { /* best-effort */ }
  }, [sessions, currentSessionId, persistSessions]);

  /* ── Send message ──────────────────────────────────────────────── */
  const send = useCallback(
    (text: string) => {
      const msg = text.trim();
      if (!msg || streaming) return;
      haptic.light();
      setInput("");

      // Ensure we have a session
      let sid = currentSessionId;
      if (!sid) sid = newSession();
      setCurrentSessionId(sid);

      // Build history for the backend (flat role/content)
      const history: ChatTurn[] = messages
        .filter((m): m is UnifiedMsg & { type: "user" | "assistant" } =>
          m.type === "user" || m.type === "assistant",
        )
        .map((m) => ({ role: m.type, content: m.content }));

      const userMsg: UnifiedMsg = { id: msgId(), type: "user", content: msg, ts: Date.now() };
      const assistantMsg: UnifiedMsg = {
        id: msgId(), type: "assistant", content: "", streaming: true, ts: Date.now(),
      };

      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      setStreaming(true);
      setThinking(true);
      scrollToEnd();

      const updateAssistant = (
        fn: (last: UnifiedMsg & { type: "assistant" }) => UnifiedMsg & { type: "assistant" },
      ) => {
        setMessages((prev) => {
          const next = prev.slice();
          for (let i = next.length - 1; i >= 0; i--) {
            if (next[i].type === "assistant" && (next[i] as any).streaming) {
              next[i] = fn(next[i] as UnifiedMsg & { type: "assistant" });
              break;
            }
          }
          return next;
        });
      };

      const insertBeforeAssistant = (m: UnifiedMsg) => {
        setMessages((prev) => {
          const next = prev.slice();
          // Insert before the last streaming assistant message
          for (let i = next.length - 1; i >= 0; i--) {
            if (next[i].type === "assistant" && (next[i] as any).streaming) {
              next.splice(i, 0, m);
              return next;
            }
          }
          next.push(m);
          return next;
        });
      };

      cancelRef.current = streamAdvisorMessage(msg, sid, history, {
        onThinking: () => setThinking(true),
        onToken: (tok) => {
          setThinking(false);
          updateAssistant((a) => ({ ...a, content: a.content + tok }));
          scrollToEnd();
        },
        onToolStart: (tool, toolId) => {
          insertBeforeAssistant({
            id: msgId(), type: "tool_start", tool, toolId, ts: Date.now(),
          });
          scrollToEnd();
        },
        onToolComplete: (tool, toolId, result, summary) => {
          setMessages((prev) => {
            const next = prev.slice();
            // Replace matching tool_start with tool_complete
            const idx = next.findIndex(
              (m) => m.type === "tool_start" && (m as any).toolId === toolId,
            );
            if (idx >= 0) {
              next[idx] = { id: next[idx].id, type: "tool_complete", tool, toolId, result, summary, ts: Date.now() };
            } else {
              // No matching start — insert before assistant
              for (let i = next.length - 1; i >= 0; i--) {
                if (next[i].type === "assistant" && (next[i] as any).streaming) {
                  next.splice(i, 0, { id: msgId(), type: "tool_complete", tool, toolId, result, summary, ts: Date.now() });
                  break;
                }
              }
            }
            return next;
          });
          scrollToEnd();
        },
        onToolError: (tool, toolId, error) => {
          setMessages((prev) => {
            const next = prev.slice();
            const idx = next.findIndex(
              (m) => m.type === "tool_start" && (m as any).toolId === toolId,
            );
            if (idx >= 0) {
              next[idx] = { id: next[idx].id, type: "tool_error", tool, toolId, error, ts: Date.now() };
            }
            return next;
          });
        },
        onDone: () => {
          setStreaming(false);
          setThinking(false);
          cancelRef.current = null;
          // Mark assistant message as done
          updateAssistant((a) => ({ ...a, streaming: false }));
          // Persist
          setMessages((final) => {
            const title = final.find((m) => m.type === "user")?.type === "user"
              ? (final.find((m) => m.type === "user") as any)?.content?.slice(0, 60)
              : "New conversation";
            const lastContent = msg.slice(0, 100);
            const sessionEntry: ChatSession = {
              id: sid!,
              title: title || "New conversation",
              lastMessage: lastContent,
              updatedAt: Date.now(),
            };
            persistSessions(
              [sessionEntry, ...sessions.filter((s) => s.id !== sid)].slice(0, 50),
            );
            persistMessages(sid!, final);
            // Server session sync (best-effort)
            upsertChatSession(sid!, {
              title: sessionEntry.title,
              last_message: sessionEntry.lastMessage,
              updated_at: sessionEntry.updatedAt,
            }).catch(() => {});
            return final;
          });
        },
        onError: (err) => {
          haptic.error();
          setStreaming(false);
          setThinking(false);
          updateAssistant((a) => ({
            ...a,
            content: a.content || `⚠️ ${err}`,
            streaming: false,
          }));
        },
      }, { screen, current_symbol: activeSymbol });
    },
    [messages, streaming, activeSymbol, currentSessionId, newSession, sessions, persistSessions, persistMessages],
  );

  // Auto-send from deep link
  useEffect(() => {
    if (typeof ask === "string" && ask && autoSentRef.current !== ask) {
      autoSentRef.current = ask;
      send(ask);
    }
  }, [ask, send]);

  return (
    <Screen edges={["top"]}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={Platform.OS === "ios" ? 90 : 0}
      >
        {/* Header */}
        <View style={{
          flexDirection: "row", alignItems: "center", justifyContent: "space-between",
          paddingHorizontal: space.lg, paddingBottom: space.sm,
        }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <Pressable onPress={() => router.back()} hitSlop={10} accessibilityRole="button" accessibilityLabel="Close">
              <Txt variant="title" tone="muted">✕</Txt>
            </Pressable>
            <View style={{ gap: 4 }}>
              <Txt variant="title" weight="800">Dawo</Txt>
              <Pill tone="warn">Research only</Pill>
            </View>
          </View>
          <View style={{ flexDirection: "row", gap: 10 }}>
            <Pressable
              onPress={() => { newSession(); }}
              hitSlop={8}
              style={{
                paddingHorizontal: 12, paddingVertical: 6,
                borderRadius: radius.md,
                backgroundColor: t.card, borderColor: t.border,
                borderWidth: StyleSheet.hairlineWidth,
              }}
            >
              <Txt variant="caption" weight="700" tone="accent">New</Txt>
            </Pressable>
            <Pressable
              onPress={() => historyRef.current?.snapToIndex(0)}
              hitSlop={8}
              style={{
                paddingHorizontal: 12, paddingVertical: 6,
                borderRadius: radius.md,
                backgroundColor: t.card, borderColor: t.border,
                borderWidth: StyleSheet.hairlineWidth,
              }}
            >
              <Txt variant="caption" weight="700" tone="muted">History</Txt>
            </Pressable>
          </View>
        </View>

        {/* Messages */}
        <ScrollView
          ref={scrollRef}
          contentContainerStyle={{ padding: space.lg, gap: space.sm, flexGrow: 1 }}
          keyboardShouldPersistTaps="handled"
        >
          {sessionLoading ? (
            <View style={{ flex: 1, justifyContent: "center", alignItems: "center" }}>
              <ActivityIndicator color={t.accent} />
              <Txt variant="caption" tone="muted" style={{ marginTop: 8 }}>Loading conversation…</Txt>
            </View>
          ) : messages.length === 0 ? (
            <EmptyState
              suggestions={suggestions}
              activeSymbol={activeSymbol}
              insight={insight}
              onSend={send}
              theme={t}
            />
          ) : (
            messages.map((m) => (
              <MessageRow key={m.id} msg={m} theme={t} router={router} />
            ))
          )}
          {thinking ? (
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 4 }}>
              <ActivityIndicator color={t.accent} size="small" />
              <Txt variant="caption" tone="muted">Dawo is thinking…</Txt>
            </View>
          ) : null}
        </ScrollView>

        {/* Progressive chips */}
        {chips.length > 0 && !streaming ? (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={{
              paddingHorizontal: space.md, gap: 8, paddingBottom: 6,
            }}
          >
            {chips.map((c) => (
              <Pressable
                key={c}
                onPress={() => send(c)}
                style={{
                  backgroundColor: t.card,
                  borderColor: t.border,
                  borderWidth: StyleSheet.hairlineWidth,
                  borderRadius: radius.pill,
                  paddingHorizontal: 12,
                  paddingVertical: 6,
                }}
              >
                <Txt variant="caption" tone="accent">{c}</Txt>
              </Pressable>
            ))}
          </ScrollView>
        ) : null}

        {/* Composer */}
        <View
          style={{
            flexDirection: "row", alignItems: "flex-end", gap: 8,
            padding: space.md, paddingBottom: space.lg,
            borderTopColor: t.border, borderTopWidth: StyleSheet.hairlineWidth,
            backgroundColor: t.bg,
          }}
        >
          <TextInput
            value={input}
            onChangeText={setInput}
            placeholder="Ask Dawo…"
            placeholderTextColor={t.muted}
            multiline
            style={{
              flex: 1, maxHeight: 120,
              backgroundColor: t.inputBg, borderColor: t.border,
              borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.lg,
              paddingHorizontal: 14, paddingTop: 10, paddingBottom: 10,
              fontSize: fontSize.body, color: t.text,
            }}
          />
          <Pressable
            onPress={() => send(input)}
            disabled={!input.trim() || streaming}
            style={{
              backgroundColor: !input.trim() || streaming ? t.card2 : t.accent,
              borderRadius: radius.lg,
              paddingHorizontal: 16, paddingVertical: 12,
            }}
          >
            <Txt weight="800" style={{ color: !input.trim() || streaming ? t.muted : "#fff" }}>
              {streaming ? "…" : "Send"}
            </Txt>
          </Pressable>
        </View>
      </KeyboardAvoidingView>

      {/* History bottom sheet */}
      <BottomSheet ref={historyRef} title="Conversation history" snapPoints={["50%", "85%"]}>
        {sessions.length === 0 ? (
          <View style={{ paddingVertical: 20 }}>
            <Txt tone="muted" variant="small" style={{ textAlign: "center" }}>
              No previous conversations yet.
            </Txt>
          </View>
        ) : (
          sessions.map((s) => (
            <Pressable
              key={s.id}
              onPress={() => switchSession(s)}
              style={{
                flexDirection: "row", alignItems: "center", justifyContent: "space-between",
                paddingVertical: 12,
                borderBottomWidth: StyleSheet.hairlineWidth, borderColor: t.border,
              }}
            >
              <View style={{ flex: 1, marginRight: 12 }}>
                <Txt weight="700" numberOfLines={1}>{s.title || "New conversation"}</Txt>
                <Txt variant="caption" tone="muted" numberOfLines={1} style={{ marginTop: 2 }}>
                  {s.lastMessage || "—"}
                </Txt>
                <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>
                  {formatRelative(s.updatedAt)}
                </Txt>
              </View>
              <Pressable
                onPress={() => removeSession(s.id)}
                hitSlop={8}
                style={{
                  paddingHorizontal: 10, paddingVertical: 6,
                  borderRadius: radius.sm,
                  backgroundColor: t.toneBadBg,
                }}
              >
                <Txt variant="caption" tone="bad" weight="700">Delete</Txt>
              </Pressable>
            </Pressable>
          ))
        )}
      </BottomSheet>
    </Screen>
  );
}

/* ── Empty state with context-aware suggestions ──────────────────── */
function EmptyState({
  suggestions, activeSymbol, insight, onSend, theme: t,
}: {
  suggestions: string[];
  activeSymbol: string | null;
  insight?: TodayInsight | null;
  onSend: (text: string) => void;
  theme: ReturnType<typeof useTheme>;
}) {
  // Lead with Dawo's subjective read of YOUR book when we have one (general
  // context only — a symbol deep-dive keeps the symbol-specific prompt).
  const showInsight = !activeSymbol && !!insight && insight.items.length > 0;
  return (
    <View style={{ flex: 1, justifyContent: "center", gap: space.md }}>
      {showInsight ? (
        <View style={{ gap: space.sm }}>
          <Txt variant="small" weight="700" style={{ color: t.text }}>{insight!.text}</Txt>
          <View style={{ gap: 1 }}>
            {insight!.items.map((it) => (
              <Pressable
                key={it.symbol}
                onPress={() => onSend(insightSymPrompt(it.symbol, insight!.kind))}
                style={({ pressed }) => ({
                  flexDirection: "row", alignItems: "baseline", gap: 8,
                  paddingVertical: 5, paddingHorizontal: 6, borderRadius: radius.sm,
                  opacity: pressed ? 0.55 : 1,
                })}
              >
                <Txt variant="small" weight="700" tone="accent" style={{ minWidth: 44 }}>{it.symbol}</Txt>
                {it.reason ? (
                  <Txt variant="caption" tone="muted" numberOfLines={1} style={{ flex: 1 }}>{it.reason}</Txt>
                ) : null}
              </Pressable>
            ))}
          </View>
          <Txt tone="muted" variant="caption" style={{ marginTop: space.sm }}>Or ask Dawo</Txt>
        </View>
      ) : (
        <View style={{ alignItems: "center", marginBottom: space.sm }}>
          <Txt variant="subtitle" weight="800" style={{ marginBottom: 4 }}>
            {activeSymbol ? `Research ${activeSymbol}` : "Ask Dawo"}
          </Txt>
          <Txt tone="muted" variant="small" style={{ textAlign: "center" }}>
            {activeSymbol
              ? `Get a deep-dive verdict, valuation, or risk analysis on ${activeSymbol}.`
              : "Ask about your holdings, a verdict, or a what-if scenario."}
          </Txt>
        </View>
      )}
      {suggestions.map((s) => (
        <Pressable
          key={s}
          onPress={() => onSend(s)}
          style={{
            backgroundColor: t.card,
            borderColor: t.border,
            borderWidth: StyleSheet.hairlineWidth,
            borderRadius: radius.md,
            padding: space.md,
          }}
        >
          <Txt variant="small" tone="accent">{s}</Txt>
        </Pressable>
      ))}
    </View>
  );
}

/* ── Message row (unified) ───────────────────────────────────────── */
function MessageRow({
  msg, theme: t, router,
}: {
  msg: UnifiedMsg;
  theme: ReturnType<typeof useTheme>;
  router: ReturnType<typeof useRouter>;
}) {
  switch (msg.type) {
    case "user":
      return (
        <View style={{
          alignSelf: "flex-end", maxWidth: "88%",
          backgroundColor: t.accent, borderRadius: radius.lg,
          paddingHorizontal: 14, paddingVertical: 10,
        }}>
          <Txt variant="small" style={{ color: "#fff", lineHeight: 21 }}>{msg.content}</Txt>
        </View>
      );

    case "assistant":
      return (
        <View style={{
          alignSelf: "flex-start", maxWidth: "88%",
          backgroundColor: t.card, borderColor: t.border,
          borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.lg,
          paddingHorizontal: 14, paddingVertical: 10,
        }}>
          <Txt variant="small" style={{ color: t.text, lineHeight: 21 }}>
            {msg.content || " "}
          </Txt>
        </View>
      );

    case "tool_start":
      return (
        <View style={{
          flexDirection: "row", alignItems: "center", gap: 8,
          paddingVertical: 6, paddingHorizontal: 4,
        }}>
          <ActivityIndicator size="small" color={t.accent} />
          <Txt variant="caption" tone="muted">{toolLabel(msg.tool)}…</Txt>
        </View>
      );

    case "tool_complete":
      return <ToolResultCard msg={msg} theme={t} router={router} />;

    case "tool_error":
      return (
        <View style={{
          flexDirection: "row", alignItems: "center", gap: 6,
          paddingVertical: 4, paddingHorizontal: 4,
        }}>
          <Txt variant="caption" tone="bad" weight="700">✗</Txt>
          <Txt variant="caption" tone="muted">
            {toolLabel(msg.tool)} — {msg.error}
          </Txt>
        </View>
      );

    default:
      return null;
  }
}

/* ── Tool result cards ───────────────────────────────────────────── */
function ToolResultCard({
  msg, theme: t, router,
}: {
  msg: UnifiedMsg & { type: "tool_complete" };
  theme: ReturnType<typeof useTheme>;
  router: ReturnType<typeof useRouter>;
}) {
  const result = msg.result;
  const summary = msg.summary;
  const tool = msg.tool;

  // Skip structural tools that don't need cards
  if (["propose_plan", "finalize_analysis", "ask_user"].includes(tool)) return null;

  // Portfolio summary card
  if (tool === "portfolio_summary" && result && typeof result === "object") {
    return (
      <Card style={{ marginVertical: 4 }}>
        <Txt variant="caption" tone="accent" weight="700" style={{ marginBottom: 6 }}>
          Portfolio Summary
        </Txt>
        {result.total_value != null ? (
          <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 4 }}>
            <Txt variant="small" tone="muted">Total value</Txt>
            <Txt variant="small" weight="700">${formatNum(result.total_value)}</Txt>
          </View>
        ) : null}
        {result.total_pnl != null ? (
          <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 4 }}>
            <Txt variant="small" tone="muted">P&L</Txt>
            <Txt variant="small" weight="700" tone={result.total_pnl >= 0 ? "good" : "bad"}>
              ${formatNum(result.total_pnl)}
            </Txt>
          </View>
        ) : null}
        {result.holdings_count != null ? (
          <Txt variant="caption" tone="muted">{result.holdings_count} holdings</Txt>
        ) : null}
      </Card>
    );
  }

  // Risk tools (stress_test, monte_carlo, etc.)
  if (["stress_test", "monte_carlo_simulation", "historical_scenario_replay"].includes(tool) && result) {
    return (
      <Card style={{ marginVertical: 4 }}>
        <Txt variant="caption" tone="accent" weight="700" style={{ marginBottom: 6 }}>
          {toolLabel(tool)}
        </Txt>
        {result.ok === false ? (
          <Txt variant="small" tone="bad">{result.error || "Analysis failed"}</Txt>
        ) : (
          <ToolKVRows data={result} theme={t} />
        )}
      </Card>
    );
  }

  // Forensic check
  if (tool === "forensic_check" && result) {
    const flag = result.beneish_flag || result.flag;
    return (
      <Card style={{ marginVertical: 4 }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
          <Txt variant="caption" tone="accent" weight="700">Forensic Check</Txt>
          {flag != null ? (
            <Pill tone={flag ? "bad" : "good"}>{flag ? "Flagged" : "Clean"}</Pill>
          ) : null}
        </View>
        <ToolKVRows data={result} theme={t} exclude={["ok", "symbol", "beneish_flag", "flag"]} />
      </Card>
    );
  }

  // Screener results
  if ((tool === "natural_language_screen" || tool === "get_opportunities") && result) {
    const items: any[] = result.results || result.ideas || result.symbols || [];
    return (
      <Card style={{ marginVertical: 4 }}>
        <Txt variant="caption" tone="accent" weight="700" style={{ marginBottom: 6 }}>
          {toolLabel(tool)}
        </Txt>
        {items.slice(0, 5).map((item: any, i: number) => (
          <Pressable
            key={item.symbol || i}
            onPress={() => item.symbol && router.push(`/symbol/${item.symbol}`)}
            style={{
              flexDirection: "row", justifyContent: "space-between", alignItems: "center",
              paddingVertical: 6,
              borderBottomWidth: i < Math.min(items.length, 5) - 1 ? StyleSheet.hairlineWidth : 0,
              borderColor: t.border,
            }}
          >
            <View>
              <Txt variant="small" weight="700">{item.symbol || "—"}</Txt>
              {item.name ? <Txt variant="caption" tone="muted" numberOfLines={1}>{item.name}</Txt> : null}
            </View>
            {item.score != null ? (
              <Txt variant="caption" tone="accent" weight="700">{item.score}</Txt>
            ) : null}
          </Pressable>
        ))}
        {items.length > 5 ? (
          <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
            +{items.length - 5} more
          </Txt>
        ) : null}
      </Card>
    );
  }

  // What-if result
  if (tool === "portfolio_what_if" && result) {
    return (
      <Card style={{ marginVertical: 4 }}>
        <Txt variant="caption" tone="accent" weight="700" style={{ marginBottom: 6 }}>
          What-If Result
        </Txt>
        <ToolKVRows data={result} theme={t} exclude={["ok"]} />
      </Card>
    );
  }

  // Compare symbols
  if (tool === "compare_symbols" && result) {
    return (
      <Card style={{ marginVertical: 4 }}>
        <Txt variant="caption" tone="accent" weight="700" style={{ marginBottom: 6 }}>
          Comparison
        </Txt>
        <ToolKVRows data={result} theme={t} exclude={["ok"]} />
      </Card>
    );
  }

  // Generic fallback — show summary if available, or key-value rows
  if (summary && !summary.includes("complete")) {
    return (
      <View style={{
        flexDirection: "row", alignItems: "center", gap: 6,
        paddingVertical: 4, paddingHorizontal: 4,
      }}>
        <Txt variant="caption" tone="accent" weight="700">✓</Txt>
        <Txt variant="caption" tone="muted" numberOfLines={2}>{cleanSummary(tool, summary)}</Txt>
      </View>
    );
  }

  // Minimal "done" indicator for tools without meaningful output
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6, paddingVertical: 2, paddingHorizontal: 4 }}>
      <Txt variant="caption" tone="accent" weight="700">✓</Txt>
      <Txt variant="caption" tone="muted">{toolLabel(tool)}</Txt>
    </View>
  );
}

/* ── Generic key-value rows for tool results ─────────────────────── */
function ToolKVRows({
  data, theme: t, exclude = ["ok"],
}: {
  data: any;
  theme: ReturnType<typeof useTheme>;
  exclude?: string[];
}) {
  if (!data || typeof data !== "object") return null;
  const entries = Object.entries(data).filter(
    ([k, v]) => !exclude.includes(k) && v != null && typeof v !== "object",
  );
  if (entries.length === 0) return null;
  return (
    <>
      {entries.slice(0, 8).map(([k, v]) => (
        <View key={k} style={{ flexDirection: "row", justifyContent: "space-between", paddingVertical: 2 }}>
          <Txt variant="caption" tone="muted">{formatKey(k)}</Txt>
          <Txt variant="caption" weight="700">{formatValue(v)}</Txt>
        </View>
      ))}
    </>
  );
}

/* ── Helpers ──────────────────────────────────────────────────────── */
function normalizeServerMsg(raw: any): UnifiedMsg {
  const base = { id: raw.id || msgId(), ts: raw.ts || Date.now() };
  if (raw.type === "user") return { ...base, type: "user", content: raw.content || "" };
  if (raw.type === "assistant") return { ...base, type: "assistant", content: raw.content || "" };
  if (raw.type === "tool_start") return { ...base, type: "tool_start", tool: raw.tool || "", toolId: raw.tool_id || "" };
  if (raw.type === "tool_complete") return { ...base, type: "tool_complete", tool: raw.tool || "", toolId: raw.tool_id || "", result: raw.result_json ?? null, summary: raw.summary || "" };
  if (raw.type === "tool_error") return { ...base, type: "tool_error", tool: raw.tool || "", toolId: raw.tool_id || "", error: raw.error || raw.content || "" };
  return { ...base, type: "assistant", content: raw.content || "" };
}

function mergeSessions(local: ChatSession[], remote: ChatSession[]): ChatSession[] {
  const map = new Map<string, ChatSession>();
  for (const s of local) map.set(s.id, s);
  for (const s of remote) {
    const existing = map.get(s.id);
    if (!existing || s.updatedAt > existing.updatedAt) map.set(s.id, s);
  }
  return Array.from(map.values()).sort((a, b) => b.updatedAt - a.updatedAt).slice(0, 50);
}

function formatRelative(ts: number): string {
  const diff = Date.now() - ts;
  if (diff < 60_000) return "Just now";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m ago`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}h ago`;
  if (diff < 604_800_000) return `${Math.floor(diff / 86_400_000)}d ago`;
  return new Date(ts).toLocaleDateString();
}

function formatNum(v: any): string {
  const n = typeof v === "number" ? v : parseFloat(v);
  if (isNaN(n)) return String(v);
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (Math.abs(n) >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toFixed(2);
}

function formatKey(k: string): string {
  return k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatValue(v: any): string {
  if (typeof v === "number") {
    if (Math.abs(v) < 1 && v !== 0) return `${(v * 100).toFixed(1)}%`;
    return v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

function cleanSummary(tool: string, summary: string): string {
  const jargon = `${tool} complete`;
  if (summary.toLowerCase().startsWith(jargon)) {
    return summary.slice(jargon.length).trim() || toolLabel(tool);
  }
  return summary;
}
