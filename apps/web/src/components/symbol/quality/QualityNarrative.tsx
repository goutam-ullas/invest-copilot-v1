"use client";

/**
 * QualityNarrative — Phase G (2026-05-16). LA-authored business-quality
 * synthesis surfaced at the top of the Quality tab. 4-6 sentences that
 * tie the trajectory charts together with concrete numbers.
 *
 * Single source of opinion: the Lead Analyst writes this as part of
 * `finalize_report`, anchored to the briefing's ## QUALITY TRAJECTORY
 * + ## SEGMENT ECONOMICS blocks. Zero drift risk relative to the LA's
 * thesis / variant_perception on the Thesis tab.
 *
 * Renders silently absent when:
 *   - The string is empty / missing (old persisted rows before this
 *     change, or symbols where LA hasn't re-run since the deploy)
 *   - The verdict is stale (we render — staleness is signaled
 *     elsewhere via the existing StaleVerdictBanner)
 */

import React from "react";

export type QualityNarrativeProps = {
  text?: string | null;
  /** When the LA last produced this narrative. Optional — shown as
   *  microcopy beneath the body so users see how fresh the synthesis is. */
  runTs?: string | null;
};

function formatRelative(iso: string): string {
  try {
    const then = new Date(iso).getTime();
    const now = Date.now();
    const diff = (now - then) / 1000;
    if (diff < 60) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d ago`;
    return new Date(iso).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return iso;
  }
}

export function QualityNarrative({ text, runTs }: QualityNarrativeProps) {
  const trimmed = (text || "").trim();
  if (!trimmed) return null;

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        What the data shows
      </div>
      <div
        style={{
          fontSize: "0.92rem",
          lineHeight: 1.55,
          color: "var(--text)",
        }}
      >
        {trimmed}
      </div>
      {runTs && (
        <div
          style={{
            fontSize: "0.66rem",
            color: "var(--muted)",
            marginTop: 2,
          }}
        >
          Written by the analyst {formatRelative(runTs)}
        </div>
      )}
    </div>
  );
}
