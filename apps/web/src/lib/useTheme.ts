"use client";
import { useState, useEffect, useCallback } from "react";

export type Theme = "dark" | "light" | "system";

function osPrefersDark(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia
    && window.matchMedia("(prefers-color-scheme: dark)").matches;
}
function resolve(pref: Theme): "dark" | "light" {
  return pref === "system" ? (osPrefersDark() ? "dark" : "light") : pref;
}

export function useTheme() {
  // In-app default is "system" (follow the OS). The marketing landing stays
  // light via the root bootstrap script in layout.tsx (logged-out → light).
  // A stored explicit choice always wins.
  const [theme, setThemeState] = useState<Theme>("system");

  useEffect(() => {
    const stored = localStorage.getItem("dawo_theme") as Theme | null;
    const pref: Theme = stored === "light" || stored === "dark" || stored === "system" ? stored : "system";
    setThemeState(pref);
    document.documentElement.dataset.theme = resolve(pref);
  }, []);

  // When following the OS, react to OS theme changes live.
  useEffect(() => {
    if (theme !== "system" || typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const handler = () => { document.documentElement.dataset.theme = osPrefersDark() ? "dark" : "light"; };
    mq.addEventListener("change", handler);
    return () => mq.removeEventListener("change", handler);
  }, [theme]);

  const setTheme = useCallback((t: Theme) => {
    setThemeState(t);
    document.documentElement.dataset.theme = resolve(t);
    localStorage.setItem("dawo_theme", t);
  }, []);

  return { theme, setTheme } as const;
}
