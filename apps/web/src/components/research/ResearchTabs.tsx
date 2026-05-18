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
  ];
  return (
    <div
      role="tablist"
      aria-label="Research sections"
      style={{
        display: "flex",
        gap: 4,
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
        // Pad the sticky bar so the strip masks the flex-gap above and
        // below it as content scrolls past — otherwise the 16px gap on
        // .researchScreen lets the next sibling peek through.
        padding: "8px 0 0",
        marginBottom: 0,
        position: "sticky",
        top: 0,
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
