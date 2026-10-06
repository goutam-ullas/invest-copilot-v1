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

const DECISION_MODES = [
  { key: "prepare", label: "Prepare", hint: "Build the agenda for your next portfolio conversation" },
  { key: "understand", label: "Examine", hint: "Review the claim, evidence, and uncertainty" },
  { key: "action", label: "Decide", hint: "Choose a target, compare routes, and record the decision" },
  { key: "monitor", label: "Follow-up", hint: "Review commitments and decisions that need attention" },
] as const;

export function StageRail({
  active,
  reached,
  hasTarget,
  prepareActive = false,
  monitorActive = false,
  onSelect,
  onPrepare,
  onMonitor,
}: {
  active: StageKey;
  reached: StageKey;
  hasTarget: boolean;
  prepareActive?: boolean;
  monitorActive?: boolean;
  onSelect: (stage: StageKey) => void;
  onPrepare?: () => void;
  onMonitor?: () => void;
}) {
  void reached;
  void hasTarget;
  const activeMode = prepareActive ? "prepare" : monitorActive ? "monitor" : active === "lab" ? "understand" : "action";

  return (
    <SectionNav
      /* From the canonical map, not a literal. The rail said one thing while
         this said another — exactly the drift VIEW_TITLES exists to prevent,
         reintroduced by hardcoding one of them. */
      title={VIEW_TITLES.plan}
      active={activeMode}
      onSelect={(key) => {
        if (key === "prepare") onPrepare?.();
        else if (key === "monitor") onMonitor?.();
        else if (key === "understand") onSelect("lab");
        else onSelect(active === "lab" ? "target" : active);
      }}
      items={DECISION_MODES.map((mode) => ({ ...mode, disabled: false }))}
    />
  );
}

export function DecisionActionStepper({
  active,
  hasTarget,
  hasRoute,
  onSelect,
}: {
  active: StageKey;
  hasTarget: boolean;
  hasRoute: boolean;
  onSelect: (stage: StageKey) => void;
}) {
  const steps = STAGES.filter((stage) => stage.key !== "lab");
  return (
    <nav className="decisionActionStepper" aria-label="Decision action steps">
      <div className="decisionActionStepperLabel">Action</div>
      <ol>
        {steps.map((step, index) => {
          const disabled = step.key === "path" ? !hasTarget : step.key === "tracking" ? !hasRoute : false;
          const selected = active === step.key;
          return (
            <li key={step.key} className={selected ? "is-active" : disabled ? "is-disabled" : ""}>
              <button
                type="button"
                disabled={disabled}
                aria-current={selected ? "step" : undefined}
                title={disabled
                  ? step.key === "path"
                    ? "Choose a target before comparing routes."
                    : "Choose a route before recording the decision."
                  : step.blurb}
                onClick={() => onSelect(step.key)}
              >
                <span>{index + 1}</span>
                <strong>{step.key === "path" ? "Compare" : step.label}</strong>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
