/**
 * Theme context backed by @dawo/tokens (the shared design-system v2 tokens).
 * Mirrors the web's light/dark behavior; defaults to the device color scheme
 * and will later read a persisted `dawo_theme` override (P2).
 */
import React, { createContext, useContext, useMemo, useState } from "react";
import { useColorScheme } from "react-native";
import { darkTheme, lightTheme, type ThemeTokens } from "@dawo/tokens";

type ThemeMode = "light" | "dark" | "system";

type ThemeContextValue = {
  theme: ThemeTokens;
  mode: ThemeMode;
  setMode: (m: ThemeMode) => void;
};

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const system = useColorScheme(); // 'light' | 'dark' | null
  const [mode, setMode] = useState<ThemeMode>("system");

  const value = useMemo<ThemeContextValue>(() => {
    const resolved = mode === "system" ? (system ?? "dark") : mode;
    return { theme: resolved === "light" ? lightTheme : darkTheme, mode, setMode };
  }, [mode, system]);

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeTokens {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used within <ThemeProvider>");
  return ctx.theme;
}

export function useThemeMode(): Pick<ThemeContextValue, "mode" | "setMode"> {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useThemeMode must be used within <ThemeProvider>");
  return { mode: ctx.mode, setMode: ctx.setMode };
}
