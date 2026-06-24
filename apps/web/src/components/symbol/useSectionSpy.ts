"use client";

/**
 * useSectionSpy — the board half of the unified analyst workspace.
 *
 * Mounts ONE IntersectionObserver over the flowing brief's `[data-rail-section]`
 * anchors (the 5 sections: overview/why/valuation/quality/next) and writes the
 * top-most one into the command bus's `activeContext`. The SectionRail reads it
 * to highlight the current section; the chat rail reads it to ground answers in
 * "what the user is reading right now."
 *
 * Desktop-only: on mobile the chat rail is a drawer (not simultaneously
 * visible). rootMargin biases selection to the section just below the sticky
 * IdentityRow + SectionRail; writes are rAF-batched. Re-runs when `ready` flips
 * (the brief's sections mount after the loading/pending early-returns clear).
 */

import { useEffect } from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { useIsMobile, BP } from "@/lib/useIsMobile";
import { programmaticScrollUntil } from "./SectionRail";

export function useSectionSpy(
  symbol: string,
  containerRef: React.RefObject<HTMLElement | null>,
  ready: boolean,
) {
  const { setActiveContext } = usePanelCommand();
  const isMobile = useIsMobile(BP.MD);

  useEffect(() => {
    if (isMobile || !ready) return;
    const container = containerRef.current;
    if (!container || !symbol) return;

    const visible = new Map<string, { top: number; label: string }>();
    let raf = 0;
    let trailingTimer = 0;

    const flush = () => {
      raf = 0;
      let best: { id: string; top: number; label: string } | null = null;
      for (const [id, v] of visible) {
        if (!best || v.top < best.top) best = { id, top: v.top, label: v.label };
      }
      if (!best) return;
      // While a rail jump is animating, don't write the sections the smooth
      // scroll passes THROUGH — that overwrote the clicked section's underline
      // and read as the rail lagging. Re-check just after the window so the
      // landed section still wins even if no further intersection events fire.
      if (Date.now() < programmaticScrollUntil) {
        if (!trailingTimer) {
          trailingTimer = window.setTimeout(() => {
            trailingTimer = 0;
            if (!raf) raf = requestAnimationFrame(flush);
          }, Math.max(0, programmaticScrollUntil - Date.now()) + 60);
        }
        return;
      }
      setActiveContext({ symbol, tab: "thesis", sectionId: best.id, sectionLabel: best.label });
    };

    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const el = e.target as HTMLElement;
          const id = el.dataset.railSection;
          if (!id) continue;
          if (e.isIntersecting) {
            visible.set(id, { top: e.boundingClientRect.top, label: el.dataset.sectionLabel || id });
          } else {
            visible.delete(id);
          }
        }
        if (!raf) raf = requestAnimationFrame(flush);
      },
      { rootMargin: "-96px 0px -55% 0px", threshold: 0 },
    );

    container.querySelectorAll<HTMLElement>("[data-rail-section]").forEach((n) => io.observe(n));

    return () => {
      io.disconnect();
      if (raf) cancelAnimationFrame(raf);
      if (trailingTimer) window.clearTimeout(trailingTimer);
    };
  }, [symbol, ready, isMobile, setActiveContext, containerRef]);
}
