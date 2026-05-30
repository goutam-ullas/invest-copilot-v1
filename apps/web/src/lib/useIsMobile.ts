"use client";

import { useEffect, useState } from "react";
import { BP, BREAKPOINT_MOBILE as BP_MOBILE } from "./breakpoints";

/**
 * Mobile breakpoint — matches Tailwind's `sm` (640px). Below this we
 * collapse multi-column grids on the symbol-detail page to avoid
 * crushed content + horizontal scroll on 375px viewports.
 *
 * Path B2 (2026-05-17): now sourced from `lib/breakpoints.ts` which
 * holds the canonical tier map (XS=380, SM=640, MD=768, LG=1024).
 * Existing callers continue to import `BREAKPOINT_MOBILE` from here;
 * new code should reach for `BP.SM` directly.
 */
export const BREAKPOINT_MOBILE = BP_MOBILE;
// Re-export so single-import sites can grab the tier map too.
export { BP } from "./breakpoints";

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
    // Debounced handler for the resize stream — coalesces rapid
    // resize events to one re-render per animation frame.
    const check = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        setIsMobile(window.innerWidth < breakpoint);
      });
    };

    // Initial sync — runs on mount so we correct the SSR default.
    // Done SYNCHRONOUSLY (not via rAF) so the correct layout paints on
    // the first client render. rAF can be throttled to never-fire in
    // backgrounded tabs / headless renderers, which previously left
    // this stuck on the desktop default and overflowed mobile tab bars.
    setIsMobile(window.innerWidth < breakpoint);
    window.addEventListener("resize", check, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", check);
    };
  }, [breakpoint]);

  return isMobile;
}
