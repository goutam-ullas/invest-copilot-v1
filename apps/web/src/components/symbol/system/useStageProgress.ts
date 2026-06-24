"use client";

import { useEffect, useRef, useState } from "react";

/**
 * useStageProgress — 0..1 of how far a ScrollStage's box has travelled through
 * the sticky band. 0 = the stage top just reached the band; 1 = the stage
 * bottom has scrolled up to the band. Lets a sticky figure morph continuously
 * as the prose scrolls (the "reading is playing" beat).
 *
 * rAF-coalesced + passive; listens with `capture: true` so it catches the
 * scroll inside `.contentZone` (which doesn't bubble to window). Disabled
 * (returns 0, no listener) when `enabled` is false — i.e. on mobile/stacked,
 * or for figures that swap discretely and don't need progress.
 */
export function useStageProgress(
  ref: React.RefObject<HTMLElement | null>,
  enabled = true,
  stickyTop = 56,
): number {
  const [progress, setProgress] = useState(0);
  const rafRef = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    const el = ref.current;
    if (!el || typeof window === "undefined") return;

    const measure = () => {
      rafRef.current = 0;
      const r = el.getBoundingClientRect();
      // Travel distance = stage height minus the visible band height below the
      // sticky chrome. Guard against tiny/zero stages.
      const band = Math.max(1, window.innerHeight - stickyTop);
      const total = Math.max(1, r.height - band);
      const p = (stickyTop - r.top) / total;
      setProgress(p < 0 ? 0 : p > 1 ? 1 : p);
    };
    const onScroll = () => {
      if (rafRef.current) return;
      rafRef.current = requestAnimationFrame(measure);
    };

    measure();
    // capture:true → catch scrolls from the inner `.contentZone` scroll
    // container (scroll events don't bubble, but they do capture).
    window.addEventListener("scroll", onScroll, { passive: true, capture: true });
    window.addEventListener("resize", onScroll, { passive: true });
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      window.removeEventListener("scroll", onScroll, { capture: true } as EventListenerOptions);
      window.removeEventListener("resize", onScroll);
    };
  }, [ref, enabled, stickyTop]);

  return enabled ? progress : 0;
}
