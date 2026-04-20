"use client";

/**
 * DataGapBand — Phase 7.7f replacement for every "no data" empty-state
 * rectangle.
 *
 * Empty cards waste vertical space and teach the user nothing. A
 * professional-grade note footnotes a missing signal instead — this
 * component is the frontend equivalent: a compact 3-field strip that
 * names what's missing, explains what it would have told the reader,
 * and identifies the data dependency so product can prioritize
 * backfills.
 *
 * All fields are plain text so callers can phrase the gap in each
 * section's voice.
 */

import React from "react";

export type DataGapBandProps = {
  /** One-line label, e.g. "Reverse DCF", "Tornado sensitivity". */
  title: string;
  /**
   * One sentence on what this signal contributes when present.
   * Example: "Shows which assumption — growth vs margin vs discount
   * rate — most moves the price target."
   */
  explains: string;
  /**
   * One-line disclosure of the data dependency. Optional — hidden when
   * null. Example: "Pipeline needs ≥3 historical sensitivity runs;
   * backfill in progress."
   */
  gap?: string | null;
};

export function DataGapBand({ title, explains, gap }: DataGapBandProps) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "auto 1fr",
        gap: 12,
        alignItems: "flex-start",
        padding: "10px 14px",
        background: "rgba(255,255,255,0.02)",
        border: "1px dashed var(--border, rgba(255,255,255,0.12))",
        borderRadius: 10,
      }}
    >
      <div
        aria-hidden
        style={{
          fontSize: "0.66rem",
          fontWeight: 700,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          paddingTop: 2,
          whiteSpace: "nowrap",
        }}
      >
        Data gap
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }}>
        <div
          style={{
            fontSize: "0.82rem",
            fontWeight: 700,
            color: "var(--text)",
            lineHeight: 1.35,
          }}
        >
          {title} — not available for this symbol
        </div>
        <div
          style={{
            fontSize: "0.74rem",
            color: "var(--muted)",
            lineHeight: 1.45,
          }}
        >
          {explains}
        </div>
        {gap && (
          <div
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              opacity: 0.85,
              fontStyle: "italic",
              lineHeight: 1.4,
              marginTop: 2,
            }}
          >
            {gap}
          </div>
        )}
      </div>
    </div>
  );
}
