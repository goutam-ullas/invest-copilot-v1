"use client";
import { useState, useEffect, useCallback } from "react";

type Theme = "dark" | "light";

export function useTheme() {
  const [theme, setThemeState] = useState<Theme>("dark");

  useEffect(() => {
    const stored = localStorage.getItem("dawo_theme") as Theme | null;
    const current = stored && (stored === "light" || stored === "dark") ? stored : "dark";
    setThemeState(current);
    document.documentElement.dataset.theme = current;
  }, []);

  const setTheme = useCallback((t: Theme) => {
    setThemeState(t);
    document.documentElement.dataset.theme = t;
    localStorage.setItem("dawo_theme", t);
  }, []);

  return { theme, setTheme } as const;
}
