"use client";

/**
 * Phase E1 (2026-05-15) — Single source of truth refactor.
 *
 * This file used to host its own `GLOSSARY` dictionary (21 risk terms)
 * plus the `InfoTooltip` component. The dictionary has been merged
 * into `lib/glossary.ts` so the whole app shares one source of jargon
 * definitions. The 12 existing call sites of `<InfoTooltip term="…">`
 * across the risk-analysis modules keep working unchanged: this
 * `InfoTooltip` is now a thin shim that delegates to the canonical
 * `<Jargon>` component with the same prop shape.
 *
 * `MethodologyCard` and `Interpretation` (layout helpers, not glossary
 * content) stay here — they're risk-panel-specific framing chrome.
 */

import React from "react";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

// Re-export the union type so legacy importers (`import type
// {GlossaryTerm} from "@/components/analysis/RiskGlossary"`) keep
// compiling. Future imports should pull directly from @/lib/glossary.
export type { GlossaryTerm } from "@/lib/glossary";


type TooltipProps = {
  term: GlossaryTerm;
  label?: string;          // text shown next to the (?) icon; defaults to glossary title
  inline?: boolean;        // render as inline-block (true) vs flex (false)
  iconOnly?: boolean;      // suppress the visible label, show only the (?)
};

/**
 * Thin shim — delegates to the canonical `<Jargon>` primitive.
 * Identical prop signature to the original so call sites at
 * `RiskOverviewPanel.tsx`, `StressTestResult.tsx`, `MonteCarloPanel.tsx`,
 * and `HistoricalReplayResult.tsx` need no changes.
 */
export function InfoTooltip({ term, label, inline = true, iconOnly = false }: TooltipProps) {
  return <Jargon term={term} label={label} inline={inline} iconOnly={iconOnly} />;
}


/**
 * Pre-styled methodology card for the top of each risk result panel.
 * One-shot 2-3 line plain-English explainer. Pair with `<InfoTooltip>`s
 * inline in the body for jargon terms.
 */
export function MethodologyCard({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        padding: "10px 12px",
        margin: "0 0 16px",
        background: "rgba(99, 102, 241, 0.06)",
        border: "1px solid rgba(99, 102, 241, 0.18)",
        borderRadius: 6,
        fontSize: "0.83rem",
        color: "var(--muted)",
        lineHeight: 1.5,
      }}
    >
      <div style={{
        fontSize: "0.66rem",
        textTransform: "uppercase",
        letterSpacing: "0.08em",
        color: "rgba(99, 102, 241, 0.85)",
        fontWeight: 600,
        marginBottom: 4,
      }}>
        How this works
      </div>
      {children}
    </div>
  );
}


/**
 * Subtle italic interpretation line shown directly under a raw number,
 * translating it into plain English ("22 of 100 paths ended in a loss").
 *
 * Per Phase E1's rendering rule: use `<Interpretation>` for the
 * DYNAMIC, user-data-specific interpretation. Generic definition +
 * thresholds belong in the tooltip via `<Jargon>` / `<InfoTooltip>`.
 */
export function Interpretation({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: "0.74rem",
      color: "rgba(255, 255, 255, 0.55)",
      fontStyle: "italic",
      marginTop: 2,
      lineHeight: 1.4,
    }}>
      {children}
    </div>
  );
}
