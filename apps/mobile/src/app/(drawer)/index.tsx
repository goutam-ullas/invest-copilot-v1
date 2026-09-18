/**
 * Home — the conversation-first landing (Claude-style).
 *
 * The app opens here: a warm serif greeting, the Dawo wordmark, a one-line
 * "Today" pulse (tap → the Today brief), a prominent rounded composer, and a
 * few quick-action chips. Submitting the composer or tapping a chip opens the
 * full conversation at /chat. Everything else (Portfolio, Plan, Research,
 * Today, Settings) lives one tap away in the drawer.
 */
import { useState } from "react";
import { View, Text, Pressable, ScrollView, KeyboardAvoidingView, Platform, StyleSheet } from "react-native";
import { useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import { useQuery } from "@tanstack/react-query";
import { getMorningBrief } from "@dawo/core";
import { fontSize, radius, space, type ThemeTokens } from "@dawo/tokens";
import { Screen, Txt, Composer, useTheme } from "../../ui";
import { useAuth } from "../../auth/AuthProvider";

const QUICK_CHIPS = [
  "Review my portfolio",
  "What does my largest position assume?",
  "Build a tax-aware path",
  "Research NVDA",
];

// Pulse vocabulary mirrors today.tsx / the web Today surface.
const PULSE_LABEL: Record<string, string> = { strong: "On track", steady: "Steady", attention: "Needs a look" };
const pulseTone = (t: ThemeTokens, p?: string) =>
  p === "strong" ? t.toneGood : p === "attention" ? t.toneBad : t.toneWarn;
const pct = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;

function firstNameFromSession(session: ReturnType<typeof useAuth>["session"]): string {
  const meta = (session?.user?.user_metadata ?? {}) as Record<string, unknown>;
  const full = (meta.full_name || meta.name || "") as string;
  const base = full || (session?.user?.email ?? "").split("@")[0] || "";
  const first = base.trim().split(/[\s.]+/)[0] || "";
  return first ? first.charAt(0).toUpperCase() + first.slice(1) : "";
}

function partOfDay(): string {
  const h = new Date().getHours();
  if (h < 12) return "Morning";
  if (h < 18) return "Afternoon";
  return "Evening";
}

export default function HomeScreen() {
  const t = useTheme();
  const router = useRouter();
  const { session } = useAuth();
  const [input, setInput] = useState("");

  // Shared query key with today.tsx → dedupes, no extra network.
  const briefQ = useQuery({ queryKey: ["brief", "morning"], queryFn: () => getMorningBrief() });
  const brief = briefQ.data;
  const briefUsable = !!brief && brief.ok && !brief.empty && !brief.skipped;
  const mover = brief?.portfolio_recap?.top_movers?.[0];
  const dash = brief?.thesis_dashboard;
  const atRisk = Array.isArray(dash)
    ? dash.filter((d) => d.status === "threatened" || d.status === "watch").length
    : 0;

  const name = firstNameFromSession(session);
  const greeting = name ? `${partOfDay()}, ${name}` : `Good ${partOfDay().toLowerCase()}`;

  const go = (text: string) => {
    const q = text.trim();
    if (!q) return;
    setInput("");
    router.push(`/chat?ask=${encodeURIComponent(q)}`);
  };

  return (
    <Screen edges={[]}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={Platform.OS === "ios" ? 64 : 0}
      >
        <ScrollView
          contentContainerStyle={{
            flexGrow: 1,
            justifyContent: "center",
            paddingHorizontal: space.lg,
            paddingVertical: space.xxl,
          }}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          {/* Wordmark + greeting */}
          <View style={{ alignItems: "center", marginBottom: space.lg }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: space.md }}>
              <Ionicons name="sparkles" size={22} color={t.accentText} />
              <Txt variant="title" weight="700" serif>Dawo</Txt>
            </View>
            <Txt variant="caption" tone="muted" style={{ textAlign: "center", marginBottom: space.sm }}>
              Investment research that shows its work.
            </Txt>
            <Txt
              serif
              style={{ fontSize: fontSize.display, lineHeight: fontSize.display * 1.2, textAlign: "center" }}
            >
              {greeting}
            </Txt>
          </View>

          {/* Dawo's authored read of the day (above the pulse pill) */}
          {briefUsable && brief?.narrative?.headline ? (
            <Txt
              variant="small"
              tone="muted"
              numberOfLines={2}
              style={{ textAlign: "center", marginBottom: space.sm, paddingHorizontal: space.sm }}
            >
              {brief.narrative.headline}
            </Txt>
          ) : null}

          {/* One-line Today pulse — tap → the Today brief */}
          {briefUsable ? (
            <Pressable
              onPress={() => router.push("/today")}
              accessibilityRole="button"
              accessibilityLabel="Open Today"
              style={({ pressed }) => ({
                flexDirection: "row", alignItems: "center", gap: 8,
                alignSelf: "center", maxWidth: "100%",
                paddingVertical: 8, paddingHorizontal: 14, marginBottom: space.lg,
                borderRadius: radius.pill, borderWidth: StyleSheet.hairlineWidth,
                borderColor: t.borderSoft, backgroundColor: t.card,
                opacity: pressed ? 0.6 : 1,
              })}
            >
              <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: pulseTone(t, brief?.pulse) }} />
              <Text style={{ flexShrink: 1, fontSize: fontSize.small, color: t.text }} numberOfLines={1}>
                <Text style={{ fontWeight: "700" }}>{PULSE_LABEL[brief?.pulse ?? ""] ?? "Today"}</Text>
                {mover ? (
                  <Text style={{ color: t.muted }}>
                    {"  ·  "}
                    <Text style={{ color: t.text, fontWeight: "600" }}>{mover.symbol}</Text>
                    <Text style={{ color: (mover.change_pct ?? 0) >= 0 ? t.toneGood : t.toneBad, fontWeight: "700" }}>
                      {" " + pct(mover.change_pct ?? 0)}
                    </Text>
                  </Text>
                ) : null}
                {atRisk > 0 ? <Text style={{ color: t.muted }}>{`  ·  ${atRisk} to review`}</Text> : null}
              </Text>
              <Ionicons name="chevron-forward" size={14} color={t.muted} />
            </Pressable>
          ) : null}

          {/* Composer + quick chips */}
          <Composer
            value={input}
            onChangeText={setInput}
            onSubmit={go}
            placeholder="Ask about your portfolio, a ticker, or a tax-aware path…"
            chips={QUICK_CHIPS}
            onChipPress={go}
          />
        </ScrollView>
      </KeyboardAvoidingView>
    </Screen>
  );
}
