"use client";

/**
 * ViewPosture — 2026-05-15.
 *
 * Compact 3-column at-a-glance strip showing each scenario's catalyst
 * as a one-liner: "Bearish if X · Holds while Y · Bullish if Z".
 *
 * Restores the side-by-side comparison the retired `ViewConditions`
 * panel offered, while keeping the per-scenario card's deeper
 * conditions section intact (those add caveat bullets + supporting
 * cases that don't belong in a quick scan strip).
 *
 * Catalysts come from `scenario_detail.per_scenario_assumptions.{bear,
 * base, bull}.catalyst`. Renders nothing when all three are absent
 * (pre-Phase-7.5 rows + ETFs).
 */

import React from "react";
import { RichText } from "@/components/shared/RichText";

export type ViewPostureProps = {
  bearCatalyst?: string | null;
  baseCatalyst?: string | null;
  bullCatalyst?: string | null;
};

type Cell = {
  label: string;
  catalyst: string | null;
  tone: string;
  framing: string;
};

const TONE = {
  bull: "var(--tone-good, #4ade80)",
  base: "var(--tone-warn, #fbbf24)",
  bear: "var(--tone-bad, #f87171)",
};

export function ViewPosture({
  bearCatalyst,
  baseCatalyst,
  bullCatalyst,
}: ViewPostureProps) {
  // Trim + null-coalesce so empty strings render the empty state.
  const bear = typeof bearCatalyst === "string" && bearCatalyst.trim() ? bearCatalyst.trim() : null;
  const base = typeof baseCatalyst === "string" && baseCatalyst.trim() ? baseCatalyst.trim() : null;
  const bull = typeof bullCatalyst === "string" && bullCatalyst.trim() ? bullCatalyst.trim() : null;
  if (!bear && !base && !bull) return null;

  const cells: Cell[] = [
    { label: "Bearish if", catalyst: bear, tone: TONE.bear, framing: "the bear catalyst lands" },
    { label: "Holds while", catalyst: base, tone: TONE.base, framing: "the base case stays intact" },
    { label: "Bullish if", catalyst: bull, tone: TONE.bull, framing: "the bull catalyst materializes" },
  ];

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
        gap: 10,
      }}
      className="view-posture-grid"
    >
      {cells.map((c) => (
        <div
          key={c.label}
          style={{
            padding: "12px 14px",
            background: "var(--card2, #15171a)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderTop: `2px solid ${c.tone}`,
            borderRadius: 8,
            display: "flex",
            flexDirection: "column",
            gap: 6,
            minWidth: 0,
          }}
        >
          <div
            style={{
              fontSize: "0.62rem",
              fontWeight: 800,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: c.tone,
            }}
          >
            {c.label}
          </div>
          {c.catalyst ? (
            <div
              style={{
                fontSize: "0.84rem",
                color: "var(--text)",
                lineHeight: 1.45,
              }}
            >
              <RichText text={c.catalyst} />
            </div>
          ) : (
            <div
              style={{
                fontSize: "0.78rem",
                color: "var(--muted)",
                fontStyle: "italic",
                lineHeight: 1.45,
              }}
            >
              No specific trigger — {c.framing}.
            </div>
          )}
        </div>
      ))}
      <style>{`
        @media (max-width: 720px) {
          .view-posture-grid {
            grid-template-columns: 1fr !important;
          }
        }
      `}</style>
    </div>
  );
}
