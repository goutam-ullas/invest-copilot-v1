"use client";

/**
 * CitationPill — Phase 7.25/A2
 *
 * Single visual language for source citations across the Research card.
 * Extracted from the inline pill that BullBearEvidence has been using
 * for filing citations since Phase 7.24/Bug 8. Used by the Sources
 * strip on CoverageFooter, the RiskHeatmap drawer, the CatalystTimeline
 * source tag, the TargetStrip consensus tooltip, the KeyMetricsGrid
 * as-of subscript, and anywhere else a claim needs provenance.
 *
 * Renders as:
 *   - <a target="_blank"> when `url` is present (clickable)
 *   - <span> with a tooltip when url is missing (read-only cite)
 *
 * Tone:
 *   - "default": muted card-style pill (neutral sourcing like 10-K,
 *     analyst consensus, segment FY)
 *   - "bull" / "bear": color-tinted variant matching the bull/bear
 *     evidence pills (reserved for BullBearEvidence's semantic use)
 */

import React from "react";

export type CitationTone = "default" | "bull" | "bear";

export type CitationPillProps = {
  /** Short visible label — e.g. "technology risk", "10-K Item 1A", "17 analysts · 2026-04-15". */
  label: string;
  /** Full source line for the hover tooltip. */
  tooltip?: string;
  /** EDGAR / Yahoo / provider URL. When present the pill is clickable. */
  url?: string | null;
  /** Bull/bear colors tinted to the side; default for neutral sources. */
  tone?: CitationTone;
  /** Compact variant for dense strips (smaller padding, 0.62rem font). */
  compact?: boolean;
};

function toneStyle(tone: CitationTone): React.CSSProperties {
  if (tone === "bull") {
    const c = "var(--tone-good, #4ade80)";
    return {
      color: c,
      background: `color-mix(in srgb, ${c} 12%, transparent)`,
      border: `1px solid color-mix(in srgb, ${c} 30%, transparent)`,
    };
  }
  if (tone === "bear") {
    const c = "var(--tone-bad, #f87171)";
    return {
      color: c,
      background: `color-mix(in srgb, ${c} 12%, transparent)`,
      border: `1px solid color-mix(in srgb, ${c} 30%, transparent)`,
    };
  }
  return {
    color: "var(--muted)",
    background: "var(--card2, #1a1c20)",
    border: "1px dashed var(--border, rgba(255,255,255,0.12))",
  };
}

export function CitationPill({
  label,
  tooltip,
  url,
  tone = "default",
  compact = false,
}: CitationPillProps) {
  const title = tooltip
    ? url
      ? `${tooltip} · opens SEC.gov in new tab`
      : tooltip
    : undefined;
  const fontSize = compact ? "0.62rem" : "0.66rem";
  const padding = compact ? "1px 6px" : "2px 8px";
  const style: React.CSSProperties = {
    display: "inline-flex",
    alignItems: "center",
    gap: 3,
    fontSize,
    padding,
    borderRadius: 999,
    fontWeight: 600,
    textDecoration: "none",
    whiteSpace: "nowrap",
    textTransform: "capitalize",
    ...toneStyle(tone),
  };
  const suffix = url ? (
    <span aria-hidden="true" style={{ opacity: 0.7, fontSize: "0.85em" }}>
      ↗
    </span>
  ) : null;

  if (url) {
    return (
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        title={title}
        style={{ ...style, cursor: "pointer" }}
      >
        {label}
        {suffix}
      </a>
    );
  }
  return (
    <span title={title} style={{ ...style, cursor: title ? "help" : "default" }}>
      {label}
    </span>
  );
}
