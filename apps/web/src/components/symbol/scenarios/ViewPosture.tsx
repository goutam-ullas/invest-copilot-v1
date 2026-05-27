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
import { TYPE, RADIUS, SPACE, SURFACE, tone } from "../system/tokens";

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
  bull: tone("bull"),
  base: tone("caution"),
  bear: tone("bear"),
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
        gap: SPACE.md,
      }}
      className="view-posture-grid"
    >
      {cells.map((c) => (
        <div
          key={c.label}
          style={{
            padding: "12px 14px",
            background: SURFACE.card2,
            border: `1px solid ${SURFACE.border}`,
            borderTop: `2px solid ${c.tone}`,
            borderRadius: RADIUS.inner,
            display: "flex",
            flexDirection: "column",
            gap: SPACE.sm,
            minWidth: 0,
          }}
        >
          <div style={{ ...TYPE.microLabel, color: c.tone }}>
            {c.label}
          </div>
          {c.catalyst ? (
            <div style={TYPE.body}>
              <RichText text={c.catalyst} />
            </div>
          ) : (
            <div style={{ ...TYPE.caption, fontStyle: "italic" }}>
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
