"use client";

/**
 * useSectionSpy — the board half of the unified analyst workspace.
 *
 * Mounts ONE IntersectionObserver over the board's `[data-section-id]` sections
 * (rendered by the shared `Section` shell) and writes the top-most one into the
 * command bus's `activeContext`. The chat rail reads that to tailor its quick
 * chips and ground its answers in "what the user is reading right now."
 *
 * Desktop-only: on mobile the rail is a drawer (not simultaneously visible), so
 * there's nothing to keep in sync — early return. rootMargin biases selection to
 * the section just below the sticky IdentityRow + TabBar; writes are rAF-batched.
 */

import { useEffect } from "react";
import { usePanelCommand, type SymbolTab } from "@/providers/PanelCommandProvider";
import { useIsMobile, BP } from "@/lib/useIsMobile";

export function useSectionSpy(
  symbol: string,
  tab: SymbolTab,
  containerRef: React.RefObject<HTMLElement | null>,
) {
  const { setActiveContext } = usePanelCommand();
  const isMobile = useIsMobile(BP.MD);

  useEffect(() => {
    if (isMobile) return;
    const container = containerRef.current;
    if (!container || !symbol) return;

    const visible = new Map<string, { top: number; label: string }>();
    let raf = 0;

    const flush = () => {
      raf = 0;
      let best: { id: string; top: number; label: string } | null = null;
      for (const [id, v] of visible) {
        if (!best || v.top < best.top) best = { id, top: v.top, label: v.label };
      }
      if (best) {
        setActiveContext({ symbol, tab, sectionId: best.id, sectionLabel: best.label });
      }
    };

    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const el = e.target as HTMLElement;
          const id = el.dataset.sectionId;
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

    // Observe current sections. (Re-runs on tab/symbol change; the main board
    // sections render synchronously with the tab, so a single pass suffices.)
    container.querySelectorAll<HTMLElement>("[data-section-id]").forEach((n) => io.observe(n));

    return () => {
      io.disconnect();
      if (raf) cancelAnimationFrame(raf);
    };
  }, [symbol, tab, isMobile, setActiveContext, containerRef]);
}
