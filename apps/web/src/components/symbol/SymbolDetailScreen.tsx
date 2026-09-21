"use client";

import { useEffect } from "react";
import { SymbolCard } from "./SymbolCard";
import { SymbolPage } from "./SymbolPage";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";
import type { ResearchContext } from "@/lib/researchContext";
import type { DecisionPathIntent } from "@/lib/planDecisionIntent";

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
    // 2026-05-19 — added "opportunities" for the new top-level tab.
    // 2026-06-27 — added "deploy" (Macro Desk Track B) for symbols opened
    // from the Deploy surface's plan.
    // 2026-06-27 — added "markets" (Macro Desk READ front page) for symbols
    // opened from the Markets sector drill-down.
    screen: import("@/lib/hashRoute").Screen;
    scrollY: number;
  };
};

type Props = {
  selection: SymbolSelection;
  onBack: () => void;
  onRefresh?: () => void;
  onAskDawo?: (prompt: string) => void;
  onCompare?: (symbols: string[]) => void;
  onDecisionAction?: (intent: DecisionPathIntent) => void;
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
export function SymbolDetailScreen({ selection, onBack, onRefresh, onAskDawo, onCompare, onDecisionAction }: Props) {
  // Esc closes the detail view — matches prior SlideOver behaviour so the
  // keyboard UX survives the migration.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onBack();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onBack]);

  return (
    <div className="symbolDetailScreen">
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
            onDecisionAction={onDecisionAction}
          />
        ) : (
          <SymbolPage
            symbol={selection.symbol}
            holdingData={selection.holdingData ?? undefined}
            context={selection.context ?? undefined}
            onRefresh={onRefresh}
            onAskDawo={onAskDawo}
            onClose={onBack}
            onCompare={onCompare}
            onDecisionAction={onDecisionAction}
          />
        )}
      </ErrorBoundary>
    </div>
  );
}
