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
  { key: "lab", label: "Build", blurb: "Try an asset mix and see what it did" },
  { key: "target", label: "Your policy", blurb: "Freeze a mix and say why" },
  { key: "path", label: "Getting there", blurb: "What the move would cost, after tax" },
  { key: "tracking", label: "What to watch", blurb: "The conditions that bring you back" },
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
  const lockedNotice = !hasTarget
    ? "Build and freeze a mix before Getting there can price a route or What to watch can monitor it."
    : undefined;

  return (
    <SectionNav
      /* From the canonical map, not a literal. The rail said "Strategy" while
         this said "Plan" — exactly the drift VIEW_TITLES exists to prevent,
         reintroduced by hardcoding one of them. */
      title={VIEW_TITLES.plan}
      active={active}
      onSelect={(key) => onSelect(key as StageKey)}
      notice={lockedNotice}
      items={STAGES.map((stage, index) => {
        // The one gate that survives the move to a shared nav, and the only
        // one that should: a path to a target nobody has chosen is not a
        // screen anyone can render.
        const gated = (stage.key === "path" || stage.key === "tracking") && !hasTarget;
        return {
          key: stage.key as StageKey,
          label: stage.label,
          disabled: gated || index > Math.max(reachedIndex + 1, 0),
          hint: gated ? "Choose a target first — there is no path without one." : stage.blurb,
        };
      })}
    />
  );
}
