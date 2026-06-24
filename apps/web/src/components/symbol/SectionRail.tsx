"use client";

/**
 * SectionRail — the section nav for the single flowing research brief.
 *
 * Replaces the old TabBar: instead of switching tab bodies, the page is ONE
 * scroll and this sticky strip jumps between sections + highlights the section
 * currently in view (driven by `useSectionSpy` → `activeContext.sectionId`).
 * Sticks flush to the very top of the stage (top:0) — the identity row above
 * scrolls away rather than reserving a band, so there's no transparent gap; the
 * rail's bottom aligns with the chat panel's header divider on the left.
 */

import React from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";

export type RailSection = { id: string; label: string };

export const RAIL_SECTIONS: RailSection[] = [
  { id: "overview", label: "Overview" },
  { id: "why", label: "Why" },
  { id: "valuation", label: "Valuation" },
  { id: "quality", label: "Quality" },
  { id: "next", label: "What's next" },
  // Sources renders only when an evidence ledger is present (SymbolPage gates
  // it). The scroll-spy simply never activates this entry on rows without it.
  { id: "sources", label: "Sources" },
];

const STICKY_TOP = "0px";

// Set while a programmatic rail jump is animating. The scroll-spy
// (`useSectionSpy`) reads this to avoid writing the sections a smooth scroll
// passes THROUGH — which overwrote the clicked section's underline and read as
// the rail lagging on the previous section. ES-module live binding, so the spy
// sees updates. Window covers scrollToSection's re-scroll loop + animation.
export let programmaticScrollUntil = 0;

export function scrollToSection(id: string) {
  if (typeof document === "undefined") return;
  programmaticScrollUntil = Date.now() + 800;
  // Scope to the brief that's actually on screen: AppLayout renders a parallel
  // mobile content tree, so prefer the anchor whose offsetParent is set (null
  // under a display:none ancestor) before falling back to the first match.
  const matches = Array.from(
    document.querySelectorAll<HTMLElement>(`[data-rail-section="${id}"]`),
  );
  const el = matches.find((n) => n.offsetParent !== null) ?? matches[0];
  if (!el) return;

  // Why the first click used to no-op: a single scrollIntoView computes its
  // destination at call time, but the target keeps MOVING right after — the
  // hero chart/cards settle on first paint and the lazy sections (Quality /
  // What's next) mount on approach, both of which shift the anchor. The scroll
  // then lands where the section *was*, reading as "nothing happened"; a second
  // click worked because layout had settled.
  //
  // Fix: re-pin the section to the top instantly a few times over a short
  // window so it converges no matter how the layout shifts. Instant ("auto")
  // rather than smooth because (a) mixing a smooth animation with mid-flight
  // re-pins overshoots while a lazy section grows, and (b) smooth scroll is a
  // no-op under reduced-motion / Next route-transition disable / some embedded
  // webviews — auto lands reliably everywhere. Bail the instant the user takes
  // over the scroll so we never fight a deliberate gesture.
  const align = () => el.scrollIntoView({ behavior: "auto", block: "start" });
  align();
  let ticks = 0;
  let timer = 0;
  const stop = () => {
    if (timer) window.clearInterval(timer);
    window.removeEventListener("wheel", stop);
    window.removeEventListener("touchstart", stop);
    window.removeEventListener("keydown", stop);
  };
  timer = window.setInterval(() => {
    align();
    if (++ticks >= 5) stop();
  }, 120);
  window.addEventListener("wheel", stop, { passive: true });
  window.addEventListener("touchstart", stop, { passive: true });
  window.addEventListener("keydown", stop);
}

export function SectionRail() {
  const { activeContext, setActiveContext } = usePanelCommand();
  const current = activeContext?.sectionId ?? "overview";

  return (
    <div
      role="tablist"
      aria-label="Research sections"
      style={{
        display: "flex",
        gap: 2,
        padding: "2px 0 4px",
        background: "var(--bg)",
        position: "sticky",
        top: STICKY_TOP,
        zIndex: 4,
        borderBottom: "1px solid var(--border-soft, var(--border))",
        overflowX: "auto",
        scrollbarWidth: "none",
      }}
    >
      {RAIL_SECTIONS.map((s) => {
        const active = current === s.id;
        return (
          <button
            key={s.id}
            type="button"
            aria-current={active}
            onClick={() => {
              // Move the "you are here" underline immediately rather than
              // waiting for the scroll-spy to catch up after the smooth scroll
              // (which read as the rail lagging on the previous section).
              if (activeContext) {
                setActiveContext({ ...activeContext, sectionId: s.id, sectionLabel: s.label });
              }
              scrollToSection(s.id);
            }}
            style={{
              background: "transparent",
              border: "none",
              padding: "6px 14px",
              fontSize: "0.84rem",
              fontWeight: active ? 700 : 500,
              color: active ? "var(--text)" : "var(--muted)",
              cursor: "pointer",
              position: "relative",
              fontFamily: "inherit",
              whiteSpace: "nowrap",
              letterSpacing: "-0.01em",
              transition: "color 120ms ease",
            }}
          >
            {s.label}
            {active && (
              <span
                aria-hidden
                style={{
                  position: "absolute",
                  left: 8,
                  right: 8,
                  bottom: -1,
                  height: 2,
                  background: "var(--accent)",
                  borderRadius: 2,
                }}
              />
            )}
          </button>
        );
      })}
    </div>
  );
}

// ── Hash back-compat ─────────────────────────────────────────────────────
// Map legacy tab hashes (#symbol/NVDA/valuation, bare #valuation, and the
// retired #scenarios/#risks/#financials) → flowing section ids so old deep
// links still land on the right place.
const SYMBOL_HASH_PREFIX = "symbol/";
const HASH_TO_SECTION: Record<string, string> = {
  thesis: "why",
  scenarios: "why",
  risks: "next",
  valuation: "valuation",
  quality: "quality",
  financials: "quality",
  catalysts: "next",
  overview: "overview",
  why: "why",
  next: "next",
};

export function readSectionFromHash(hash: string): string | null {
  const raw = (hash || "").replace(/^#/, "").toLowerCase();
  if (raw.startsWith(SYMBOL_HASH_PREFIX)) {
    const seg = raw.slice(SYMBOL_HASH_PREFIX.length).split("/")[1];
    return seg ? (HASH_TO_SECTION[seg] ?? null) : null;
  }
  return HASH_TO_SECTION[raw] ?? null;
}
