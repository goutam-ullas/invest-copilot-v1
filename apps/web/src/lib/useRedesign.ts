"use client";

/**
 * useRedesign — shared, hydration-safe read of the "Editorial Terminal"
 * redesign flag ([data-rd="1"] on <html>, set by the bootstrap script in
 * layout.tsx from NEXT_PUBLIC_REDESIGN or localStorage.dawo_redesign).
 *
 * Mirrors the inline `isRedesignOn()` checks in CopilotPanel / charts/theme.ts,
 * but as a hook so React components re-render once on mount when the flag is on.
 * Reading the attribute in an effect (not during render) keeps SSR markup
 * (flag-off) identical on first paint → no hydration mismatch; the flag-on
 * surface mounts immediately after.
 */

import { useEffect, useState } from "react";

export function isRedesignOn(): boolean {
  return typeof document !== "undefined" && document.documentElement.dataset.rd === "1";
}

export function useRedesign(): boolean {
  const [rd, setRd] = useState(false);
  useEffect(() => {
    setRd(isRedesignOn());
  }, []);
  return rd;
}
