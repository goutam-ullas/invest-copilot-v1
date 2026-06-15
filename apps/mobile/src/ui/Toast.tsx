import React, { createContext, useCallback, useContext, useState } from "react";
import { View, Pressable, StyleSheet } from "react-native";
import Animated, { FadeInUp, FadeOutUp } from "react-native-reanimated";
import { radius, space, fontSize } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt } from "./primitives";

type ToastType = "info" | "success" | "error";

type ToastState = { message: string; type: ToastType; id: number } | null;

type ToastContextValue = {
  show: (message: string, type?: ToastType) => void;
};

const ToastContext = createContext<ToastContextValue>({ show: () => {} });

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toast, setToast] = useState<ToastState>(null);
  const t = useTheme();

  const show = useCallback((message: string, type: ToastType = "info") => {
    const id = Date.now();
    setToast({ message, type, id });
    setTimeout(() => setToast((cur) => (cur?.id === id ? null : cur)), 3000);
  }, []);

  const bgColor = toast?.type === "error" ? t.toneBadBg
    : toast?.type === "success" ? t.toneGoodBg
    : t.toneInfoBg;
  const borderColor = toast?.type === "error" ? t.toneBadBorder
    : toast?.type === "success" ? t.toneGoodBorder
    : t.toneInfoBorder;
  const textTone = toast?.type === "error" ? "bad"
    : toast?.type === "success" ? "good"
    : "info" as const;

  return (
    <ToastContext.Provider value={{ show }}>
      {children}
      {toast ? (
        <Animated.View
          entering={FadeInUp.duration(250)}
          exiting={FadeOutUp.duration(200)}
          style={[styles.toast, { backgroundColor: bgColor, borderColor }]}
        >
          <Pressable onPress={() => setToast(null)}>
            <Txt variant="label" weight="600" tone={textTone}>{toast.message}</Txt>
          </Pressable>
        </Animated.View>
      ) : null}
    </ToastContext.Provider>
  );
}

const styles = StyleSheet.create({
  toast: {
    position: "absolute",
    top: 60,
    left: space.lg,
    right: space.lg,
    paddingVertical: space.md,
    paddingHorizontal: space.lg,
    borderRadius: radius.md,
    borderWidth: StyleSheet.hairlineWidth,
    zIndex: 9999,
    alignItems: "center",
  },
});
