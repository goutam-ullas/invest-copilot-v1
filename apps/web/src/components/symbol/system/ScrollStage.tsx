"use client";

/**
 * ScrollStage — the hybrid-scrollytelling shell for the Living Brief.
 *
 * A section's prose splits into `beats` that scroll in the left column while a
 * single `figure` stays PINNED on the right (CSS `position: sticky`) and can
 * morph per active beat + scroll progress — "reading is playing." Below
 * `stackBelowPx` it degrades to a stacked figure-then-prose column (no sticky,
 * no observers) so it stays clean on mobile.
 *
 * Coexistence with the rail scroll-spy (`useSectionSpy`) is by construction:
 *   • it observes `[data-beat]` (sub-section), NEVER `[data-rail-section]`;
 *   • it writes LOCAL React state only, never the command bus;
 *   • it honors `programmaticScrollUntil` (from SectionRail) so a rail jump
 *     doesn't strobe the figure through intermediate beats.
 * So the rail still tracks "Valuation" while the stage tracks "which beat".
 */

import React, { useEffect, useRef, useState } from "react";
import { useIsMobile, BP } from "@/lib/useIsMobile";
import { programmaticScrollUntil } from "../SectionRail";
import { useStageProgress } from "./useStageProgress";

export type ScrollBeat = { id: string; content: React.ReactNode };

export type ScrollStageProps = {
  beats: ScrollBeat[];
  /** Render the sticky figure for the active beat. Pure fn of beat id +
   *  progress (0..1 through the stage) so the figure can morph as you read. */
  figure: (activeBeatId: string, progress: number) => React.ReactNode;
  /** px below the viewport top the figure pins to (clears the sticky rail). */
  stickyTop?: number;
  /** Below this width → stacked figure-then-prose, no sticky/observers. */
  stackBelowPx?: number;
  /** Desktop grid columns (prose | figure). */
  cols?: string;
  /** Whether the figure needs continuous scroll progress (else skip the hook). */
  trackProgress?: boolean;
  onBeatChange?: (id: string) => void;
};

export function ScrollStage({
  beats,
  figure,
  stickyTop = 56,
  stackBelowPx = BP.STAGE,
  cols = "1fr minmax(300px, 0.8fr)",
  trackProgress = false,
  onBeatChange,
}: ScrollStageProps) {
  const stacked = useIsMobile(stackBelowPx);
  const stageRef = useRef<HTMLDivElement>(null);
  const [activeId, setActiveId] = useState<string>(beats[0]?.id ?? "");
  const progress = useStageProgress(stageRef, trackProgress && !stacked, stickyTop);

  // Side-effect on active-beat change kept out of the state updater (StrictMode-safe).
  useEffect(() => {
    if (activeId) onBeatChange?.(activeId);
  }, [activeId, onBeatChange]);

  // Active-beat tracking (desktop only). One IO over [data-beat], top-most-past-
  // the-band wins — the same selection `useSectionSpy` uses. Local state only.
  useEffect(() => {
    if (stacked) return;
    const stageEl = stageRef.current;
    if (!stageEl) return;

    const visible = new Map<string, number>();
    let raf = 0;
    let trailing = 0;

    const flush = () => {
      raf = 0;
      let best: { id: string; top: number } | null = null;
      for (const [id, top] of visible) {
        if (!best || top < best.top) best = { id, top };
      }
      if (!best) return;
      // Don't track the beats a rail jump scrolls THROUGH (same guard the
      // section-spy uses); re-check just after the window so the landed beat wins.
      if (Date.now() < programmaticScrollUntil) {
        if (!trailing) {
          trailing = window.setTimeout(() => {
            trailing = 0;
            if (!raf) raf = requestAnimationFrame(flush);
          }, Math.max(0, programmaticScrollUntil - Date.now()) + 60);
        }
        return;
      }
      const id = best.id;
      setActiveId((prev) => (prev === id ? prev : id));
    };

    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const id = (e.target as HTMLElement).dataset.beat;
          if (!id) continue;
          if (e.isIntersecting) visible.set(id, e.boundingClientRect.top);
          else visible.delete(id);
        }
        if (!raf) raf = requestAnimationFrame(flush);
      },
      // Bias selection to the band just below the sticky chrome (rail + figure top).
      { rootMargin: `-${stickyTop + 80}px 0px -45% 0px`, threshold: 0 },
    );

    stageEl.querySelectorAll<HTMLElement>("[data-beat]").forEach((n) => io.observe(n));
    return () => {
      io.disconnect();
      if (raf) cancelAnimationFrame(raf);
      if (trailing) window.clearTimeout(trailing);
    };
  }, [stacked, stickyTop, beats.length]);

  // ── Stacked (mobile): figure-then-prose per beat, no sticky, no observers ──
  if (stacked) {
    return (
      <div ref={stageRef} style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        {beats.map((b) => (
          <div key={b.id}>
            <div style={{ marginBottom: 12 }}>{figure(b.id, 0)}</div>
            {b.content}
          </div>
        ))}
      </div>
    );
  }

  // ── Desktop: prose beats (left) + sticky figure (right) ──
  return (
    <div ref={stageRef} style={{ display: "grid", gridTemplateColumns: cols, gap: 28, alignItems: "start" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 28, minWidth: 0 }}>
        {beats.map((b) => (
          <div key={b.id} data-beat={b.id} style={{ scrollMarginTop: stickyTop + 12 }}>
            {b.content}
          </div>
        ))}
      </div>
      <div className="rd-motion" style={{ position: "sticky", top: stickyTop, alignSelf: "start", minWidth: 0 }}>
        {figure(activeId, progress)}
      </div>
    </div>
  );
}
