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
  /** Shorter label used in the mobile segmented control where 4 tabs
   *  share ~343px of width and the long desktop labels would truncate. */
  mobileLabel?: string;
  subtle?: string;
  comingSoon?: boolean;
}[] = [
  // 2026-05-15 — "Thesis" → "Investment thesis" so the label disambiguates
  // from generic research-paper usage and matches the canonical sell-side
  // / buy-side terminology lay investors expect to see.
  { key: "thesis", label: "Investment thesis", mobileLabel: "Thesis" },
  // 2026-05-16 — Valuation slimmed back to pure valuation work after
  // the financial-quality content moved to its own tab.
  { key: "valuation", label: "Valuation" },
  // 2026-05-16 — new Quality tab consolidates ALL "is this a good
  // business?" content: trajectory, segments, forensics, capital
  // allocation, and management execution credibility (previously
  // split between Valuation and Catalysts).
  { key: "quality", label: "Quality" },
  { key: "catalysts", label: "Catalysts & Filings", mobileLabel: "Catalysts" },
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
  /** Optional back handler — renders a `←` button before the first tab.
   *  Lets users exit the symbol view from the sticky tab bar without
   *  scrolling back to the IdentityRow's back arrow. */
  onBack?: () => void;
};

function BackArrowButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Back"
      title="Back (Esc)"
      style={{
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        width: 30,
        height: 30,
        padding: 0,
        borderRadius: 6,
        background: "none",
        border: "none",
        color: "var(--muted)",
        cursor: "pointer",
        transition: "background 0.15s, color 0.15s",
        alignSelf: "center",
        flexShrink: 0,
        marginRight: 4,
      }}
      onMouseEnter={(e) => {
        e.currentTarget.style.background = "rgba(255,255,255,0.06)";
        e.currentTarget.style.color = "var(--accent, #1A8FD4)";
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.background = "none";
        e.currentTarget.style.color = "var(--muted)";
      }}
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <line x1="19" y1="12" x2="5" y2="12" />
        <polyline points="12 19 5 12 12 5" />
      </svg>
    </button>
  );
}

export function TabBar({ active, onChange, onBack }: TabBarProps) {
  const isMobile = useIsMobile();
  if (isMobile) return <MobileTabSegmented active={active} onChange={onChange} onBack={onBack} />;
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
        // Stick to the top of the scroll container — the retired
        // .symbolDetailBackBar used to occupy 0-44px above this.
        top: 0,
        zIndex: 4,
        overflowX: "auto",
        scrollbarWidth: "none",
      }}
    >
      {onBack && <BackArrowButton onClick={onBack} />}
      {TABS.map((t) => (
        <TabButton key={t.key} tab={t} active={active === t.key} onClick={() => onChange(t.key)} isMobile={isMobile} />
      ))}
    </div>
  );
}

/**
 * MobileTabSegmented — Path B3 (revised 2026-05-17) mobile tab picker.
 *
 * Equal-width segmented control. All 4 tabs are visible at 375px so
 * discovery is solved by construction — there's no "did you know
 * there's a 4th tab?" question.
 *
 * Compared with the prior native-select implementation: the select
 * required users to tap a single visible label + a ▾ chevron to
 * discover the other tabs. Users repeatedly missed the chevron.
 * Equal-width buttons + accent underline restore the standard
 * segmented-tab affordance.
 *
 * Labels use the optional `mobileLabel` (short form) so all 4 fit
 * comfortably. Active tab gets bold weight + accent underline.
 */
function MobileTabSegmented({ active, onChange, onBack }: TabBarProps) {
  return (
    <div
      role="tablist"
      aria-label="Symbol detail sections"
      style={{
        position: "sticky",
        top: 0,
        zIndex: 4,
        background: "var(--bg, #0a0b0d)",
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
        display: "flex",
        alignItems: "stretch",
        padding: "4px 0",
      }}
    >
      {onBack && <BackArrowButton onClick={onBack} />}
      {TABS.map((t) => {
        const isActive = active === t.key;
        const label = t.mobileLabel ?? t.label;
        return (
          <button
            key={t.key}
            role="tab"
            aria-selected={isActive}
            onClick={() => onChange(t.key)}
            style={{
              flex: 1,
              minWidth: 0,
              minHeight: 44,
              padding: "10px 4px",
              background: "transparent",
              border: "none",
              cursor: "pointer",
              position: "relative",
              fontSize: "0.78rem",
              fontWeight: isActive ? 700 : 500,
              color: isActive ? "var(--text, #e8eaed)" : "var(--muted, #9ca3af)",
              letterSpacing: "-0.01em",
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
              fontFamily: "inherit",
              transition: "color 120ms ease",
            }}
          >
            {label}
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
