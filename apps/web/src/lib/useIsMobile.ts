"use client";

import { useEffect, useState } from "react";

/**
 * Mobile breakpoint — matches Tailwind's `sm` (640px). Below this we
 * collapse multi-column grids on the symbol-detail page to avoid
 * crushed content + horizontal scroll on 375px viewports.
 *
 * Keep in sync with any CSS media-query @media rules that share this
 * threshold (e.g. `ScenarioAnalysisPanel.tsx:175` will be aligned
 * during Phase R1 to remove the 720px split).
 */
export const BREAKPOINT_MOBILE = 640;

/**
 * Returns true when `window.innerWidth < BREAKPOINT_MOBILE`. SSR-safe
 * (returns false during server render so the desktop layout is the
 * initial paint; the first client-side effect then corrects to the
 * actual width).
 *
 * Debounces resize events to one re-render per animation frame so
 * rapidly-resizing windows don't thrash. Cleans up the listener on
 * unmount.
 *
 * Usage:
 *   const isMobile = useIsMobile();
 *   const gridCols = isMobile ? "1fr" : "repeat(3, minmax(0, 1fr))";
 */
export function useIsMobile(breakpoint: number = BREAKPOINT_MOBILE): boolean {
  // SSR-safe default: false on the server so desktop renders first
  // (avoids hydration mismatch when the page is statically generated).
  const [isMobile, setIsMobile] = useState<boolean>(false);

  useEffect(() => {
    if (typeof window === "undefined") return;

    let frame = 0;
    const check = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        setIsMobile(window.innerWidth < breakpoint);
      });
    };

    // Initial sync — runs on mount so we correct the SSR default
    check();
    window.addEventListener("resize", check, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", check);
    };
  }, [breakpoint]);

  return isMobile;
}
