"use client";

/**
 * TabBar — Phase 7 5-tab segmented control for the per-symbol page.
 *
 * Sits below the hero and becomes sticky at the top of the scroll area.
 * URL hash-synced so deep-linking and the browser back button work.
 *
 * PR1: only Thesis renders content (the existing SymbolCard body).
 * Valuation / Risks / Catalysts / Financials show a "coming soon"
 * placeholder until the dedicated tab components land in PR2/PR3.
 */

import React, { useEffect, useState } from "react";

export type SymbolTab =
  | "thesis"
  | "valuation"
  | "risks"
  | "catalysts"
  | "financials";

export const TABS: {
  key: SymbolTab;
  label: string;
  subtle?: string;
  comingSoon?: boolean;
}[] = [
  { key: "thesis", label: "Thesis" },
  { key: "valuation", label: "Valuation" },
  // Phase N1b — tab now surfaces both LA-authored downside (primary
  // risk + caveats) AND upside (key_opportunities_to_model) plus the
  // existing dual filing-extracted heatmaps. "Risks & opps" keeps the
  // label compact alongside the other one-word tab labels.
  { key: "risks", label: "Risks & opps" },
  { key: "catalysts", label: "Catalysts" },
  { key: "financials", label: "Financials" },
];

export type TabBarProps = {
  active: SymbolTab;
  onChange: (tab: SymbolTab) => void;
};

export function TabBar({ active, onChange }: TabBarProps) {
  return (
    <div
      role="tablist"
      aria-label="Symbol detail sections"
      style={{
        display: "flex",
        gap: 2,
        padding: "4px 0",
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
        background: "var(--bg, #0a0b0d)",
        position: "sticky",
        top: 44, // aligns with symbolDetailBackBar height
        zIndex: 4,
        overflowX: "auto",
        scrollbarWidth: "none",
      }}
    >
      {TABS.map((t) => (
        <TabButton key={t.key} tab={t} active={active === t.key} onClick={() => onChange(t.key)} />
      ))}
    </div>
  );
}

function TabButton({
  tab,
  active,
  onClick,
}: {
  tab: (typeof TABS)[number];
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      role="tab"
      aria-selected={active}
      onClick={onClick}
      style={{
        background: "transparent",
        border: "none",
        padding: "10px 16px",
        fontSize: "0.84rem",
        fontWeight: active ? 700 : 500,
        color: active
          ? "var(--text, #e8eaed)"
          : tab.comingSoon
          ? "var(--muted, #9ca3af)"
          : "var(--text, #e8eaed)",
        cursor: "pointer",
        position: "relative",
        fontFamily: "inherit",
        whiteSpace: "nowrap",
        letterSpacing: "-0.01em",
      }}
    >
      {tab.label}
      {tab.comingSoon && !active && (
        <span
          style={{
            marginLeft: 6,
            fontSize: "0.56rem",
            fontWeight: 600,
            color: "var(--accent-text, #1A8FD4)",
            background: "rgba(26,143,212,0.1)",
            padding: "1px 6px",
            borderRadius: 4,
            letterSpacing: "0.04em",
            textTransform: "uppercase",
            verticalAlign: "middle",
          }}
        >
          Soon
        </span>
      )}
      {active && (
        <span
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
}

// ---------------------------------------------------------------------------
// Hash sync helpers
// ---------------------------------------------------------------------------

const VALID = new Set<SymbolTab>(["thesis", "valuation", "risks", "catalysts", "financials"]);

/** Read the tab from URL hash (`#valuation` → `"valuation"`). Falls back to "thesis". */
export function useHashTab(initial: SymbolTab = "thesis"): [SymbolTab, (t: SymbolTab) => void] {
  const [tab, setTab] = useState<SymbolTab>(initial);

  useEffect(() => {
    const readFromHash = () => {
      if (typeof window === "undefined") return;
      const raw = window.location.hash.replace(/^#/, "").toLowerCase();
      if (VALID.has(raw as SymbolTab)) {
        setTab(raw as SymbolTab);
      }
    };
    readFromHash();
    window.addEventListener("hashchange", readFromHash);
    return () => window.removeEventListener("hashchange", readFromHash);
  }, []);

  const setTabAndHash = (next: SymbolTab) => {
    setTab(next);
    if (typeof window !== "undefined") {
      const newHash = `#${next}`;
      if (window.location.hash !== newHash) {
        window.history.replaceState(null, "", newHash);
      }
    }
  };

  return [tab, setTabAndHash];
}
