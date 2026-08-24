"use client";

/**
 * The stage rail — the thing that makes this one product rather than six.
 *
 * A stage is where the user has got to, not a permission. Earlier stages
 * stay reachable because revisiting the evidence after choosing a target is
 * a normal thing to do; later ones are dimmed until they mean something,
 * and "the path" genuinely cannot exist before a target does.
 */

import React from "react";

export const STAGES = [
  { key: "frontier", label: "The frontier", blurb: "Seven researched mixes, and what each lived through" },
  { key: "compare", label: "Compare", blurb: "Two points, and what the step between them costs" },
  { key: "build", label: "Strategy lab", blurb: "Any mix, backtested and stress-tested" },
  { key: "target", label: "Your target", blurb: "You choose, and say why" },
  { key: "path", label: "The path", blurb: "What getting there costs" },
  { key: "tracking", label: "Tracking", blurb: "What would change your mind" },
] as const;

export type StageKey = (typeof STAGES)[number]["key"];

export function StageRail({
  active,
  reached,
  hasTarget,
  onSelect,
}: {
  active: StageKey;
  reached: StageKey;
  hasTarget: boolean;
  onSelect: (stage: StageKey) => void;
}) {
  const reachedIndex = STAGES.findIndex((s) => s.key === reached);

  return (
    <nav
      aria-label="Plan stages"
      style={{
        display: "flex",
        gap: 2,
        overflowX: "auto",
        borderBottom: "1px solid var(--border)",
        paddingBottom: 0,
      }}
    >
      {STAGES.map((stage, index) => {
        const isActive = stage.key === active;
        // The path and tracking are meaningless without somewhere to go.
        const gated = (stage.key === "path" || stage.key === "tracking") && !hasTarget;
        // Everything already visited stays open, plus the next step. The first
        // three are always open because reading the evidence before committing
        // to anything is the point.
        const available = !gated && index <= Math.max(reachedIndex + 1, 3);

        return (
          <button
            key={stage.key}
            type="button"
            disabled={!available}
            onClick={() => available && onSelect(stage.key)}
            title={gated ? "Choose a target first — there is no path without one." : stage.blurb}
            style={{
              appearance: "none",
              background: "transparent",
              border: "none",
              borderBottom: `2px solid ${isActive ? "var(--accent)" : "transparent"}`,
              padding: "9px 13px 8px",
              cursor: available ? "pointer" : "not-allowed",
              opacity: available ? 1 : 0.4,
              color: isActive ? "var(--text)" : "var(--text-2)",
              fontSize: "0.8rem",
              fontWeight: isActive ? 600 : 500,
              whiteSpace: "nowrap",
              textAlign: "left",
              display: "grid",
              gap: 2,
            }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span
                aria-hidden
                style={{
                  fontSize: "0.62rem",
                  fontVariantNumeric: "tabular-nums",
                  color: "var(--muted)",
                  minWidth: 12,
                }}
              >
                {index + 1}
              </span>
              {stage.label}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
