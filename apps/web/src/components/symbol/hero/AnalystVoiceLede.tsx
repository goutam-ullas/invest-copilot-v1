"use client";

/**
 * AnalystVoiceLede — the analyst-voice hook at the top of the board.
 *
 * Lifts the single most differentiating line — "what the Street is missing"
 * (variant_perception) — out of the Thesis tab and into the hero, in the
 * analyst's first person, paired with the per-symbol track record. This is the
 * "wow" opening: the call framed as an analyst's work product, not anonymous
 * output. The fuller treatment still lives in the Thesis tab.
 */

import React from "react";
import { VerdictTrustLine } from "../shared/VerdictTrustLine";

export function AnalystVoiceLede({
  symbol,
  variantPerception,
}: {
  symbol: string;
  variantPerception?: string | null;
}) {
  const variant = (variantPerception || "").trim();
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 2 }}>
      {variant && (
        <div
          style={{
            fontSize: "0.84rem",
            lineHeight: 1.5,
            color: "var(--text)",
            paddingLeft: 10,
            borderLeft: "2px solid var(--accent-border, var(--accent))",
          }}
        >
          <span style={{ fontWeight: 700, color: "var(--accent)" }}>What I think consensus is missing: </span>
          {variant}
        </div>
      )}
      <VerdictTrustLine symbol={symbol} />
    </div>
  );
}
