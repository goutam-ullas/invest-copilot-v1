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
import { SectionNav } from "@/components/nav/SectionNav";
import { VIEW_TITLES } from "@/components/views/viewTitles";

// Named for what you do, not for what we call it internally. "The lab" was a
// metaphor that needed explaining; "The path" was poetic; "Tracking" was a
// noun that said nothing. Each of these is now a plain phrase somebody can act
// on without being taught the vocabulary first.
export const STAGES = [
  { key: "lab", label: "Understand", blurb: "See why this decision matters in your portfolio" },
  { key: "target", label: "Target", blurb: "Choose the position size or portfolio mix you intend" },
  { key: "path", label: "Route", blurb: "Compare tax, timing, and exposure trade-offs" },
  { key: "tracking", label: "Record", blurb: "Save why and what should bring you back" },
] as const;

export type StageKey = (typeof STAGES)[number]["key"];

export function StageRail({
  active,
  reached,
  hasTarget,
  monitorActive = false,
  onSelect,
  onMonitor,
}: {
  active: StageKey;
  reached: StageKey;
  hasTarget: boolean;
  monitorActive?: boolean;
  onSelect: (stage: StageKey) => void;
  onMonitor?: () => void;
}) {
  const reachedIndex = STAGES.findIndex((s) => s.key === reached);

  return (
    <SectionNav
      /* From the canonical map, not a literal. The rail said one thing while
         this said another — exactly the drift VIEW_TITLES exists to prevent,
         reintroduced by hardcoding one of them. */
      title={VIEW_TITLES.plan}
      active={monitorActive ? "monitor" : active}
      onSelect={(key) => key === "monitor" ? onMonitor?.() : onSelect(key as StageKey)}
      items={[...STAGES.map((stage, index) => {
        // The one gate that survives the move to a shared nav, and the only
        // one that should: a path to a target nobody has chosen is not a
        // screen anyone can render.
        const gated = (stage.key === "path" || stage.key === "tracking") && !hasTarget;
        return {
          key: stage.key as StageKey,
          label: stage.label,
          disabled: gated || index > Math.max(reachedIndex + 1, 0),
          hint: gated
            ? "Choose the intended size or mix first; there is nothing to compare yet."
            : stage.key === "lab" && !hasTarget
              ? "Review the evidence, then choose a target to unlock Route and Record."
              : stage.blurb,
        };
      }), {
        key: "monitor" as const,
        label: "Monitor",
        disabled: false,
        hint: "Review active, due, and resolved decisions",
      }]}
    />
  );
}
