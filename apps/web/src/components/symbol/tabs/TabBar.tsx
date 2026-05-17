"use client";

/**
 * TabBar — segmented control for the per-symbol page.
 *
 * 2026-05-15 IA redesign: collapsed from 5 tabs to 3.
 *   • Thesis (re-named back; was "Scenarios" briefly, but the tab
 *            holds narrative + scenarios + primary risk so "Thesis"
 *            describes the whole package, not just the walkthrough)
 *   • Valuation & Quality (absorbs Financials)
 *   • Catalysts & Filings (absorbs Risks)
 *
 * Old hash routes (#scenarios, #risks, #financials) redirect to the
 * new tabs via `LEGACY_HASH_REDIRECTS` so deep links don't 404.
 */

import React, { useEffect, useState } from "react";
import { useIsMobile } from "@/lib/useIsMobile";

export type SymbolTab = "thesis" | "valuation" | "quality" | "catalysts";

export const TABS: {
  key: SymbolTab;
  label: string;
  subtle?: string;
  comingSoon?: boolean;
}[] = [
  // 2026-05-15 — "Thesis" → "Investment thesis" so the label disambiguates
  // from generic research-paper usage and matches the canonical sell-side
  // / buy-side terminology lay investors expect to see.
  { key: "thesis", label: "Investment thesis" },
  // 2026-05-16 — Valuation slimmed back to pure valuation work after
  // the financial-quality content moved to its own tab.
  { key: "valuation", label: "Valuation" },
  // 2026-05-16 — new Quality tab consolidates ALL "is this a good
  // business?" content: trajectory, segments, forensics, capital
  // allocation, and management execution credibility (previously
  // split between Valuation and Catalysts).
  { key: "quality", label: "Quality" },
  { key: "catalysts", label: "Catalysts & Filings" },
];

/** Legacy hash routes that should redirect to a new tab. */
const LEGACY_HASH_REDIRECTS: Record<string, SymbolTab> = {
  // The short-lived "scenarios" hash (existed for ~30 min on 2026-05-15)
  scenarios: "thesis",
  risks: "thesis",          // LA-authored risk is on the bear scenario card
  // 2026-05-16 — Financials content moved AGAIN: was absorbed into
  // Valuation on 2026-05-15; now lives on its own Quality tab. The
  // #financials legacy hash now lands users in the new home.
  financials: "quality",
};

export type TabBarProps = {
  active: SymbolTab;
  onChange: (tab: SymbolTab) => void;
};

export function TabBar({ active, onChange }: TabBarProps) {
  const isMobile = useIsMobile();
  // Path B3 (2026-05-17) — on mobile, replace the horizontal-scroll
  // tab strip (no scroll affordance → users missed the 4th tab) with
  // a native `<select>` dropdown. The active tab is visible on its
  // face; the rest are one tap away in the OS-native picker.
  if (isMobile) return <MobileTabSelect active={active} onChange={onChange} />;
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
        <TabButton key={t.key} tab={t} active={active === t.key} onClick={() => onChange(t.key)} isMobile={isMobile} />
      ))}
    </div>
  );
}

/**
 * MobileTabSelect — Path B3 mobile-only tab picker.
 *
 * Uses a native `<select>` so we inherit OS-native picker affordance
 * + keyboard accessibility + screen-reader support for free. The
 * styled wrapper carries the visual chrome (sticky bar, accent
 * underline, chevron) so it reads like a tab nav, not a form field.
 *
 * Why a select and not a custom dropdown: discovery. With the
 * horizontal-scroll strip, users would land on Quality and never
 * realise the Catalysts tab existed (no scrollbar shown, no fade
 * indicator). A native select shows the OS picker with ALL options
 * the moment the user taps — there is no "did you know there's a
 * 4th tab?" question to ask.
 */
function MobileTabSelect({ active, onChange }: TabBarProps) {
  const activeTab = TABS.find((t) => t.key === active) ?? TABS[0];
  return (
    <div
      role="tablist"
      aria-label="Symbol detail sections"
      style={{
        position: "sticky",
        top: 44,
        zIndex: 4,
        background: "var(--bg, #0a0b0d)",
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
        padding: "8px 0",
      }}
    >
      <div
        style={{
          position: "relative",
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          paddingLeft: 4,
          paddingRight: 28, // room for chevron
          minHeight: 44,    // WCAG-AA tap target
        }}
      >
        <span
          aria-hidden
          style={{
            fontSize: "0.92rem",
            fontWeight: 700,
            letterSpacing: "-0.01em",
            color: "var(--text, #e8eaed)",
            pointerEvents: "none",
          }}
        >
          {activeTab.label}
        </span>
        <span
          aria-hidden
          style={{
            position: "absolute",
            right: 8,
            top: "50%",
            transform: "translateY(-50%)",
            color: "var(--muted, #9ca3af)",
            fontSize: "0.7rem",
            pointerEvents: "none",
          }}
        >
          ▾
        </span>
        <select
          aria-label="Switch section"
          value={active}
          onChange={(e) => onChange(e.target.value as SymbolTab)}
          style={{
            position: "absolute",
            inset: 0,
            opacity: 0,
            border: 0,
            background: "transparent",
            font: "inherit",
            cursor: "pointer",
          }}
        >
          {TABS.map((t) => (
            <option key={t.key} value={t.key}>
              {t.label}
            </option>
          ))}
        </select>
        <span
          aria-hidden
          style={{
            position: "absolute",
            left: 4,
            right: 28,
            bottom: -9,
            height: 2,
            background: "var(--accent, #1A8FD4)",
            borderRadius: 2,
          }}
        />
      </div>
    </div>
  );
}

function TabButton({
  tab,
  active,
  onClick,
  isMobile,
}: {
  tab: (typeof TABS)[number];
  active: boolean;
  onClick: () => void;
  isMobile?: boolean;
}) {
  return (
    <button
      role="tab"
      aria-selected={active}
      onClick={onClick}
      style={{
        background: "transparent",
        border: "none",
        padding: isMobile ? "14px 12px" : "10px 16px",
        minHeight: isMobile ? 48 : undefined,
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

const VALID = new Set<SymbolTab>(["thesis", "valuation", "quality", "catalysts"]);

/** Read the tab from URL hash (`#valuation` → `"valuation"`). Falls back to "thesis". */
// Symbol-page hash prefix mirroring hashRoute.SYMBOL_HASH_PREFIX. Imported
// inline rather than from lib/hashRoute to avoid pulling its Screen type
// into the tab-bar bundle.
const SYMBOL_HASH_PREFIX = "symbol/";

/**
 * Extract the tab name from a hash, supporting both legacy bare form
 * (`#valuation`) and compound symbol form (`#symbol/NVDA/valuation`).
 * Returns null when the hash doesn't carry a recognised tab.
 */
function readTabFromHash(hash: string): SymbolTab | null {
  const raw = hash.replace(/^#/, "").toLowerCase();
  if (raw.startsWith(SYMBOL_HASH_PREFIX)) {
    const parts = raw.slice(SYMBOL_HASH_PREFIX.length).split("/");
    const tabSeg = parts[1];
    if (tabSeg && VALID.has(tabSeg as SymbolTab)) return tabSeg as SymbolTab;
    // 2026-05-15 — redirect legacy hash routes to their new homes.
    if (tabSeg && LEGACY_HASH_REDIRECTS[tabSeg]) return LEGACY_HASH_REDIRECTS[tabSeg];
    return null;
  }
  if (VALID.has(raw as SymbolTab)) return raw as SymbolTab;
  if (LEGACY_HASH_REDIRECTS[raw]) return LEGACY_HASH_REDIRECTS[raw];
  return null;
}

export function useHashTab(initial: SymbolTab = "thesis"): [SymbolTab, (t: SymbolTab) => void] {
  const [tab, setTab] = useState<SymbolTab>(initial);

  useEffect(() => {
    const readFromHash = () => {
      if (typeof window === "undefined") return;
      const t = readTabFromHash(window.location.hash);
      if (t) setTab(t);
    };
    readFromHash();
    window.addEventListener("hashchange", readFromHash);
    return () => window.removeEventListener("hashchange", readFromHash);
  }, []);

  const setTabAndHash = (next: SymbolTab) => {
    setTab(next);
    if (typeof window === "undefined") return;
    // Preserve the symbol-prefix context when present. The previous
    // implementation replaced the entire hash with `#${tab}`, which
    // clobbered `#symbol/NVDA` -> `#valuation` and broke deep-linking,
    // browser back, and share/bookmark on the symbol-detail page.
    const currentHash = window.location.hash.replace(/^#/, "");
    let newHash: string;
    if (currentHash.startsWith(SYMBOL_HASH_PREFIX)) {
      // Replace any existing trailing tab segment (or append if missing).
      const symRaw = currentHash.slice(SYMBOL_HASH_PREFIX.length).split("/")[0];
      newHash = `#${SYMBOL_HASH_PREFIX}${symRaw}/${next}`;
    } else {
      newHash = `#${next}`;
    }
    if (window.location.hash !== newHash) {
      window.history.replaceState(null, "", newHash);
    }
  };

  return [tab, setTabAndHash];
}
