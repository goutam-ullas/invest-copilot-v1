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

import React, { useState, useRef, useEffect } from "react";
import { useIsMobile } from "@/lib/useIsMobile";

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
  const [open, setOpen] = useState(false);
  const isMobile = useIsMobile();
  const wrapRef = useRef<HTMLSpanElement>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Tap-outside dismissal on mobile.
  useEffect(() => {
    if (!isMobile || !open) return;
    const onDoc = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [isMobile, open]);
  useEffect(() => () => { if (closeTimer.current) clearTimeout(closeTimer.current); }, []);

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
    cursor: url ? "pointer" : tooltip ? "help" : "default",
    ...toneStyle(tone),
  };
  const suffix = url ? (
    <span aria-hidden="true" style={{ opacity: 0.7, fontSize: "0.85em" }}>↗</span>
  ) : null;

  const cancelClose = () => { if (closeTimer.current) { clearTimeout(closeTimer.current); closeTimer.current = null; } };
  const handleEnter = () => { if (isMobile || !tooltip) return; cancelClose(); setOpen(true); };
  const handleLeave = () => { if (isMobile || !tooltip) return; cancelClose(); closeTimer.current = setTimeout(() => setOpen(false), 140); };

  // The pill itself: a link when url is present, else a span. On mobile,
  // a tooltip-only (no url) pill toggles the popover on tap.
  const pill = url ? (
    <a href={url} target="_blank" rel="noopener noreferrer" style={style}>
      {label}{suffix}
    </a>
  ) : (
    <span
      style={style}
      onClick={isMobile && tooltip ? () => setOpen((v) => !v) : undefined}
    >
      {label}
    </span>
  );

  if (!tooltip) return pill;

  // Styled popover (matches the glossary <Jargon> tooltip), replacing the
  // browser-native `title=` box so all explainers look consistent.
  const lines = tooltip.split("\n").filter(Boolean);
  return (
    <span
      ref={wrapRef}
      style={{ position: "relative", display: "inline-flex" }}
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
    >
      {pill}
      {open && (
        <span
          role="tooltip"
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            left: 0,
            zIndex: 100,
            width: "max-content",
            maxWidth: 280,
            padding: "8px 10px",
            background: "var(--card2, #1a1c20)",
            border: "1px solid rgba(255,255,255,0.14)",
            borderRadius: 6,
            boxShadow: "0 8px 24px rgba(0,0,0,0.5)",
            fontSize: "0.74rem",
            fontWeight: 400,
            lineHeight: 1.5,
            color: "var(--text)",
            textTransform: "none",
            whiteSpace: "normal",
            textAlign: "left",
          }}
        >
          {lines.map((ln, i) => (
            <div key={i} style={{ color: i === 0 ? "var(--text)" : "var(--muted)" }}>{ln}</div>
          ))}
          {url && (
            <div style={{ marginTop: 6, paddingTop: 6, borderTop: "1px solid rgba(255,255,255,0.08)", color: "var(--accent-text, #1A8FD4)" }}>
              Opens source in a new tab →
            </div>
          )}
        </span>
      )}
    </span>
  );
}
