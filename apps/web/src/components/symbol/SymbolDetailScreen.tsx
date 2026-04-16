"use client";

import { useEffect } from "react";
import { SymbolCard } from "./SymbolCard";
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
    screen: "portfolio" | "analysis" | "research";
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
  portfolio: "Portfolio",
  analysis: "Analysis",
  research: "Research",
};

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
          className="btn symbolDetailBackBtn"
          onClick={onBack}
          aria-label={`Back to ${backLabel}`}
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ marginRight: 6, verticalAlign: "-2px" }}
          >
            <line x1="19" y1="12" x2="5" y2="12" />
            <polyline points="12 19 5 12 12 5" />
          </svg>
          Back to {backLabel}
        </button>
        <span className="symbolDetailBackTicker">{selection.symbol}</span>
      </div>

      <ErrorBoundary label={`symbol-detail-${selection.symbol}`}>
        <SymbolCard
          symbol={selection.symbol}
          holdingData={selection.holdingData ?? undefined}
          context={selection.context ?? undefined}
          onRefresh={onRefresh}
          onAskDawo={onAskDawo}
          onClose={onBack}
        />
      </ErrorBoundary>
    </div>
  );
}
