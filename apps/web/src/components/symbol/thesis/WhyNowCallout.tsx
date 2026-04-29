"use client";

/**
 * WhyNowCallout — Phase O2.
 *
 * Promotes the `research.why_now` field from its previous location
 * (after the thesis prose, lines 213-231 of ThesisTab) to a prominent
 * callout BELOW the Decision Summary band and ABOVE the prose. Rendered
 * as a tone-amber inset block with a ⚡ glyph + "Why now · {N} days"
 * header (when time_to_catalyst_days is known), full prose body.
 *
 * Re-uses `<CitedProse>` for the body so any inline `[^N]` markers in
 * why_now prose render as proper superscript anchors (degraded
 * "[^1]"-as-text bracket noise was the prior behavior). Bibliography
 * is hidden here since the main thesis CitedProse renders it for the
 * full citation set.
 *
 * Renders nothing when `whyNow` is null/empty.
 */

import React from "react";
import { CitedProse } from "./CitedProse";
import type { Citation } from "./CitedProse";

export type WhyNowCalloutProps = {
  whyNow?: string | null;
  citations?: Citation[];
  symbol: string;
  /** From `time_to_catalyst_days` in checklist. Renders "X days" suffix. */
  timeToCatalystDays?: number | null;
};

export function WhyNowCallout({
  whyNow,
  citations,
  symbol,
  timeToCatalystDays,
}: WhyNowCalloutProps) {
  const text = typeof whyNow === "string" ? whyNow.trim() : "";
  if (!text) return null;

  const days =
    typeof timeToCatalystDays === "number" && Number.isFinite(timeToCatalystDays)
      ? timeToCatalystDays
      : null;

  return (
    <div
      style={{
        padding: "12px 14px",
        background: "rgba(251, 191, 36, 0.06)",
        border: "1px solid rgba(251, 191, 36, 0.22)",
        borderLeft: "3px solid var(--tone-warn, #fbbf24)",
        borderRadius: 10,
        marginBottom: 14,
        display: "flex",
        flexDirection: "column",
        gap: 6,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
        }}
      >
        <span
          style={{
            fontSize: "0.62rem",
            fontWeight: 800,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: "var(--tone-warn, #fbbf24)",
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <span aria-hidden>⚡</span>
          Why now
        </span>
        {days != null && days >= 0 && (
          <span
            style={{
              fontSize: "0.66rem",
              fontWeight: 700,
              fontFamily: "var(--mono, ui-monospace, monospace)",
              fontVariantNumeric: "tabular-nums",
              color: "var(--tone-warn, #fbbf24)",
              padding: "1px 7px",
              borderRadius: 4,
              background: "rgba(251, 191, 36, 0.12)",
              border: "1px solid rgba(251, 191, 36, 0.3)",
            }}
          >
            {days} {days === 1 ? "day" : "days"}
          </span>
        )}
      </div>
      <div style={{ fontSize: "0.84rem", lineHeight: 1.55, color: "var(--text)" }}>
        <CitedProse
          prose={text}
          citations={citations}
          symbol={symbol}
          hideBibliography
        />
      </div>
    </div>
  );
}
