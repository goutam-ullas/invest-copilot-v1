import { useCallback, useEffect, useMemo, useState } from "react";
import { KeyboardAvoidingView, Platform, StyleSheet, View } from "react-native";
import { useGlobalSearchParams, useRouter } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { space } from "@dawo/tokens";

import { Composer } from "./Composer";
import { useSetComposerBottomInset } from "./ComposerInset";
import { useTheme } from "./primitives";

function singleParam(value: unknown): string {
  if (Array.isArray(value)) return String(value[0] ?? "");
  return typeof value === "string" ? value : "";
}

export function GlobalChatComposer({ visible }: { visible: boolean }) {
  const t = useTheme();
  const router = useRouter();
  const params = useGlobalSearchParams();
  const insets = useSafeAreaInsets();
  const setComposerBottomInset = useSetComposerBottomInset();
  const [draft, setDraft] = useState("");

  const activeSymbol = useMemo(() => {
    const symbol = singleParam(params.ticker) || singleParam(params.symbol);
    return symbol.trim().toUpperCase();
  }, [params.ticker, params.symbol]);

  const placeholder = activeSymbol
    ? `Ask about ${activeSymbol}...`
    : "Ask about your portfolio or any ticker...";

  const submit = useCallback((text: string) => {
    const q = text.trim();
    if (!q) return;
    setDraft("");
    const symbolQuery = activeSymbol ? `&symbol=${encodeURIComponent(activeSymbol)}` : "";
    router.push(`/chat?ask=${encodeURIComponent(q)}${symbolQuery}`);
  }, [activeSymbol, router]);

  useEffect(() => {
    if (!visible) setComposerBottomInset(0);
  }, [setComposerBottomInset, visible]);

  if (!visible) return null;

  return (
    <KeyboardAvoidingView
      pointerEvents="box-none"
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      keyboardVerticalOffset={0}
      style={styles.shell}
    >
      <View
        onLayout={(event) => setComposerBottomInset(event.nativeEvent.layout.height)}
        style={[
          styles.bar,
          {
            backgroundColor: t.bg,
            borderTopColor: t.borderSoft,
            paddingBottom: Math.max(insets.bottom, space.sm),
          },
        ]}
      >
        <Composer
          value={draft}
          onChangeText={setDraft}
          onSubmit={submit}
          placeholder={placeholder}
          minHeight={52}
        />
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  shell: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    zIndex: 40,
  },
  bar: {
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: space.md,
    paddingTop: space.sm,
  },
});
