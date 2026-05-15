"use client";

/**
 * OpportunitiesToWatch — Phase N1b.
 *
 * Symmetric counterpart to `RisksToWatch` (which renders `ck.caveats[]`
 * — downside headwinds the LA flagged). This component renders
 * `ck.modeling_frame.key_opportunities_to_model[]` — the upside levers
 * the LA identified at modeling-frame stage. Same visual language as
 * RisksToWatch but green-toned to make the up-vs-down split obvious.
 *
 * Each entry has {name, mechanism, magnitude_hint?} — name is a short
 * driver title, mechanism explains what unlocks the upside, magnitude
 * hint is a free-text size estimate ("modest" / "material" / "10-15%
 * revenue tailwind").
 *
 * Renders nothing when array is empty/null (legacy rows, ETFs).
 */

import React from "react";
import { RichText } from "@/components/shared/RichText";

export type OpportunityToWatch = {
  name?: string;
  mechanism?: string;
  magnitude_hint?: string;
};

export type OpportunitiesToWatchProps = {
  opportunities?: OpportunityToWatch[] | null;
};

export function OpportunitiesToWatch({ opportunities }: OpportunitiesToWatchProps) {
  if (!Array.isArray(opportunities) || opportunities.length === 0) return null;

  // Filter to entries that actually carry a name + something else useful.
  const filtered = opportunities.filter(
    (o) => typeof o?.name === "string" && o.name.trim().length > 0,
  );
  if (filtered.length === 0) return null;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 10,
        padding: "14px 16px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
        }}
      >
        <div
          style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          Opportunities to watch
        </div>
        <div
          style={{
            fontSize: "0.62rem",
            color: "var(--muted)",
            fontStyle: "italic",
          }}
          title="Upside levers the Lead Analyst identified at modeling-frame stage. These influence per-scenario assumptions but the magnitude is sized in the scenario detail, not here."
        >
          {filtered.length} flagged · upside levers
        </div>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {filtered.map((opp, idx) => (
          <OpportunityRow key={idx} opportunity={opp} />
        ))}
      </div>
    </div>
  );
}

function OpportunityRow({ opportunity }: { opportunity: OpportunityToWatch }) {
  const accent = "var(--tone-good, #4ade80)";
  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        padding: "8px 10px",
        background: "rgba(74, 222, 128, 0.06)",
        borderRadius: 8,
        border: `1px solid ${accent}33`,
      }}
    >
      {/* Up-arrow chip in tone-good (mirrors severity chip on RisksToWatch) */}
      <span
        aria-hidden
        style={{
          flexShrink: 0,
          fontSize: "0.64rem",
          fontWeight: 700,
          color: accent,
          background: "var(--bg, #0a0b0d)",
          border: `1px solid ${accent}`,
          padding: "2px 7px",
          borderRadius: 4,
          letterSpacing: "0.06em",
          marginTop: 2,
        }}
      >
        UP
      </span>

      <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0, flex: 1 }}>
        <div
          style={{
            fontSize: "0.84rem",
            color: "var(--text)",
            lineHeight: 1.5,
            fontWeight: 600,
          }}
        >
          {opportunity.name}
        </div>
        {opportunity.mechanism && (
          <div
            style={{
              fontSize: "0.78rem",
              color: "var(--muted)",
              lineHeight: 1.5,
            }}
          >
            <RichText text={opportunity.mechanism} />
          </div>
        )}
        {opportunity.magnitude_hint && (
          <div
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              fontStyle: "italic",
              marginTop: 2,
            }}
          >
            Magnitude: <RichText text={opportunity.magnitude_hint} />
          </div>
        )}
      </div>
    </div>
  );
}
