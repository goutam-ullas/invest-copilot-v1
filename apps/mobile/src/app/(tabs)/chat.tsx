/**
 * Analyst — streaming chat (P7). Token-by-token rendering via expo/fetch SSE
 * through @dawo/core's authenticated adapter. History carries context across
 * turns (session_id left to the backend).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocalSearchParams } from "expo-router";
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
import { fontSize, radius, space } from "@dawo/tokens";
import { Screen, Txt, Pill, useTheme } from "../../ui";
import { streamAdvisorMessage, type ChatTurn } from "../../lib/advisorStream";

const SUGGESTIONS = [
  "How's my portfolio doing?",
  "Which holding looks most overvalued?",
  "What should I consider trimming?",
];

export default function ChatScreen() {
  const t = useTheme();
  // Context bridge: opened from a symbol/holding → { ask, symbol } prefilled.
  const { ask, symbol } = useLocalSearchParams<{ ask?: string; symbol?: string }>();
  const activeSymbol = typeof symbol === "string" && symbol ? symbol.toUpperCase() : null;
  const [messages, setMessages] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const scrollRef = useRef<ScrollView>(null);
  const cancelRef = useRef<(() => void) | null>(null);
  const autoSentRef = useRef<string | null>(null);

  const scrollToEnd = () =>
    requestAnimationFrame(() => scrollRef.current?.scrollToEnd({ animated: true }));

  const send = useCallback(
    (text: string) => {
      const msg = text.trim();
      if (!msg || streaming) return;
      setInput("");
      const history = messages.slice();
      setMessages((m) => [...m, { role: "user", content: msg }, { role: "assistant", content: "" }]);
      setStreaming(true);
      setThinking(true);
      scrollToEnd();

      cancelRef.current = streamAdvisorMessage(msg, null, history, {
        onThinking: () => setThinking(true),
        onToken: (tok) => {
          setThinking(false);
          setMessages((m) => {
            const next = m.slice();
            const last = next[next.length - 1];
            if (last?.role === "assistant") next[next.length - 1] = { ...last, content: last.content + tok };
            return next;
          });
          scrollToEnd();
        },
        onDone: () => {
          setStreaming(false);
          setThinking(false);
          cancelRef.current = null;
        },
        onError: (err) => {
          setStreaming(false);
          setThinking(false);
          setMessages((m) => {
            const next = m.slice();
            const last = next[next.length - 1];
            const note = `⚠️ ${err}`;
            if (last?.role === "assistant" && !last.content) next[next.length - 1] = { ...last, content: note };
            else next.push({ role: "assistant", content: note });
            return next;
          });
        },
      }, { screen: "chat", current_symbol: activeSymbol });
    },
    [messages, streaming, activeSymbol],
  );

  // Opened from a symbol/holding ("Ask the Analyst about SYM") → auto-send once.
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
        <View style={{ paddingHorizontal: space.lg, paddingBottom: space.sm, gap: 6 }}>
          <Txt variant="title" weight="800">Analyst</Txt>
          <Pill tone="warn">Research · not personalized advice</Pill>
        </View>

        {/* Messages */}
        <ScrollView
          ref={scrollRef}
          contentContainerStyle={{ padding: space.lg, gap: space.sm, flexGrow: 1 }}
          keyboardShouldPersistTaps="handled"
        >
          {messages.length === 0 ? (
            <View style={{ flex: 1, justifyContent: "center", gap: space.sm }}>
              <Txt tone="muted" variant="small" style={{ marginBottom: 4 }}>
                Ask about your holdings, a verdict, or a what-if. Try:
              </Txt>
              {SUGGESTIONS.map((s) => (
                <Pressable
                  key={s}
                  onPress={() => send(s)}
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
          ) : (
            messages.map((m, i) => <Bubble key={i} turn={m} t={t} />)
          )}
          {thinking ? (
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 4 }}>
              <ActivityIndicator color={t.accent} size="small" />
              <Txt variant="caption" tone="muted">The Analyst is thinking…</Txt>
            </View>
          ) : null}
        </ScrollView>

        {/* Composer */}
        <View
          style={{
            flexDirection: "row",
            alignItems: "flex-end",
            gap: 8,
            padding: space.md,
            paddingBottom: space.lg,
            borderTopColor: t.border,
            borderTopWidth: StyleSheet.hairlineWidth,
            backgroundColor: t.bg,
          }}
        >
          <TextInput
            value={input}
            onChangeText={setInput}
            placeholder="Ask the Analyst…"
            placeholderTextColor={t.muted}
            multiline
            style={{
              flex: 1,
              maxHeight: 120,
              backgroundColor: t.inputBg,
              borderColor: t.border,
              borderWidth: StyleSheet.hairlineWidth,
              borderRadius: radius.lg,
              paddingHorizontal: 14,
              paddingTop: 10,
              paddingBottom: 10,
              fontSize: fontSize.body,
              color: t.text,
            }}
          />
          <Pressable
            onPress={() => send(input)}
            disabled={!input.trim() || streaming}
            style={{
              backgroundColor: !input.trim() || streaming ? t.card2 : t.accent,
              borderRadius: radius.lg,
              paddingHorizontal: 16,
              paddingVertical: 12,
            }}
          >
            <Txt weight="800" style={{ color: !input.trim() || streaming ? t.muted : "#fff" }}>
              {streaming ? "…" : "Send"}
            </Txt>
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </Screen>
  );
}

function Bubble({ turn, t }: { turn: ChatTurn; t: ReturnType<typeof useTheme> }) {
  const isUser = turn.role === "user";
  return (
    <View
      style={{
        alignSelf: isUser ? "flex-end" : "flex-start",
        maxWidth: "88%",
        backgroundColor: isUser ? t.accent : t.card,
        borderColor: isUser ? t.accent : t.border,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.lg,
        paddingHorizontal: 14,
        paddingVertical: 10,
      }}
    >
      <Txt variant="small" style={{ color: isUser ? "#fff" : t.text, lineHeight: 21 }}>
        {turn.content || " "}
      </Txt>
    </View>
  );
}
