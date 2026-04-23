"use client";

/**
 * RebasedHeroCaption — Phase 7.30 middle-tier microcopy.
 *
 * Shown when live price has drifted 5-40% from the price the Lead
 * Analyst used when it last ran. The underlying scenarios, thesis,
 * catalysts, and risk factors all remain valid — only the upside %
 * and view label need to be re-anchored, which the hero does
 * client-side. This caption makes that re-anchoring explicit so a
 * user who remembers the previous view ("wasn't this POSITIVE
 * yesterday?") can see why the label changed.
 *
 * At drift > 40% we fall through to `StaleVerdictBanner` instead
 * (targets get scrubbed entirely). At drift ≤ 5% no caption renders.
 *
 * Deliberately quiet: a single-line caption, muted colour, no CTA.
 * The re-analyze button lives on the full-stale banner; at 5-40%
 * drift a refresh isn't urgent.
 */

import React from "react";

export type RebasedHeroCaptionProps = {
  symbol: string;
  livePrice: number;
  analysisPrice: number;
  analysisTs?: string | null;
  /** Absolute fractional drift from analysis price (e.g. 0.12 = 12%). */
  driftFrac: number;
};

function humanDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    return d.toISOString().slice(0, 10);
  } catch {
    return null;
  }
}

export function RebasedHeroCaption({
  symbol,
  livePrice,
  analysisPrice,
  analysisTs,
  driftFrac,
}: RebasedHeroCaptionProps) {
  const asOfLabel = humanDate(analysisTs);
  const direction = livePrice >= analysisPrice ? "up" : "down";
  const pctLabel = `${(driftFrac * 100).toFixed(0)}%`;

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 6,
        padding: "4px 0 0",
        fontSize: "0.7rem",
        color: "var(--muted)",
        lineHeight: 1.5,
        flexWrap: "wrap",
      }}
      role="note"
      aria-label={`${symbol} targets rebased to live price`}
    >
      <span
        aria-hidden="true"
        style={{
          display: "inline-block",
          width: 6,
          height: 6,
          borderRadius: 3,
          background: "var(--muted)",
          opacity: 0.5,
        }}
      />
      <span>
        Targets from last analysis at{" "}
        <strong style={{ color: "var(--text)", fontWeight: 600 }}>
          ${analysisPrice.toFixed(2)}
        </strong>
        {asOfLabel ? ` (${asOfLabel})` : ""}. {symbol} is {direction}{" "}
        <strong style={{ color: "var(--text)", fontWeight: 600 }}>{pctLabel}</strong>{" "}
        since — upside and view rebased to ${livePrice.toFixed(2)}.
      </span>
    </div>
  );
}
