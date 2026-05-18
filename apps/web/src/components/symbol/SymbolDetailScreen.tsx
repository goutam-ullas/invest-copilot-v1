"use client";

import { useEffect, useMemo } from "react";
import { SymbolCard } from "./SymbolCard";
import { SymbolPage } from "./SymbolPage";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";

/**
 * In-app symbol selection payload — what the parent captured at the moment
 * the user clicked a ticker. `returnTo` lets the back bar address the prior
 * screen by name and restore scroll position on exit.
 */
export type SymbolSelection = {
  symbol: string;
  holdingData?: any | null;
  context?: ResearchContext | null;
  returnTo: {
    // 2026-05-18 — added "updates" so symbols opened from the Updates
    // feed can navigate back to it.
    screen: "updates" | "portfolio" | "analysis" | "research";
    scrollY: number;
  };
};

type Props = {
  selection: SymbolSelection;
  onBack: () => void;
  onRefresh?: () => void;
  onAskDawo?: (prompt: string) => void;
};

const SCREEN_LABEL: Record<SymbolSelection["returnTo"]["screen"], string> = {
  updates: "Updates",
  portfolio: "Portfolio",
  analysis: "Analysis",
  research: "Research",
};

/** Phase 7 PR1 escape hatch: ?legacy=1 renders the pre-redesign SymbolCard. */
function useLegacyMode(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return new URLSearchParams(window.location.search).get("legacy") === "1";
  } catch {
    return false;
  }
}

/**
 * Full-width middle-panel replacement that surfaces a single symbol's
 * research + held-position detail. Owns the back-bar chrome and Esc binding;
 * delegates all content to `SymbolCard`.
 *
 * Mounted by AppLayout in place of the current screen when `selectedSymbol`
 * is set. Replaces the former SlideOver-based overlay for symbol detail.
 */
export function SymbolDetailScreen({ selection, onBack, onRefresh, onAskDawo }: Props) {
  // Esc closes the detail view — matches prior SlideOver behaviour so the
  // keyboard UX survives the migration.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onBack();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onBack]);

  const backLabel = SCREEN_LABEL[selection.returnTo.screen];

  return (
    <div className="symbolDetailScreen">
      <div className="symbolDetailBackBar">
        <button
          className="symbolDetailBackBtn"
          onClick={onBack}
          aria-label={`Back to ${backLabel}`}
        >
          <svg
            width="12"
            height="12"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <line x1="19" y1="12" x2="5" y2="12" />
            <polyline points="12 19 5 12 12 5" />
          </svg>
          Back to {backLabel}
        </button>
        {/* Phase 7.7f — the symbol ticker is already shown prominently in
            IdentityRow directly below this bar; rendering it here too is
            pure duplication. Remove from the back bar so the back
            affordance reads alone. */}
      </div>

      {/* Phase 7 PR1: default to the new SymbolPage (hero + tabs).
          `?legacy=1` query param falls back to the legacy single-scroll
          SymbolCard for one release cycle so regressions can be side-
          stepped without redeploying. Remove the escape hatch once PR4
          ships and SymbolCard is deleted. */}
      <ErrorBoundary label={`symbol-detail-${selection.symbol}`}>
        {useLegacyMode() ? (
          <SymbolCard
            symbol={selection.symbol}
            holdingData={selection.holdingData ?? undefined}
            context={selection.context ?? undefined}
            onRefresh={onRefresh}
            onAskDawo={onAskDawo}
            onClose={onBack}
          />
        ) : (
          <SymbolPage
            symbol={selection.symbol}
            holdingData={selection.holdingData ?? undefined}
            context={selection.context ?? undefined}
            onRefresh={onRefresh}
            onAskDawo={onAskDawo}
            onClose={onBack}
          />
        )}
      </ErrorBoundary>
    </div>
  );
}
