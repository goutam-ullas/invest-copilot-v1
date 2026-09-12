"use client";

/**
 * Generic metric tile used on the Portfolio screen (HHI, Sector
 * coverage, Valuation, Beta, Quality, Risk).
 *
 * Phase E2 (2026-05-15) — refactored to delegate static methodology
 * + threshold copy to the glossary tooltip on the label, rather than
 * carrying its own collapsible `detail` prop. The expand-toggle
 * pattern hid generic definitions behind a click that most users
 * never made; now the (?) icon on every label exposes the same
 * content via hover/tap with no extra UI weight.
 *
 * Rendering rule:
 *   - LABEL row gets `<Jargon term="…">`  → tooltip carries the
 *     definition + thresholds + benchmark anchor
 *   - VALUE row stays unchanged
 *   - STATUS chip stays unchanged (2-3 word badge)
 *   - BENCHMARK stays as an inline anchor
 *   - EXPLANATION line stays for user-data-specific interpretation
 *     (e.g. "Top underlying: AAPL 12%") — should be ONE concise line
 */

import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

type Status = "good" | "caution" | "concern";

type Props = {
  label: string;
  value: string;
  status: Status;
  statusLabel: string;
  explanation: string;
  benchmark?: string;
  /** Glossary key — renders a (?) icon next to the label that opens
   *  the full definition + thresholds on hover/tap. Replaces the
   *  former `detail` prop's collapsible-extra-text pattern. */
  term?: GlossaryTerm;
  className?: string;
};

export function MetricTile({ label, value, status, statusLabel, explanation, benchmark, term, className }: Props) {
  return (
    <div className={`metricTile metricTile--${status} ${className || ""}`}>
      <div className="metricTileHeader">
        <span className={`metricTileDot metricTileDot--${status}`} />
        <span className="metricTileLabel">{label}</span>
        {term && <Jargon term={term} iconOnly />}
      </div>
      <div className="metricTileValue rd-num">{value}</div>
      <div className="metricTileStatus">{statusLabel}</div>
      {benchmark && <div className="metricTileBenchmark">vs. {benchmark}</div>}
      {/* The explanation stays visible: the pass-2 "why" fold asked the reader
          to press for the one sentence that says what the figure means
          (reverted on the user's ask, 2026-09-12). */}
      <p className="metricTileExplain">{explanation}</p>
    </div>
  );
}
