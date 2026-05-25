"use client";

/**
 * ResearchTabs — top tab bar for the Research screen.
 *
 * Two tabs: `Stocks` (default) and `Macro`. Tab state is reflected
 * in the URL hash (`#research/macro`) so deep-linking + back/forward
 * work correctly.
 */

import React from "react";
import type { ResearchTab } from "@/lib/hashRoute";

type Props = {
  active: ResearchTab;
  onChange: (tab: ResearchTab) => void;
};

export function ResearchTabs({ active, onChange }: Props) {
  const tabs: { key: ResearchTab; label: string }[] = [
    { key: "stocks", label: "Stocks" },
    { key: "macro",  label: "Macro" },
    { key: "watchlist", label: "Watchlist" },
  ];
  return (
    <div
      role="tablist"
      aria-label="Research sections"
      style={{
        display: "flex",
        gap: 4,
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
        // Sticky-mask hack (2026-05-18): `.contentZone` has `padding-top`
        // *inside* its scroll viewport. Content scrolls into that padding
        // band, so a naive `top: 0` sticky pin lets content peek above
        // the tab strip. Pulling the ribbon up by `--content-pad-top`
        // (exposed by `.contentZone` and matched across responsive
        // overrides) and padding it back down keeps the visible tab
        // text in place while the solid background mask now covers the
        // padding-top zone too.
        padding: "calc(var(--content-pad-top, 24px) + 8px) 0 0",
        marginTop: "calc(var(--content-pad-top, 24px) * -1)",
        marginBottom: 0,
        position: "sticky",
        top: "calc(var(--content-pad-top, 24px) * -1)",
        background: "var(--bg, #0a0b0d)",
        zIndex: 20,
      }}
    >
      {tabs.map((t) => {
        const isActive = t.key === active;
        return (
          <button
            key={t.key}
            role="tab"
            aria-selected={isActive}
            onClick={() => onChange(t.key)}
            style={{
              background: "transparent",
              border: "none",
              padding: "10px 16px",
              fontSize: "0.86rem",
              fontWeight: isActive ? 700 : 500,
              color: isActive ? "var(--text, #e8eaed)" : "var(--muted, #9ca3af)",
              cursor: "pointer",
              position: "relative",
              fontFamily: "inherit",
              letterSpacing: "-0.01em",
            }}
          >
            {t.label}
            {isActive && (
              <span
                aria-hidden
                style={{
                  position: "absolute",
                  left: 8,
                  right: 8,
                  bottom: -1,
                  height: 2,
                  background: "var(--accent, #1A8FD4)",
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
