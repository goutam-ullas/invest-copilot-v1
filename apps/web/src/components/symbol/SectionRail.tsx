"use client";

/**
 * SectionRail — the section nav for the single flowing research brief.
 *
 * Replaces the old TabBar: instead of switching tab bodies, the page is ONE
 * scroll and this sticky strip jumps between sections + highlights the section
 * currently in view (driven by `useSectionSpy` → `activeContext.sectionId`).
 * Same sticky position as the old tab bar (flush under the IdentityRow).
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
];

const STICKY_TOP = "var(--sticky-identity-h, 42px)";

export function scrollToSection(id: string) {
  if (typeof document === "undefined") return;
  const el = document.querySelector(`[data-rail-section="${id}"]`);
  el?.scrollIntoView({ behavior: "smooth", block: "start" });
}

export function SectionRail() {
  const { activeContext } = usePanelCommand();
  const current = activeContext?.sectionId ?? "overview";

  return (
    <div
      role="tablist"
      aria-label="Research sections"
      style={{
        display: "flex",
        gap: 2,
        padding: "4px 0",
        background: "var(--bg)",
        position: "sticky",
        top: STICKY_TOP,
        zIndex: 4,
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
            onClick={() => scrollToSection(s.id)}
            style={{
              background: "transparent",
              border: "none",
              padding: "10px 14px",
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
