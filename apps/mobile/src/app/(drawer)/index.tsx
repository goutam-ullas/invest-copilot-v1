/**
 * Home — the conversation-first landing (Claude-style).
 *
 * The app opens here: a warm serif greeting, the Dawo wordmark, a prominent
 * rounded composer, and a few quick-action chips. Submitting the composer or
 * tapping a chip opens the full conversation at /chat. Everything else (Today,
 * Portfolio, Opportunities, Settings) lives one tap away in the drawer.
 */
import { useState } from "react";
import { View, ScrollView, KeyboardAvoidingView, Platform } from "react-native";
import { useRouter } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import { fontSize, space } from "@dawo/tokens";
import { Screen, Txt, Composer, useTheme } from "../../ui";
import { useAuth } from "../../auth/AuthProvider";

const QUICK_CHIPS = [
  "Review my portfolio",
  "Research a stock",
  "What changed today",
  "Find an idea",
];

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
          <View style={{ alignItems: "center", marginBottom: space.xl }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: space.md }}>
              <Ionicons name="sparkles" size={22} color={t.accentText} />
              <Txt variant="title" weight="700" serif>Dawo</Txt>
            </View>
            <Txt
              serif
              style={{ fontSize: fontSize.display, lineHeight: fontSize.display * 1.2, textAlign: "center" }}
            >
              {greeting}
            </Txt>
          </View>

          {/* Composer + quick chips */}
          <Composer
            value={input}
            onChangeText={setInput}
            onSubmit={go}
            placeholder="Ask about your portfolio, a stock, or a what-if…"
            chips={QUICK_CHIPS}
            onChipPress={go}
          />
        </ScrollView>
      </KeyboardAvoidingView>
    </Screen>
  );
}
