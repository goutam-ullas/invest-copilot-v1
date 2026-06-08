/**
 * Theme context backed by @dawo/tokens (the shared design-system v2 tokens).
 * Mirrors the web's light/dark behavior; defaults to the device color scheme
 * and will later read a persisted `dawo_theme` override (P2).
 */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Appearance, useColorScheme } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { darkTheme, lightTheme, type ThemeTokens } from "@dawo/tokens";

const THEME_KEY = "dawo_theme";

type ThemeMode = "light" | "dark" | "system";

type ThemeContextValue = {
  theme: ThemeTokens;
  mode: ThemeMode;
  setMode: (m: ThemeMode) => void;
};

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const system = useColorScheme(); // 'light' | 'dark' | null
  const [mode, setModeState] = useState<ThemeMode>("system");

  // Restore the persisted override on launch (P2 → done).
  useEffect(() => {
    AsyncStorage.getItem(THEME_KEY).then((v) => {
      if (v === "light" || v === "dark" || v === "system") setModeState(v);
    }).catch(() => { /* fall back to system */ });
  }, []);

  const setMode = useCallback((m: ThemeMode) => {
    setModeState(m);
    AsyncStorage.setItem(THEME_KEY, m).catch(() => { /* non-critical */ });
  }, []);

  // Drive the NATIVE color scheme so iOS chrome (header + bottom-tab-bar blur
  // material, action sheets, keyboard) follows our app theme rather than the
  // device. Without this, forcing the app to light on a dark device (or vice
  // versa) leaves the header/tab bar black. null = follow the device.
  useEffect(() => {
    // 'unspecified' clears the override → follow the device.
    Appearance.setColorScheme(mode === "system" ? "unspecified" : mode);
  }, [mode]);

  const value = useMemo<ThemeContextValue>(() => {
    const resolved = mode === "system" ? (system ?? "dark") : mode;
    return { theme: resolved === "light" ? lightTheme : darkTheme, mode, setMode };
  }, [mode, system, setMode]);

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
